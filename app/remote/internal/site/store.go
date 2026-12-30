package site

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"database/sql"
	_ "embed"
	"encoding/base64"
	"encoding/binary"
	"errors"
	"net/url"
	"path/filepath"
	"runtime"
	"time"

	"github.com/google/uuid"
	_ "modernc.org/sqlite"
)

//go:embed schema.sql
var schema string

func validID(v string) bool {
	id, err := uuid.Parse(v)
	return err == nil && id != uuid.Nil && id.String() == v
}

func secret(n int) string {
	b := make([]byte, n)
	rand.Read(b)
	return base64.RawURLEncoding.EncodeToString(b)
}
func validSecret(v string) bool {
	b, err := base64.RawURLEncoding.Strict().DecodeString(v)
	return err == nil && len(b) == 32 && len(v) == 43
}

func digest(kind string, values ...string) []byte {
	h := sha256.New()
	h.Write([]byte("curio-relay/" + kind + "\x00"))
	for _, v := range values {
		h.Write(binary.BigEndian.AppendUint32(nil, uint32(len(v))))
		h.Write([]byte(v))
	}
	return h.Sum(nil)
}

func connect(path string) (*sql.DB, error) {
	p := filepath.ToSlash(path)
	if runtime.GOOS == "windows" {
		p = "/" + p
	}
	u := url.URL{Scheme: "file", Path: p, RawQuery: "mode=rw&_txlock=immediate&_pragma=foreign_keys(1)&_pragma=busy_timeout(5000)&_pragma=synchronous(FULL)"}
	db, err := sql.Open("sqlite", u.String())
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	return db, nil
}

func transaction(db *sql.DB, fn func(*sql.Tx) error) error {
	tx, err := db.Begin()
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if err = fn(tx); err != nil {
		return err
	}
	return tx.Commit()
}

func initSchema(db *sql.DB, c Config, id string) error {
	if _, err := db.Exec("PRAGMA journal_mode=WAL"); err != nil {
		return err
	}
	return transaction(db, func(tx *sql.Tx) error {
		if _, err := tx.Exec(schema); err != nil {
			return err
		}
		t := time.Now().Unix()
		if _, err := tx.Exec("INSERT INTO site VALUES(1,?,?,1,?)", id, c.Origin, t); err != nil {
			return err
		}
		if _, err := tx.Exec("INSERT INTO schema_migrations VALUES(1,?)", t); err != nil {
			return err
		}
		_, err := tx.Exec("INSERT INTO plans VALUES('default',?,?,?,1)", c.Plan.Slots, c.Plan.MonthlyBytes, c.Plan.OverageBytesPerSecond)
		return err
	})
}

func (s *Site) restore(origin string) error {
	var version int
	if err := s.db.QueryRow("SELECT site_id,schema_version FROM site WHERE id=1 AND origin=?", origin).Scan(&s.SiteID, &version); err != nil {
		return err
	}
	var applied int
	if err := s.db.QueryRow("SELECT max(version) FROM schema_migrations").Scan(&applied); err != nil {
		return err
	}
	if applied != version || (version != 1 && version != 2) || !validID(s.SiteID) {
		return errors.New("invalid site or schema version")
	}
	if version == 2 {
		if _, err := s.owner(); err != nil {
			return err
		}
	}
	var check string
	if err := s.db.QueryRow("PRAGMA quick_check").Scan(&check); err != nil || check != "ok" {
		return errors.New("failed database check")
	}
	var bad int
	if err := s.db.QueryRow("SELECT count(*) FROM pragma_foreign_key_check").Scan(&bad); err != nil || bad != 0 {
		return errors.New("invalid reference")
	}
	return nil
}

type enrollment struct {
	ID        string `json:"enrollment_id"`
	Invite    string `json:"invite_code"`
	SiteToken string `json:"site_token"`
	Pass      string `json:"pass"`
	Recovery  string `json:"recovery"`
}

func (e enrollment) sum() []byte {
	return digest("enrollment", e.ID, e.Invite, e.SiteToken, e.Pass, e.Recovery)
}

var (
	errInvalid  = errors.New("invalid request")
	errDenied   = errors.New("admission denied")
	errLogin    = errors.New("invalid login")
	errConflict = errors.New("revision conflict")
	errExpired  = errors.New("expired code")
	errLimited  = errors.New("too many requests")
	errBusy     = errors.New("busy")
)

func (e *environment) admitted(token string) bool {
	return e.AuthMode != "static_token" || subtle.ConstantTimeCompare(e.tokenDigest, digest("site", token)) == 1
}

// The admission limit is charged after lookup of the idempotency key, before
// the invitation is checked. A lost acknowledgement never costs a second use.
func (s *Site) enroll(e enrollment, ip string) (string, bool, error) {
	if !validID(e.ID) || !validSecret(e.Pass) || !validSecret(e.Recovery) || e.Recovery == e.Pass {
		return "", false, errInvalid
	}
	s.management.changes.Lock()
	defer s.management.changes.Unlock()
	var account string
	var created bool
	err := transaction(s.db, func(tx *sql.Tx) error {
		var prev []byte
		err := tx.QueryRow("SELECT request_digest,account_id FROM enrollments WHERE enrollment_id=?", e.ID).Scan(&prev, &account)
		if err == nil {
			if subtle.ConstantTimeCompare(prev, e.sum()) != 1 {
				return errConflict
			}
			return nil
		}
		if !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		if !s.limits.allow("enroll", ip, 10, 5, s.now()) {
			return errLimited
		}
		if !s.SettlementReady() {
			return errBusy
		}
		env := s.current.Load()
		if !env.admitted(e.SiteToken) {
			return errDenied
		}
		now := s.now().Unix()
		plan := "default"
		var invite sql.NullString
		if env.AuthMode == "invite_code" {
			err := tx.QueryRow(`UPDATE invites SET used=used+1
                WHERE digest=? AND revoked_at IS NULL AND used<max_uses AND (expires_at IS NULL OR expires_at>?)
                RETURNING id,plan_id`, digest("invite", e.Invite), now).Scan(&invite, &plan)
			if errors.Is(err, sql.ErrNoRows) {
				return errDenied
			}
			if err != nil {
				return err
			}
		}
		account = uuid.NewString()
		if _, err := tx.Exec("INSERT INTO accounts(id,discovery_tag,plan_id,status,created_at) VALUES(?,?,?,'active',?)", account, secret(16), plan, now); err != nil {
			return err
		}
		for kind, v := range map[string]string{"pass": e.Pass, "recovery": e.Recovery} {
			if _, err := tx.Exec("INSERT INTO credentials VALUES(?,?,?,?,?,NULL)", uuid.NewString(), account, kind, digest(kind, v), now); err != nil {
				return err
			}
		}
		_, err = tx.Exec("INSERT INTO enrollments VALUES(?,?,?,?,?)", e.ID, invite, account, e.sum(), now)
		created = true
		return err
	})
	if created && err == nil {
		s.management.revision++
	}
	return account, created, err
}
