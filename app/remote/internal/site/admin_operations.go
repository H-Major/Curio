package site

import (
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"time"

	"github.com/pelletier/go-toml/v2"
)

func (s *Site) audited(source string, c command, fn func() (any, error)) (any, error) {
	target := ""
	if validID(c.ID) || (c.Op == "plan set" && publicPlan.MatchString(c.ID)) {
		target = c.ID
	}
	summary := ""
	switch c.Op {
	case "registration open":
		summary = fmt.Sprintf("%d 个名额", c.Count)
	case "invite issue":
		summary = fmt.Sprintf("%d × %d", c.Count, c.MaxUses)
	case "invite revoke":
		summary = fmt.Sprintf("暂停中转=%t", c.Suspend)
	case "account assign":
		if publicPlan.MatchString(c.Plan) {
			summary = "套餐 " + c.Plan
		}
	case "account plan", "plan set", "configure":
		summary = fmt.Sprintf("并发 %d · 月字节 %d · 超额 B/s %d", c.Slots, c.Monthly, c.Rate)
		if c.Op == "configure" && (c.Plan == "invite_code" || c.Plan == "none" || c.Plan == "static_token") {
			summary = c.Plan + " · " + summary
		}
	}
	res, err := s.db.Exec("INSERT INTO admin_events(at,source,action,target,summary,result) VALUES(?,?,?,?,?,'pending')", s.now().Unix(), source, c.Op, target, summary)
	if err != nil {
		return nil, err
	}
	id, err := res.LastInsertId()
	if err != nil {
		return nil, err
	}
	v, err := fn()
	result := "ok"
	if err != nil {
		result = "failed"
	}
	// Never turn an already committed issue into a retry or discard its only cleartext.
	if issued, ok := v.([]map[string]string); ok && err == nil && len(issued) > 0 {
		target = issued[0]["id"]
	}
	_, _ = s.db.Exec("UPDATE admin_events SET result=?,target=? WHERE id=?", result, target, id)
	return v, err
}

func (s *Site) localOperation(c command, path string) (any, error) {
	m := &s.management
	m.Lock()
	defer m.Unlock()
	switch c.Op {
	case "admin claim", "admin reissue", "admin reset":
		return s.audited("CLI", c, func() (any, error) {
			if c.Op == "admin reset" {
				if err := s.setPassword(c.Password); err != nil {
					return nil, err
				}
				a, err := s.owner()
				return map[string]string{"username": a.Name}, err
			}
			return s.bootstrap(c.Op == "admin reissue")
		})
	case "invite list", "account usage", "stats", "cert fingerprint":
		return s.admin(c, path)
	case "invite issue", "invite revoke", "account plan", "account ban", "account unban", "plan set", "reload":
		return s.mutate("CLI", c, 0)
	default:
		return nil, errInvalid
	}
}

func (s *Site) mutate(source string, c command, revision int64) (any, error) {
	m := &s.management
	m.changes.Lock()
	defer m.changes.Unlock()
	if source == "Web" && revision != m.revision {
		// Registrations advance the global revision. A busy round must still
		// be closable, but a stale dialog may never close the next round.
		if c.Op != "registration close" || revision < m.roundStartedAt || revision > m.revision {
			return nil, errConflict
		}
	}
	return s.audited(source, c, func() (any, error) {
		var result any
		var err error
		switch c.Op {
		case "registration open", "registration close":
			if s.Config().AuthMode != "invite_code" {
				return nil, errConflict
			}
			var left int
			if c.Op == "registration open" {
				err = s.db.QueryRow(`UPDATE site SET registration_total=?,registration_left=?
					WHERE id=1 AND registration_left=0 RETURNING registration_left`, c.Count, c.Count).Scan(&left)
			} else {
				err = s.db.QueryRow(closeRegistration + " RETURNING registration_left").Scan(&left)
			}
			if err == sql.ErrNoRows {
				return nil, errConflict
			}
		case "account restore":
			var status string
			if err := s.db.QueryRow("SELECT status FROM accounts WHERE id=?", c.ID).Scan(&status); err != nil || status != "relay_paused" {
				return nil, errConflict
			}
			err = one(s.db.Exec("UPDATE accounts SET status='active',revision=revision+1 WHERE id=? AND status='relay_paused'", c.ID))
			s.invalidatePlans()
		case "account assign":
			if !publicPlan.MatchString(c.Plan) {
				return nil, errInvalid
			}
			err = one(s.db.Exec("UPDATE accounts SET plan_id=?,revision=revision+1 WHERE id=?", c.Plan, c.ID))
			s.invalidatePlans()
		case "disconnect":
			if m.disconnect == nil {
				return nil, errInvalid
			}
			if m.disconnect(c.ID) != nil {
				return nil, errConflict
			}
			return nil, nil
		case "configure":
			err = s.saveSettings(c)
		default:
			result, err = s.admin(c, m.path)
		}
		if err == nil {
			m.revision++
			if c.Op == "registration open" {
				m.roundStartedAt = m.revision
			}
		}
		return result, err
	})
}

func replaceFile(path string, data []byte) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".site-*.tmp")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if _, err = f.Write(data); err == nil {
		err = f.Sync()
	}
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}

func (s *Site) saveSettings(c command) error {
	path := s.management.path
	original, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	cfg, err := readConfig(path)
	if err != nil || !reflect.DeepEqual(cfg, s.Config()) {
		return errConflict
	}
	cfg.AuthMode = c.Plan
	cfg.Plan = Plan{Slots: c.Slots, MonthlyBytes: c.Monthly, OverageBytesPerSecond: c.Rate}
	if validConfig(cfg) != nil {
		return errInvalid
	}
	if _, err = loadEnv(cfg); err != nil {
		return errInvalid
	}
	data, err := toml.Marshal(cfg)
	if err != nil {
		return err
	}
	if err = replaceFile(path, data); err != nil {
		return err
	}
	if err = s.configure(cfg); err != nil {
		if e := replaceFile(path, original); e != nil {
			return e
		}
		return err
	}
	return nil
}

func (s *Site) apply(input adminInput) (any, error) {
	c := input.Command
	switch c.Op {
	case "registration open":
		if c.Count < 1 || int64(c.Count) > 1<<53-1 {
			return nil, errInvalid
		}
	case "registration close":
		if c.Count != 0 {
			return nil, errInvalid
		}
	case "invite issue":
		if c.Count > 1000 || c.TTL < 0 || c.TTL > 36500*24*time.Hour {
			return nil, errInvalid
		}
	case "invite revoke", "plan set", "account ban", "account unban", "account restore", "account assign", "account plan", "configure", "disconnect":
	default:
		return nil, errInvalid
	}
	if input.Revision == nil || c.Password != "" {
		return nil, errInvalid
	}
	return s.mutate("Web", c, *input.Revision)
}
