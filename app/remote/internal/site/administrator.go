package site

import (
	"bytes"
	"database/sql"
	_ "embed"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"golang.org/x/crypto/bcrypt"
)

//go:embed admin_schema.sql
var adminSchema string

//go:embed quota_schema.sql
var quotaSchema string

type management struct {
	sync.Mutex                // Serializes management requests, including recovery and password changes.
	changes        sync.Mutex // Held across revision check + mutation, also by enrollment.
	revision       int64
	roundStartedAt int64 // First admin revision of this round. Sessions end on restart.
	path           string
	sessions       map[string]adminSession
	limits         limiter
	live           func() []OnlineItem
	disconnect     func(string) error
}
type adminSession struct{ start, last time.Time }

func (a adminSession) valid(now time.Time) bool {
	return now.Before(a.start.Add(12*time.Hour)) && now.Before(a.last.Add(30*time.Minute))
}

type owner struct {
	Name      string
	Hash, Key []byte
	Expires   int64
	Claimed   bool
}

func (s *Site) owner() (owner, error) {
	var a owner
	err := s.db.QueryRow("SELECT username,password,bootstrap,expires,claimed FROM administrator WHERE id=1").Scan(&a.Name, &a.Hash, &a.Key, &a.Expires, &a.Claimed)
	if err == nil && a.Name != "" {
		_, err = bcrypt.Cost(a.Hash)
	}
	return a, err
}

func (s *Site) keyFile() string { return filepath.Join(s.Config().DataDir, "admin.pending") }

func migrateEnrollmentRetry(tx *sql.Tx, legacy bool, now int64) error {
	if _, err := tx.Exec("ALTER TABLE enrollments ADD COLUMN legacy_ignore_invite INTEGER NOT NULL DEFAULT 0 CHECK(legacy_ignore_invite IN (0,1))"); err != nil {
		return err
	}
	if legacy {
		if _, err := tx.Exec("UPDATE enrollments SET legacy_ignore_invite=1 WHERE invite_id IS NULL"); err != nil {
			return err
		}
	}
	if _, err := tx.Exec("INSERT INTO schema_migrations VALUES(6,?)", now); err != nil {
		return err
	}
	return one(tx.Exec("UPDATE site SET schema_version=6 WHERE id=1 AND schema_version=5"))
}

//go:embed password_schema.sql
var passwordSchema string

func (s *Site) startManagement(path string, out io.Writer, interactive bool) error {
	m := &s.management
	m.path = path
	m.sessions = make(map[string]adminSession)
	var version int
	if err := s.db.QueryRow("SELECT schema_version FROM site WHERE id=1").Scan(&version); err != nil {
		return err
	}
	if version == 1 {
		key := secret(32)
		if err := os.Remove(s.keyFile()); err != nil && !os.IsNotExist(err) {
			return err
		}
		if err := writeNew(s.keyFile(), []byte(key)); err != nil {
			return err
		}
		now := s.now().Unix()
		err := transaction(s.db, func(tx *sql.Tx) error {
			if _, err := tx.Exec(adminSchema); err != nil {
				return err
			}
			if _, err := tx.Exec("INSERT INTO administrator(id,bootstrap,expires,claimed) VALUES(1,?,?,0)", digest("bootstrap", key), now+86400); err != nil {
				return err
			}
			if _, err := tx.Exec("INSERT INTO schema_migrations VALUES(2,?)", now); err != nil {
				return err
			}
			return one(tx.Exec("UPDATE site SET schema_version=2 WHERE id=1 AND schema_version=1"))
		})
		if err != nil {
			os.Remove(s.keyFile())
			return err
		}
	}
	if version < 3 {
		err := transaction(s.db, func(tx *sql.Tx) error {
			if _, err := tx.Exec(passwordSchema); err != nil {
				return err
			}
			if _, err := tx.Exec("INSERT INTO schema_migrations VALUES(3,?)", s.now().Unix()); err != nil {
				return err
			}
			return one(tx.Exec("UPDATE site SET schema_version=3 WHERE id=1 AND schema_version=2"))
		})
		if err != nil {
			return err
		}
	}
	if version < 4 {
		err := transaction(s.db, func(tx *sql.Tx) error {
			if _, err := tx.Exec(`ALTER TABLE site ADD COLUMN registration_total INTEGER NOT NULL DEFAULT 0 CHECK(registration_total>=0);
				ALTER TABLE site ADD COLUMN registration_left INTEGER NOT NULL DEFAULT 0 CHECK(registration_left BETWEEN 0 AND registration_total);`); err != nil {
				return err
			}
			if _, err := tx.Exec("INSERT INTO schema_migrations VALUES(4,?)", s.now().Unix()); err != nil {
				return err
			}
			return one(tx.Exec("UPDATE site SET schema_version=4 WHERE id=1 AND schema_version=3"))
		})
		if err != nil {
			return err
		}
	}
	if version < 5 {
		err := transaction(s.db, func(tx *sql.Tx) error {
			// Keep the legacy marker and both version transitions atomic.
			if _, err := tx.Exec(`ALTER TABLE site ADD COLUMN registration_plan TEXT NOT NULL DEFAULT 'default';
    UPDATE site SET registration_total=0 WHERE registration_left=0;`); err != nil {
				return err
			}
			if _, err := tx.Exec("INSERT INTO schema_migrations VALUES(5,?)", s.now().Unix()); err != nil {
				return err
			}
			if err := one(tx.Exec("UPDATE site SET schema_version=5 WHERE id=1 AND schema_version=4")); err != nil {
				return err
			}
			return migrateEnrollmentRetry(tx, true, s.now().Unix())
		})
		if err != nil {
			return err
		}
	} else if version == 5 {
		err := transaction(s.db, func(tx *sql.Tx) error {
			// Existing r0005 rows cannot be distinguished from new strict rows.
			return migrateEnrollmentRetry(tx, false, s.now().Unix())
		})
		if err != nil {
			return err
		}
	}
	if version < 7 {
		if err := transaction(s.db, func(tx *sql.Tx) error {
			if _, err := tx.Exec(quotaSchema); err != nil {
				return err
			}
			if err := syncDefaultPlan(tx, s.Config().Plan); err != nil {
				return err
			}
			if _, err := tx.Exec("INSERT INTO schema_migrations VALUES(7,?)", s.now().Unix()); err != nil {
				return err
			}
			return one(tx.Exec("UPDATE site SET schema_version=7 WHERE id=1 AND schema_version=6"))
		}); err != nil {
			return err
		}
	}
	if s.Config().AuthMode != "invite_code" {
		if _, err := s.db.Exec(closeRegistration); err != nil {
			return err
		}
	}
	a, err := s.owner()
	if err != nil {
		return err
	}
	fmt.Fprintln(out, "Curio Admin:", s.Config().Origin+"/admin")
	if a.Claimed || a.Expires <= s.now().Unix() {
		os.Remove(s.keyFile())
		if a.Name == "" {
			fmt.Fprintln(out, "Lost or expired key? Use curio-relay admin reissue --config", path)
		}
		return nil
	}
	if interactive && version == 1 {
		value, err := s.localOperation(command{Op: "admin claim"}, path)
		if err != nil {
			return err
		}
		fmt.Fprintln(out, value)
	} else {
		fmt.Fprintln(out, "Use an interactive terminal: curio-relay admin claim --config", path)
	}
	return nil
}

func (s *Site) cleanupManagement() {
	m := &s.management
	m.Lock()
	defer m.Unlock()
	if a, err := s.owner(); err == nil && (a.Claimed || a.Expires <= s.now().Unix()) {
		os.Remove(s.keyFile())
	}
	for k, v := range m.sessions {
		if !v.valid(s.now()) {
			delete(m.sessions, k)
		}
	}
}

func (s *Site) bootstrap(rotate bool) (any, error) {
	a, err := s.owner()
	if err != nil {
		return nil, err
	}
	if a.Name != "" {
		return nil, errConflict
	}
	var key string
	if rotate {
		key = secret(32)
		a.Expires = s.now().Unix() + 86400
		err = one(s.db.Exec("UPDATE administrator SET claimed=1,bootstrap=?,expires=? WHERE id=1 AND username=''", digest("bootstrap", key), a.Expires))
	} else {
		if a.Claimed || a.Expires <= s.now().Unix() {
			return nil, errExpired
		}
		if err = privateFile(s.keyFile()); err != nil {
			return nil, err
		}
		raw, e := os.ReadFile(s.keyFile())
		key = string(raw)
		if e != nil || !bytes.Equal(a.Key, digest("bootstrap", key)) {
			return nil, errDenied
		}
		err = one(s.db.Exec("UPDATE administrator SET claimed=1 WHERE id=1 AND claimed=0 AND username=''"))
	}
	if err != nil {
		return nil, err
	}
	os.Remove(s.keyFile())
	return map[string]string{"url": s.Config().Origin + "/admin", "key": key, "expires": time.Unix(a.Expires, 0).UTC().Format(time.RFC3339)}, nil
}

func goodPassword(p string) bool {
	return utf8.ValidString(p) && utf8.RuneCountInString(p) >= 12 && len(p) <= 72 && strings.TrimSpace(p) != ""
}
func (s *Site) setPassword(password string) error {
	if !goodPassword(password) {
		return errInvalid
	}
	hash, err := bcrypt.GenerateFromPassword([]byte(password), bcrypt.DefaultCost)
	if err != nil {
		return err
	}
	err = one(s.db.Exec("UPDATE administrator SET password=? WHERE id=1 AND username<>''", hash))
	if err == nil {
		clear(s.management.sessions)
	}
	return err
}

func (s *Site) authenticateAdmin(op string, in adminInput) (any, error) {
	a, err := s.owner()
	if err != nil {
		return nil, err
	}
	switch op {
	case "register":
		if a.Name != "" {
			return nil, errConflict
		}
		if !goodPassword(in.Password) || in.Name == "" || len(in.Name) > 64 || strings.TrimSpace(in.Name) != in.Name || strings.ContainsAny(in.Name, "\r\n\t") {
			return nil, errInvalid
		}
		if !a.Claimed || s.now().Unix() >= a.Expires || !bytes.Equal(a.Key, digest("bootstrap", in.Key)) {
			return nil, errDenied
		}
		hash, e := bcrypt.GenerateFromPassword([]byte(in.Password), bcrypt.DefaultCost)
		if e != nil {
			return nil, e
		}
		err = one(s.db.Exec("UPDATE administrator SET username=?, password=?, bootstrap=NULL, expires=0 WHERE id=1 AND username='' AND claimed=1 AND bootstrap=? AND expires>?", in.Name, hash, a.Key, s.now().Unix()))
		if err != nil {
			return nil, err
		}
		os.Remove(s.keyFile())
	case "login", "password":
		if a.Name == "" || len(in.Password) > 72 || bcrypt.CompareHashAndPassword(a.Hash, []byte(in.Password)) != nil || op == "login" && a.Name != in.Name {
			return nil, errDenied
		}
		if op == "password" {
			return nil, s.setPassword(in.NewPassword)
		}
	default:
		return nil, errInvalid
	}
	token := secret(32)
	sessions := s.management.sessions
	if len(sessions) >= 64 {
		var oldest string
		for k, v := range sessions {
			if oldest == "" || v.last.Before(sessions[oldest].last) {
				oldest = k
			}
		}
		delete(sessions, oldest)
	}
	sessions[string(digest("admin", token))] = adminSession{s.now(), s.now()}
	return map[string]string{"token": token}, nil
}
