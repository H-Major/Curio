package site

import (
	"crypto/rand"
	"database/sql"
	"encoding/base32"
	"encoding/json"
	"errors"
	"io"
	"net"
	"regexp"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/google/uuid"
)

type command struct {
	Op, ID, Batch, Plan, Note string
	CustomCode                *string `json:",omitempty"`
	Password                  string  `json:",omitempty"`
	Count, MaxUses, Slots     int
	Monthly, Rate             int64
	Daily, NormalRate         *int64 // nil preserves the value on partial account edits.
	TTL                       time.Duration
	Suspend                   bool
	Unlimited                 bool
}

var publicPlan = regexp.MustCompile("^[a-z][a-z0-9_-]{0,31}$")

func newInvitation() string {
	// 160 random bits, eight groups. No I/O or 0/1.
	var raw [20]byte
	rand.Read(raw[:])
	alphabet := base32.NewEncoding("23456789ABCDEFGHJKLMNPQRSTUVWXYZ")
	encoded := alphabet.EncodeToString(raw[:])
	var code strings.Builder
	code.WriteString("CURIO")
	for i := 0; i < len(encoded); i += 4 {
		code.WriteByte('-')
		code.WriteString(encoded[i : i+4])
	}
	return code.String()
}

func (s *Site) issue(c command) ([]map[string]string, error) {
	if s.Config().AuthMode == "static_token" {
		return nil, errConflict
	}
	if !publicPlan.MatchString(c.Plan) || c.Count < 1 || c.Count > 10000 || c.MaxUses < 1 || len(c.Batch) > 128 || len(c.Note) > 256 || c.TTL < 0 {
		return nil, errInvalid
	}
	var custom string
	if c.CustomCode != nil {
		custom = strings.TrimFunc(*c.CustomCode, func(r rune) bool { return unicode.IsSpace(r) || r == '\uFEFF' })
		if c.Count != 1 || custom == "" || utf8.RuneCountInString(custom) > 128 || strings.IndexFunc(custom, unicode.IsControl) >= 0 {
			return nil, errInvalid
		}
	}
	var output []map[string]string
	var expiry sql.NullInt64
	now := s.now()
	if c.TTL > 0 {
		expiry = sql.NullInt64{Int64: now.Add(c.TTL).Unix(), Valid: true}
	}
	err := transaction(s.db, func(tx *sql.Tx) error {
		for i := 0; i < c.Count; i++ {
			id, code := uuid.NewString(), custom
			if code == "" {
				code = newInvitation()
			}
			res, err := tx.Exec(`INSERT INTO invites(id,digest,batch,note,plan_id,max_uses,expires_at,created_at)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(digest) DO NOTHING`, id, digest("invite", code), c.Batch, c.Note, c.Plan, c.MaxUses, expiry, now.Unix())
			if err != nil {
				return err
			}
			if n, err := res.RowsAffected(); err != nil {
				return err
			} else if n == 0 {
				return errInviteTaken
			}
			output = append(output, map[string]string{"id": id, "code": code})
		}
		return nil
	})
	if err == nil {
		s.stats.issued.Add(int64(c.Count))
	}
	return output, err
}

func (s *Site) list(c command) ([]map[string]any, error) {
	rows, err := s.db.Query(`SELECT id,batch,note,plan_id,max_uses,used,expires_at,revoked_at IS NOT NULL FROM invites
        WHERE (batch=? OR ?='') AND (id=? OR ?='') ORDER BY created_at DESC,id`, c.Batch, c.Batch, c.ID, c.ID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		var id, batch, plan string
		var note sql.NullString
		var max, used int
		var expires sql.NullInt64
		var revoked bool
		if err := rows.Scan(&id, &batch, &note, &plan, &max, &used, &expires, &revoked); err != nil {
			return nil, err
		}
		item := map[string]any{"id": id, "batch": batch, "plan_id": plan, "max_uses": max, "used": used, "revoked": revoked, "note": note.String}
		if expires.Valid {
			item["expires_at"] = time.Unix(expires.Int64, 0).UTC()
		}
		out = append(out, item)
	}
	return out, rows.Err()
}

func ids(rows *sql.Rows) ([]string, error) {
	defer rows.Close()
	var result []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		result = append(result, id)
	}
	return result, rows.Err()
}

func (s *Site) revokeInvite(c command) error {
	if (c.ID == "") == (c.Batch == "") {
		return errInvalid
	}
	var accounts, web []string
	now := s.now().Unix()
	err := transaction(s.db, func(tx *sql.Tx) error {
		where := "id=?"
		arg := c.ID
		if arg == "" {
			where = "batch=?"
			arg = c.Batch
		}
		res, err := tx.Exec("UPDATE invites SET revoked_at=coalesce(revoked_at,?) WHERE "+where, now, arg)
		if err != nil {
			return err
		}
		if n, _ := res.RowsAffected(); n == 0 {
			return errInvalid
		}
		if !c.Suspend {
			return nil
		}
		rows, err := tx.Query(`UPDATE accounts SET status='relay_paused', revision=revision+1
            WHERE status='active' AND id IN (SELECT account_id FROM enrollments
            WHERE invite_id IN (SELECT id FROM invites WHERE `+where+`)) RETURNING id`, arg)
		if err != nil {
			return err
		}
		accounts, err = ids(rows)
		if err != nil {
			return err
		}
		for _, account := range accounts {
			rows, err := tx.Query(`UPDATE logins SET revoked_at=?
                WHERE account_id=? AND client='web' AND revoked_at IS NULL RETURNING id`, now, account)
			if err != nil {
				return err
			}
			logins, err := ids(rows)
			if err != nil {
				return err
			}
			web = append(web, logins...)
			if _, err := tx.Exec("DELETE FROM browser_codes WHERE login_id IN (SELECT id FROM logins WHERE account_id=?)", account); err != nil {
				return err
			}
		}
		return nil
	})
	if err == nil {
		s.invalidatePlans()
		if s.pause != nil {
			for _, id := range accounts {
				s.pause(id)
			}
		}
		s.afterRevoke(web)
	}
	return err
}

func (s *Site) ban(id string, ban bool) error {
	if !validID(id) {
		return errInvalid
	}
	status := "active"
	if ban {
		status = "banned"
	}
	var revoked []string
	err := transaction(s.db, func(tx *sql.Tx) error {
		if err := one(tx.Exec("UPDATE accounts SET status=?,revision=revision+1 WHERE id=?", status, id)); err != nil {
			return err
		}
		if !ban {
			return nil
		}
		var err error
		revoked, err = revokeLogins(tx, id, "", s.now().Unix())
		return err
	})
	if err == nil {
		s.invalidatePlans()
	}
	if err == nil && ban {
		s.stats.banned.Add(1)
		s.afterRevoke(revoked)
	}
	return err
}

func persistPlan(tx *sql.Tx, id string, p Plan) error {
	_, err := tx.Exec(`INSERT INTO plans(id,relay_slots,monthly_bytes,overage_bytes_per_second,daily_bytes,normal_bytes_per_second) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            relay_slots=excluded.relay_slots,monthly_bytes=excluded.monthly_bytes,
            daily_bytes=excluded.daily_bytes,normal_bytes_per_second=excluded.normal_bytes_per_second,
            overage_bytes_per_second=excluded.overage_bytes_per_second,revision=revision+1`, id, p.Slots, p.MonthlyBytes, p.OverageBytesPerSecond, p.DailyBytes, p.NormalBytesPerSecond)
	return err
}

func (c command) plan() Plan {
	p := Plan{Slots: c.Slots, MonthlyBytes: c.Monthly, OverageBytesPerSecond: c.Rate}
	c.applyLimits(&p)
	return p
}

func (c command) applyLimits(p *Plan) {
	if c.Daily != nil {
		p.DailyBytes = *c.Daily
	}
	if c.NormalRate != nil {
		p.NormalBytesPerSecond = *c.NormalRate
	}
}

func (s *Site) setPlan(c command) error {
	if !publicPlan.MatchString(c.ID) || c.ID == "default" || !c.plan().valid() {
		return errInvalid
	}
	defer s.invalidatePlans()
	return transaction(s.db, func(tx *sql.Tx) error {
		return persistPlan(tx, c.ID, c.plan())
	})
}

func (s *Site) changePlan(c command) error {
	if !validID(c.ID) || c.Slots < 0 || c.Monthly < 0 || c.Rate < 0 || c.Slots == 0 && c.Monthly == 0 && c.Rate == 0 && c.Daily == nil && c.NormalRate == nil {
		return errInvalid
	}
	defer s.invalidatePlans()
	return transaction(s.db, func(tx *sql.Tx) error {
		var p Plan
		if err := tx.QueryRow(`SELECT relay_slots, normal_bytes_per_second, daily_bytes, monthly_bytes, overage_bytes_per_second
            FROM accounts a JOIN plans p ON a.plan_id=p.id WHERE a.id=?`, c.ID).Scan(&p.Slots, &p.NormalBytesPerSecond, &p.DailyBytes, &p.MonthlyBytes, &p.OverageBytesPerSecond); err != nil {
			return err
		}
		if c.Slots != 0 {
			p.Slots = c.Slots
		}
		if c.Monthly != 0 {
			p.MonthlyBytes = c.Monthly
		}
		if c.Rate != 0 {
			p.OverageBytesPerSecond = c.Rate
		}
		c.applyLimits(&p)
		if !p.valid() {
			return errInvalid
		}
		// The private plan is never used as an enrollment template.
		id := c.ID
		if err := persistPlan(tx, id, p); err != nil {
			return err
		}
		return one(tx.Exec("UPDATE accounts SET plan_id=?,revision=revision+1 WHERE id=?", id, c.ID))
	})
}

func (s *Site) counters() (map[string]int64, error) {
	out := map[string]int64{"issued": s.stats.issued.Load(), "enrolled": s.stats.enrolled.Load(), "bans": s.stats.banned.Load(), "limited": s.stats.limited.Load(), "relay_bytes": s.stats.bytes.Load(), "nodes": 0, "web": 0, "active": 0, "waiting": 0}
	rows, err := s.db.Query("SELECT id,account_id,client FROM logins WHERE revoked_at IS NULL AND expires_at>?", s.now().Unix())
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var all []Session
	for rows.Next() {
		var u Session
		if err := rows.Scan(&u.LoginID, &u.AccountID, &u.Client); err != nil {
			return nil, err
		}
		all = append(all, u)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	accounts := map[string]bool{}
	for _, u := range all {
		if s.online == nil || !s.online(u.LoginID) {
			continue
		}
		if u.Client == "web" {
			out["web"]++
		} else {
			out["nodes"]++
		}
		if !accounts[u.AccountID] && s.usage != nil {
			accounts[u.AccountID] = true
			a, w := s.usage(u.AccountID)
			out["active"] += int64(a)
			out["waiting"] += int64(w)
		}
	}
	return out, nil
}

func (s *Site) admin(c command, path string) (any, error) {
	switch c.Op {
	case "invite issue":
		return s.issue(c)
	case "invite list":
		return s.list(c)
	case "invite revoke":
		return nil, s.revokeInvite(c)
	case "plan set":
		return nil, s.setPlan(c)
	case "account usage":
		return s.summary(c.ID)
	case "account plan":
		return nil, s.changePlan(c)
	case "account ban", "account unban":
		return nil, s.ban(c.ID, c.Op == "account ban")
	case "cert fingerprint":
		return map[string]string{"fingerprint": s.current.Load().fingerprint()}, nil
	case "stats":
		return s.counters()
	case "reload":
		next, err := readConfig(path)
		if err != nil {
			return nil, err
		}
		return nil, s.configure(next)
	default:
		return nil, errInvalid
	}
}

type reply struct {
	Result  json.RawMessage `json:"result,omitempty"`
	Failure string          `json:"error,omitempty"`
}

// A private OS endpoint serializes local administrative changes. Its listener
// is not mounted on the HTTP server and never accepts remote connections.
func (s *Site) control(listener net.Listener, path string) {
	for {
		c, err := listener.Accept()
		if err != nil {
			return
		}
		c.SetDeadline(time.Now().Add(15 * time.Second))
		var req command
		var response reply
		if err = json.NewDecoder(io.LimitReader(c, 16<<10)).Decode(&req); err == nil {
			var result any
			result, err = s.localOperation(req, path)
			if err == nil {
				if result == nil {
					result = map[string]bool{"ok": true}
				}
				response.Result, err = json.Marshal(result)
			}
		}
		if err != nil {
			response.Failure = "command rejected, check parameters and site configuration"
		}
		json.NewEncoder(c).Encode(response)
		c.Close()
	}
}

func sendCommand(dir string, c command) (json.RawMessage, error) {
	conn, err := dialControl(dir)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(20 * time.Second))
	if err = json.NewEncoder(conn).Encode(c); err != nil {
		return nil, err
	}
	var out reply
	if err = json.NewDecoder(conn).Decode(&out); err != nil {
		return nil, err
	}
	if out.Failure != "" {
		return nil, errors.New(out.Failure)
	}
	return out.Result, nil
}
