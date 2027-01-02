package site

import (
	"bytes"
	"curio/remote/internal/direct"
	"database/sql"
	"errors"
	"fmt"
	"net"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/pelletier/go-toml/v2"
)

func privateFile(path string) error {
	info, err := os.Lstat(path)
	if err != nil {
		return err
	}
	if !info.Mode().IsRegular() || (runtime.GOOS != "windows" && info.Mode().Perm()&0077 != 0) {
		return fmt.Errorf("requires a private regular file (0600)")
	}
	return nil
}

func privateDir(path string) error {
	info, err := os.Lstat(path)
	if err != nil {
		return err
	}
	if !info.IsDir() || (runtime.GOOS != "windows" && info.Mode().Perm()&0077 != 0) {
		return errors.New("data directory must be private (0700)")
	}
	return nil
}

func writeNew(path string, b []byte) error {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return err
	}
	defer f.Close()
	if _, err = f.Write(b); err != nil {
		return err
	}
	return f.Sync()
}

func originURL(origin string) (*url.URL, error) {
	u, err := url.Parse(origin)
	if err != nil || u.Hostname() == "" || origin != "https://"+strings.ToLower(u.Host) || u.User != nil || strings.ContainsAny(u.Host, "% /?#@") || strings.HasSuffix(u.Host, ":") {
		return nil, errors.New("expected https://hostname[:port]")
	}
	if u.Port() != "" {
		n, err := strconv.Atoi(u.Port())
		if err != nil || n < 1 || n > 65535 || n == 443 || strconv.Itoa(n) != u.Port() {
			return nil, errors.New("invalid origin port; omit default 443")
		}
	}
	return u, nil
}

func validConfig(c Config) error {
	if _, err := originURL(c.Origin); err != nil {
		return err
	}
	host, port, err := net.SplitHostPort(c.Listen)
	if err != nil {
		return errInvalid
	}
	n, err := strconv.Atoi(port)
	if err != nil || n < 1 || n > 65535 {
		return errInvalid
	}
	if c.TLSMode == "proxy" && !net.ParseIP(host).IsLoopback() {
		return errors.New("proxy mode requires loopback")
	}
	if c.TrustedProxy != "" && (c.TLSMode != "proxy" || !net.ParseIP(c.TrustedProxy).IsLoopback()) {
		return errInvalid
	}
	if !filepath.IsAbs(c.DataDir) || len(c.STUN) > 4 || c.Region == "" {
		return errInvalid
	}
	for _, raw := range c.STUN {
		u := direct.Server(raw)
		if u == nil || net.ParseIP(u.Host).IsUnspecified() {
			return errInvalid
		}
	}
	if c.STUNListen != "" {
		host, port, e := net.SplitHostPort(c.STUNListen)
		n, pe := strconv.Atoi(port)
		if e != nil || pe != nil || n < 1 || n > 65535 || host != "" && net.ParseIP(host) == nil || len(c.STUN) == 0 {
			return errInvalid
		}
	}
	if c.AuthMode != "invite_code" && c.AuthMode != "static_token" && c.AuthMode != "none" {
		return errInvalid
	}
	if !c.Plan.valid() ||
		c.Scheduler.InteractiveWeight <= 0 || c.Scheduler.FileWeight <= 0 {
		return errInvalid
	}
	if c.TLSMode != "proxy" && c.TLSMode != "self_signed" && c.TLSMode != "files" && c.TLSMode != "acme" {
		return errInvalid
	}
	return nil
}

func readConfig(path string) (Config, error) {
	var c Config
	if err := privateFile(path); err != nil {
		return c, err
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return c, err
	}
	if err := toml.NewDecoder(bytes.NewReader(data)).DisallowUnknownFields().Decode(&c); err != nil {
		return c, errors.New("invalid site.toml")
	}
	if err = validConfig(c); err != nil {
		return c, err
	}
	return c, privateDir(c.DataDir)
}

func tokenHash(path string) ([]byte, error) {
	if err := privateFile(path); err != nil {
		return nil, err
	}
	data, err := os.ReadFile(path)
	v := strings.TrimSpace(string(data))
	if err != nil || len(v) < 16 || len(v) > 2048 {
		return nil, errors.New("invalid private site token")
	}
	return digest("site", v), nil
}

func loadEnv(c Config) (*environment, error) {
	u, err := originURL(c.Origin)
	if err != nil {
		return nil, err
	}
	cfg, err := publicTLS(c, u.Hostname())
	if err != nil {
		return nil, err
	}
	env := &environment{Config: c, tls: cfg}
	if c.AuthMode == "static_token" {
		env.tokenDigest, err = tokenHash(c.TokenFile)
		if err != nil {
			return nil, err
		}
	}
	return env, nil
}

func initialize(path string, c Config) (*environment, error) {
	if _, err := os.Lstat(path); !errors.Is(err, os.ErrNotExist) {
		return nil, errors.New("config exists or cannot be inspected")
	}
	u, err := originURL(c.Origin)
	if err != nil {
		return nil, err
	}
	if c.TLSMode == "" {
		c.TLSMode = "acme"
		if net.ParseIP(u.Hostname()) != nil {
			c.TLSMode = "self_signed"
		}
	}
	if c.Listen == "" {
		port := u.Port()
		if port == "" {
			port = "443"
		}
		c.Listen = ":" + port
		if net.ParseIP(u.Hostname()).IsLoopback() {
			c.Listen = net.JoinHostPort(u.Hostname(), port)
		}
		if c.TLSMode == "proxy" {
			c.Listen = "127.0.0.1:9080"
		}
	}
	if c.DataDir == "" {
		c.DataDir = filepath.Join(filepath.Dir(path), "data")
	}
	c.DataDir, err = filepath.Abs(c.DataDir)
	if err != nil {
		return nil, err
	}
	if c.TLSMode == "self_signed" {
		c.CertFile = filepath.Join(c.DataDir, "https.pem")
		c.KeyFile = filepath.Join(c.DataDir, "https.key")
	}
	generateToken := c.AuthMode == "static_token" && c.TokenFile == ""
	if c.TokenFile == "" {
		c.TokenFile = filepath.Join(c.DataDir, "site.token")
	}
	c.Region = "default"
	c.Plan = Plan{Slots: 3, MonthlyBytes: 10000000000, OverageBytesPerSecond: 524288}
	c.Scheduler.InteractiveWeight = 4
	c.Scheduler.FileWeight = 1
	if err := validConfig(c); err != nil {
		return nil, err
	}
	// Check externally supplied inputs before reserving any site state.
	if c.TLSMode != "self_signed" {
		if _, err := publicTLS(c, u.Hostname()); err != nil {
			return nil, err
		}
	}
	if c.AuthMode == "static_token" && !generateToken {
		if _, err := tokenHash(c.TokenFile); err != nil {
			return nil, err
		}
	}
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return nil, err
	}
	if err := os.MkdirAll(c.DataDir, 0700); err != nil {
		return nil, err
	}
	if err := privateDir(c.DataDir); err != nil {
		return nil, err
	}
	// Reserve the DB path first, so concurrent initializers cannot create
	// mixed site identities. Never auto-replace an incomplete site.
	dbfile := filepath.Join(c.DataDir, "relay.sqlite3")
	if err := writeNew(dbfile, nil); err != nil {
		return nil, err
	}
	siteID := uuid.NewString()
	if err := createPair(filepath.Join(c.DataDir, "direct-ca.pem"), filepath.Join(c.DataDir, "direct-ca.key"), siteID, true); err != nil {
		return nil, err
	}
	if c.TLSMode == "self_signed" {
		if err := createPair(c.CertFile, c.KeyFile, u.Hostname(), false); err != nil {
			return nil, err
		}
	}
	if generateToken {
		if err := writeNew(c.TokenFile, []byte(secret(32)+"\n")); err != nil {
			return nil, err
		}
	}
	env, err := loadEnv(c)
	if err != nil {
		return nil, err
	}
	db, err := connect(dbfile)
	if err != nil {
		return nil, err
	}
	defer db.Close()
	if err := initSchema(db, c, siteID); err != nil {
		return nil, err
	}
	data, err := toml.Marshal(c)
	if err != nil {
		return nil, err
	}
	return env, writeNew(path, data)
}

func (c Config) openPlan() string {
	if c.OpenPlan == "" {
		return "default"
	}
	return c.OpenPlan
}

func (s *Site) checkSharedPlan(id string) error {
	if !publicPlan.MatchString(id) {
		return errInvalid
	}
	var exists bool
	if err := s.db.QueryRow("SELECT EXISTS(SELECT 1 FROM plans WHERE id=?)", id).Scan(&exists); err != nil {
		return err
	}
	if !exists {
		return errInvalid
	}
	return nil
}

func (p Plan) valid() bool {
	return p.Slots > 0 && p.NormalBytesPerSecond >= 0 && p.DailyBytes >= 0 && p.MonthlyBytes > 0 && p.OverageBytesPerSecond > 0
}

func syncDefaultPlan(tx *sql.Tx, p Plan) error {
	_, err := tx.Exec(`UPDATE plans SET relay_slots=?1,normal_bytes_per_second=?2,daily_bytes=?3,monthly_bytes=?4,overage_bytes_per_second=?5,revision=revision+1
        WHERE id='default' AND (relay_slots<>?1 OR normal_bytes_per_second<>?2 OR daily_bytes<>?3 OR monthly_bytes<>?4 OR overage_bytes_per_second<>?5)`,
		p.Slots, p.NormalBytesPerSecond, p.DailyBytes, p.MonthlyBytes, p.OverageBytesPerSecond)
	return err
}

func (s *Site) configure(c Config) error {
	if c.AuthMode == "none" {
		if err := s.checkSharedPlan(c.openPlan()); err != nil {
			return err
		}
	}
	if prev := s.current.Load(); prev != nil && (c.DataDir != prev.DataDir || c.Origin != prev.Origin ||
		c.STUNListen != prev.STUNListen || c.Listen != prev.Listen || c.TLSMode != prev.TLSMode || c.Region != prev.Region) {
		return errors.New("restart required")
	}
	env, err := loadEnv(c)
	if err != nil {
		return err
	}
	if err := transaction(s.db, func(tx *sql.Tx) error {
		if s.current.Load() == nil {
			// Older databases receive the default plan during the serve migration.
			var version int
			if err := tx.QueryRow("SELECT schema_version FROM site WHERE id=1").Scan(&version); err != nil || version < 7 {
				return err
			}
		} else if c.AuthMode != "invite_code" {
			if _, err := tx.Exec(closeRegistration); err != nil {
				return err
			}
		}
		return syncDefaultPlan(tx, c.Plan)
	}); err != nil {
		return err
	}
	s.current.Store(env)
	s.invalidatePlans()
	return nil
}

func open(c Config) (*Site, error) {
	file := filepath.Join(c.DataDir, "relay.sqlite3")
	if err := privateFile(file); err != nil {
		return nil, err
	}
	db, err := connect(file)
	if err != nil {
		return nil, err
	}
	s := &Site{db: db, now: time.Now}
	s.presence.seen = map[string]time.Time{}
	if err = s.restore(c.Origin); err == nil {
		err = s.loadCA(c.DataDir)
	}
	if err == nil {
		err = s.configure(c)
	}
	if err != nil {
		db.Close()
		return nil, err
	}
	s.ledger = newLedger(db)
	return s, nil
}

func (s *Site) Close() error {
	return errors.Join(s.ledger.close(), s.db.Close())
}
