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
	if applied != version || (version < 1 || version > 7) || !validID(s.SiteID) {
		return errors.New("invalid site or schema version")
	}
	if version >= 2 {
		if _, err := s.owner(); err != nil {
			return err
		}
	}
	if version >= 7 {
		var count int
		if err := s.db.QueryRow("SELECT count(p.daily_bytes+d.up_bytes+p.normal_bytes_per_second) FROM plans p,usage_day d WHERE 0").Scan(&count); err != nil {
			return err
		}
	}
	if version >= 6 {
		var count int
		if err := s.db.QueryRow("SELECT count(legacy_ignore_invite) FROM enrollments WHERE 0").Scan(&count); err != nil {
			return err
		}
	}
	if version >= 5 {
		var plan string
		if err := s.db.QueryRow("SELECT registration_plan FROM site WHERE id=1").Scan(&plan); err != nil {
			return err
		}
		if err := s.checkSharedPlan(plan); err != nil {
			return err
		}
	}
	if version >= 4 {
		if _, _, err := s.registration(); err != nil {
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

const closeRegistration = "UPDATE site SET registration_left=0,registration_total=0,registration_plan='default' WHERE id=1 AND registration_total>0"

func (s *Site) registration() (total, left int, err error) {
	err = s.db.QueryRow("SELECT registration_total,registration_left FROM site WHERE id=1").Scan(&total, &left)
	return
}

type enrollment struct {
	ID        string `json:"enrollment_id"`
	Invite    string `json:"invite_code"`
	SiteToken string `json:"site_token"`
	Username  string `json:"username"`
	Password  string `json:"password"`
}

func (e enrollment) sum() []byte {
	return digest("enrollment", e.ID, e.Invite, e.SiteToken, e.Username)
}

var (
	errInviteTaken   = errors.New("invite already issued")
	errInvalid       = errors.New("invalid request")
	errDenied        = errors.New("admission denied")
	errLogin         = errors.New("invalid login")
	errConflict      = errors.New("revision conflict")
	errUsernameTaken = errors.New("username taken")
	errExpired       = errors.New("expired code")
	errLimited       = errors.New("too many requests")
	errBusy          = errors.New("busy")
)

func (e *environment) admitted(token string) bool {
	return e.AuthMode != "static_token" || subtle.ConstantTimeCompare(e.tokenDigest, digest("site", token)) == 1
}

func (s *Site) lookupEnrollment(e enrollment, ip string) (string, error) {
	// A replay still proves the original password; never persist a fast
	// digest of the password for idempotency.
	var account string
	var previous, stored []byte
	var legacy bool
	err := s.db.QueryRow(`SELECT e.request_digest,e.account_id,a.password_hash,e.legacy_ignore_invite FROM enrollments e
        JOIN accounts a ON a.id=e.account_id WHERE enrollment_id=?`, e.ID).Scan(&previous, &account, &stored, &legacy)
	if err == nil {
		if legacy && subtle.ConstantTimeCompare(previous, e.sum()) != 1 {
			e.Invite = ""
		}
		if subtle.ConstantTimeCompare(previous, e.sum()) != 1 {
			return "", errConflict
		}
		if !s.limits.allow("retry", ip, 10, 5, s.now()) {
			return "", errLimited
		}
		if err := checkPassword(e.Password, stored); err != nil {
			if err == errLogin {
				return "", errConflict
			}
			return "", err
		}
		return account, nil
	}
	return "", err
}

// The admission limit is charged after lookup of the idempotency key, before
// the invitation is checked. A lost acknowledgement never costs a second use.
func (s *Site) enroll(e enrollment, ip string) (string, bool, error) {
	if !validID(e.ID) || !validUsername(e.Username) || !validPassword(e.Password) {
		return "", false, errInvalid
	}
	if id, err := s.lookupEnrollment(e, ip); !errors.Is(err, sql.ErrNoRows) {
		return id, false, err
	}
	if !s.limits.allow("enroll", ip, 10, 5, s.now()) {
		return "", false, errLimited
	}
	if !s.current.Load().admitted(e.SiteToken) {
		return "", false, errDenied
	}
	hash, err := hashPassword(e.Password, nil)
	if err != nil {
		return "", false, err
	}
	s.management.changes.Lock()
	var account string
	err = transaction(s.db, func(tx *sql.Tx) error {
		// Another request may have completed while we hashed.
		if err := tx.QueryRow("SELECT account_id FROM enrollments WHERE enrollment_id=?", e.ID).Scan(&account); err == nil {
			return errConflict
		} else if !errors.Is(err, sql.ErrNoRows) {
			return err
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
		switch {
		case env.AuthMode == "static_token":
			// Site-token registration never consumes an invitation or a public place.
		case e.Invite != "":
			err := tx.QueryRow(`UPDATE invites SET used=used+1
                WHERE digest=? AND revoked_at IS NULL AND used<max_uses AND (expires_at IS NULL OR expires_at>?)
                RETURNING id,plan_id`, digest("invite", e.Invite), now).Scan(&invite, &plan)
			if errors.Is(err, sql.ErrNoRows) {
				return errDenied
			}
			if err != nil {
				return err
			}
		case env.AuthMode == "none":
			plan = env.openPlan()
		default:
			err := tx.QueryRow(`UPDATE site SET registration_left=registration_left-1
                WHERE id=1 AND registration_left>0 RETURNING registration_plan`).Scan(&plan)
			if errors.Is(err, sql.ErrNoRows) {
				return errDenied
			}
			if err != nil {
				return err
			}
		}
		account = uuid.NewString()
		result, err := tx.Exec(`INSERT INTO accounts(id,discovery_tag,plan_id,status,created_at,username,password_hash)
            VALUES(?,?,?,'active',?,?,?) ON CONFLICT(username) DO NOTHING`, account, secret(16), plan, now, e.Username, hash)
		if err != nil {
			return err
		}
		if n, err := result.RowsAffected(); err != nil {
			return err
		} else if n == 0 {
			return errUsernameTaken
		}
		_, err = tx.Exec("INSERT INTO enrollments(enrollment_id,invite_id,account_id,request_digest,created_at) VALUES(?,?,?,?,?)", e.ID, invite, account, e.sum(), now)
		return err
	})
	if err == nil {
		s.management.revision++
	}
	s.management.changes.Unlock()
	if err == errConflict {
		id, err := s.lookupEnrollment(e, ip)
		return id, false, err
	}
	return account, err == nil, err
}
