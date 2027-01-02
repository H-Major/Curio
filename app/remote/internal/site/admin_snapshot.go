package site

import (
	"slices"
	"time"
)

type OnlineItem struct {
	ID, Account, Kind, Username string
	Source                      string `json:",omitempty"`
	Target                      string `json:",omitempty"`
	Since                       time.Time
}

func (s *Site) OnManagement(live func() []OnlineItem, disconnect func(string) error) {
	s.management.live = live
	s.management.disconnect = disconnect
}

func (s *Site) queryItems(query string, args ...any) ([]map[string]any, error) {
	rows, err := s.db.Query(query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	cols, err := rows.Columns()
	if err != nil {
		return nil, err
	}
	out := []map[string]any{}
	for rows.Next() {
		item := map[string]any{}
		values := make([]any, len(cols))
		for i := range cols {
			values[i] = new(any)
		}
		if err := rows.Scan(values...); err != nil {
			return nil, err
		}
		for i, col := range cols {
			item[col] = *values[i].(*any)
		}
		out = append(out, item)
	}
	return out, rows.Err()
}

// Read the committed base and the two disjoint pending sets under the
// same lock order as ledger.total. No gateway callback while locked.
func (l *ledger) monthly(month string) (int64, error) {
	l.flushMu.Lock()
	defer l.flushMu.Unlock()
	var total int64
	if err := l.db.QueryRow("SELECT coalesce(sum(up_bytes+down_bytes),0) FROM usage_month WHERE month=?", month).Scan(&total); err != nil {
		return 0, err
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	for _, batch := range []map[usageKey]amount{l.pending, l.inFlight} {
		for k, v := range batch {
			if k.period == month {
				total += v.up + v.down
			}
		}
	}
	return total, nil
}

const invitePage = `WITH codes AS (
 SELECT i.id,i.batch,i.note,i.plan_id,i.max_uses,i.used,i.expires_at,i.revoked_at,i.created_at,i.rowid AS seq,
 CASE WHEN revoked_at IS NOT NULL THEN 'revoked' WHEN expires_at<=? THEN 'expired'
 WHEN used>=max_uses THEN 'used' ELSE 'ready' END AS status,
 (SELECT count(*) FROM enrollments e JOIN accounts a ON a.id=e.account_id WHERE e.invite_id=i.id AND a.status='active') AS affected
 FROM invites i
), totals AS (
 SELECT batch,count(*) AS batch_size,sum(affected) AS batch_affected FROM codes WHERE batch<>'' GROUP BY batch
)
 SELECT codes.*,batch_size,batch_affected FROM codes LEFT JOIN totals USING(batch)
 WHERE (?='' OR status=?) AND instr(lower(id||' '||batch),lower(?))>0
 ORDER BY created_at DESC,seq DESC LIMIT 21 OFFSET ?`

const accountPage = `SELECT a.id,a.username,a.status,a.plan_id,a.created_at,e.invite_id,i.batch,
 p.relay_slots AS slots,p.normal_bytes_per_second AS normalRate,p.daily_bytes AS daily,p.monthly_bytes AS monthly,p.overage_bytes_per_second AS rate
 FROM accounts a JOIN plans p ON p.id=a.plan_id LEFT JOIN enrollments e ON a.id=e.account_id LEFT JOIN invites i ON e.invite_id=i.id
 WHERE (?='' OR a.status=?) AND instr(lower(a.username||' '||a.id||' '||a.plan_id||' '||coalesce(i.id,'')||' '||coalesce(i.batch,'')),lower(?))>0
 AND (?='' OR i.id=?) ORDER BY a.created_at DESC,a.id LIMIT 21 OFFSET ?`

func (s *Site) snapshot(in adminInput) (map[string]any, error) {
	m := &s.management
	m.changes.Lock()
	defer m.changes.Unlock()
	now := s.now().UTC()
	cfg := s.Config()
	owner, err := s.owner()
	if err != nil {
		return nil, err
	}
	data := map[string]any{"revision": m.revision, "name": owner.Name, "version": Version, "time": now, "bytes": s.stats.bytes.Load(), "mode": cfg.AuthMode, "tls": cfg.TLSMode}
	if in.Page < 0 || in.Page > 10000000 {
		return nil, errInvalid
	}
	switch in.Section {
	case "overview", "users", "invites", "plans", "settings", "live":
	case "audit":
		data["events"], err = s.queryItems(`SELECT at,source,action,target,summary,result FROM admin_events
  WHERE (?='' OR source=?) AND (?='' OR action=?) AND instr(target,?)>0 AND (?='' OR result=?)
  AND at>=? AND (?=0 OR at<?) ORDER BY id DESC LIMIT 21 OFFSET ?`, in.Source, in.Source, in.Action, in.Action, in.Target, in.Result, in.Result, in.From, in.Until, in.Until, in.Page*20)
		return data, err
	default:
		return nil, errInvalid
	}
	if in.Section == "invites" || in.Section == "overview" || in.Section == "plans" {
		var total, left int
		var plan string
		if err := s.db.QueryRow("SELECT registration_total,registration_left,registration_plan FROM site WHERE id=1").Scan(&total, &left, &plan); err != nil {
			return nil, err
		}
		if cfg.AuthMode == "none" {
			plan = cfg.openPlan()
		} else if left == 0 {
			plan = ""
		}
		data["registrationTotal"], data["registrationLeft"], data["registrationPlan"] = total, left, plan
	}
	if in.Section == "invites" {
		_, e := tokenHash(cfg.TokenFile)
		data["hasToken"] = e == nil
	}
	if in.Section == "settings" {
		env := s.current.Load()
		data["fingerprint"] = env.fingerprint()
		if env.tls != nil && len(env.tls.Certificates) > 0 {
			if leaf := env.tls.Certificates[0].Leaf; leaf != nil {
				data["certUntil"] = leaf.NotAfter.Unix()
			}
		}
	}
	if in.Section == "overview" || in.Section == "live" || in.Section == "users" {
		list := []OnlineItem{}
		if m.live != nil {
			list = m.live()
		}
		slices.SortFunc(list, func(a, b OnlineItem) int { return b.Since.Compare(a.Since) })
		data["live"] = list
	}
	if in.Section == "users" {
		accounts, err := s.queryItems(accountPage, in.Status, in.Status, in.Q, in.Invite, in.Invite, in.Page*20)
		if err != nil {
			return nil, err
		}
		for _, a := range accounts {
			usage, err := s.ledger.usage(a["id"].(string), now.Format(time.DateOnly))
			if err != nil {
				return nil, err
			}
			a["used"], a["today"] = usage.Used, usage.Today
		}
		data["users"] = accounts
	}
	if in.Section == "overview" {
		data["monthly"], err = s.ledger.monthly(now.Format("2006-01"))
		if err != nil {
			return nil, err
		}
	}
	if in.Section == "invites" {
		data["invites"], err = s.queryItems(invitePage, now.Unix(), in.Status, in.Status, in.Q, in.Page*20)
		if err != nil {
			return nil, err
		}
	}
	if in.Section != "live" {
		data["plans"], err = s.queryItems(`SELECT p.id,p.relay_slots AS slots,p.normal_bytes_per_second AS normalRate,p.daily_bytes AS daily,p.monthly_bytes AS monthly,p.overage_bytes_per_second AS rate,
   coalesce(a.n,0) AS accounts,coalesce(i.n,0) AS invites FROM plans p
   LEFT JOIN (SELECT plan_id,count(*) n FROM accounts GROUP BY plan_id) a ON a.plan_id=p.id
   LEFT JOIN (SELECT plan_id,count(*) n FROM invites WHERE revoked_at IS NULL AND used<max_uses AND (expires_at IS NULL OR expires_at>?) GROUP BY plan_id) i ON i.plan_id=p.id
   WHERE length(p.id)<=32 ORDER BY p.id<>'default',p.id`, now.Unix())
	}
	return data, err
}
