// Package site owns the station identity, authentication and durable metadata.
// A relay receives only an authenticated Session and never the login secret.
package site

import (
	"context"
	"crypto/tls"
	"database/sql"
	"errors"
	"net/http"
	"sync"
	"sync/atomic"
	"time"
)

type Session struct {
	AccountID, LoginID, Client, ContextID, CSRF, Username string
	ExpiresAt                                             time.Time
}

type Plan struct {
	Slots                 int   `toml:"relay_slots"`
	MonthlyBytes          int64 `toml:"monthly_bytes"`
	OverageBytesPerSecond int64 `toml:"overage_bytes_per_second"`
	Paused                bool  `toml:"-"`
}

type Config struct {
	Origin       string   `toml:"public_origin"`
	Region       string   `toml:"region"`
	Listen       string   `toml:"listen"`
	DataDir      string   `toml:"data_dir"`
	AuthMode     string   `toml:"auth_mode"`
	OpenPlan     string   `toml:"open_plan,omitempty"`
	TLSMode      string   `toml:"tls_mode"`
	TokenFile    string   `toml:"token_file,omitempty"`
	CertFile     string   `toml:"cert_file,omitempty"`
	KeyFile      string   `toml:"key_file,omitempty"`
	TrustedProxy string   `toml:"trusted_proxy,omitempty"`
	STUN         []string `toml:"stun"`
	Plan         Plan     `toml:"plan"`
	Scheduler    struct {
		InteractiveWeight int `toml:"interactive_weight"`
		FileWeight        int `toml:"file_weight"`
	} `toml:"scheduler"`
}

type environment struct {
	Config
	tokenDigest []byte
	tls         *tls.Config
}

// Site is used by one serve process. Register callbacks once before serving.
// Callbacks run without any SQL transaction or accounting lock held.
type Site struct {
	management management
	SiteID     string
	db         *sql.DB
	ca         tls.Certificate
	current    atomic.Pointer[environment]
	draining   atomic.Bool
	intro      atomic.Pointer[string]
	introMu    sync.Mutex
	onRelease  func(string)
	ledger     *ledger
	limits     limiter
	passwords  passwordBackoff
	plans      struct {
		sync.Mutex
		byAccount map[string]Plan
	}
	presence struct {
		sync.Mutex
		seen map[string]time.Time
	}
	revoke func(string)
	pause  func(string)
	usage  func(string) (int, int)
	online func(string) bool
	now    func() time.Time
	stats  counters
}

func (s *Site) Config() Config { return s.current.Load().Config }

func (s *Site) OnUsage(fn func(accountID string) (active, waiting int)) { s.usage = fn }
func (s *Site) OnOnline(fn func(loginID string) bool)                   { s.online = fn }
func (s *Site) OnRevoke(fn func(loginID string))                        { s.revoke = fn }
func (s *Site) OnPause(fn func(accountID string))                       { s.pause = fn }

type sessionKey struct{}

func SessionOf(r *http.Request) (Session, bool) {
	u, ok := r.Context().Value(sessionKey{}).(Session)
	return u, ok
}

func withSession(r *http.Request, u Session) *http.Request {
	return r.WithContext(context.WithValue(r.Context(), sessionKey{}, u))
}

// Authenticate checks browser Origin, cookie and CSRF or a native bearer.
// WebSocket handlers must additionally verify the first frame against Session.
func (s *Site) Authenticate(r *http.Request) (Session, error) {
	if u, ok := SessionOf(r); ok {
		return u, nil
	}
	return s.authenticate(r)
}

func (s *Site) Login(loginID string) (Session, error) {
	u, err := s.lookup("l.id", loginID)
	if err == nil {
		s.touch(loginID)
	}
	return u, err
}

// Plan is on the per-frame path. Administrative updates invalidate the
// bounded table before dispatching callbacks to the relay.
func (s *Site) invalidatePlans() {
	s.plans.Lock()
	s.plans.byAccount = nil
	s.plans.Unlock()
}

func (s *Site) Plan(accountID string) (Plan, error) {
	s.plans.Lock()
	defer s.plans.Unlock()
	if p, ok := s.plans.byAccount[accountID]; ok {
		return p, nil
	}
	var p Plan
	err := s.db.QueryRow(`SELECT relay_slots, monthly_bytes, overage_bytes_per_second,
        status='relay_paused' FROM accounts a JOIN plans p ON p.id=a.plan_id
        WHERE a.id=? AND status<>'banned'`, accountID).Scan(&p.Slots, &p.MonthlyBytes, &p.OverageBytesPerSecond, &p.Paused)
	if err == nil {
		if s.plans.byAccount == nil || len(s.plans.byAccount) >= 8192 {
			s.plans.byAccount = map[string]Plan{}
		}
		s.plans.byAccount[accountID] = p
	}
	return p, err
}

// Usage includes in-flight settlement and pending increments, once each.
func (s *Site) Usage(accountID string) (month string, up, down int64, err error) {
	month = s.now().UTC().Format("2006-01")
	v, err := s.ledger.total(usageKey{accountID, month})
	return month, v.up, v.down, err
}

// Charge records successfully forwarded payloads only. The month is pinned at dispatch.
func (s *Site) Charge(accountID, month string, up, down int64) error {
	if up < 0 || down < 0 || !validID(accountID) {
		return errors.New("invalid charge")
	}
	if _, err := time.Parse("2006-01", month); err != nil {
		return err
	}
	s.stats.bytes.Add(up + down)
	return s.ledger.add(usageKey{accountID, month}, amount{up, down})
}

// SettlementReady is false after a failed batch. Keep admitted streams active
// and reject new relay admissions until that same batch has been committed.
func (s *Site) SettlementReady() bool { return !s.ledger.failed.Load() }

func (s *Site) Revocations(accountID string) (revision int64, items []map[string]any, err error) {
	items = []map[string]any{}
	rows, err := s.db.Query(`SELECT a.revocation_revision,l.id,l.expires_at
        FROM accounts a LEFT JOIN logins l ON l.account_id=a.id AND l.client='node'
        AND l.revoked_at IS NOT NULL AND l.expires_at>?
        WHERE a.id=? ORDER BY l.id`, s.now().Unix(), accountID)
	if err != nil {
		return 0, nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var login sql.NullString
		var expiry sql.NullInt64
		if err := rows.Scan(&revision, &login, &expiry); err != nil {
			return 0, nil, err
		}
		if login.Valid {
			items = append(items, map[string]any{"login_id": login.String, "expires_at": time.Unix(expiry.Int64, 0).UTC().Format(time.RFC3339)})
		}
	}
	return revision, items, rows.Err()
}
