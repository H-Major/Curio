package site

import (
	"crypto/subtle"
	"database/sql"
	"encoding/base64"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/google/uuid"
)

const (
	sessionCookie = "__Host-curio-relay"
	handoffCookie = "__Secure-curio-handoff"
	lifetime      = 90 * 24 * time.Hour
	prefix        = "/relay/v1"
)

func (s *Site) lookup(field string, value any) (Session, error) {
	var u Session
	var expires int64
	err := s.db.QueryRow(`SELECT a.username,l.id,l.account_id,l.client,l.expires_at,coalesce(l.context_id,'')
        FROM logins l JOIN accounts a ON l.account_id=a.id
        WHERE a.status<>'banned' AND l.revoked_at IS NULL AND l.expires_at>? AND `+field+"=?", s.now().Unix(), value).
		Scan(&u.Username, &u.LoginID, &u.AccountID, &u.Client, &expires, &u.ContextID)
	if errors.Is(err, sql.ErrNoRows) {
		return Session{}, errLogin
	}
	if err != nil {
		return Session{}, err
	}
	u.ExpiresAt = time.Unix(expires, 0).UTC()
	return u, nil
}

func csrf(token string) string { return base64.RawURLEncoding.EncodeToString(digest("csrf", token)) }
func cookieName(ctx string) string {
	if ctx != "" {
		return handoffCookie
	}
	return sessionCookie
}

// Include the marker in the stored digest so renewal preserves the original
// cookie lifetime without a schema change. Legacy tokens stay persistent.
const sessionOnlyPrefix = "session."

func saveCookie(w http.ResponseWriter, ctx string, token string, expires time.Time) {
	path := "/"
	if ctx != "" {
		path = prefix + "/contexts/" + ctx + "/"
	}
	c := &http.Cookie{Name: cookieName(ctx), Value: token, Secure: true, HttpOnly: true, Path: path, SameSite: http.SameSiteLaxMode, Expires: expires}
	if token == "" {
		c.MaxAge = -1
	} else if strings.HasPrefix(token, sessionOnlyPrefix) {
		c.Expires = time.Time{}
	}
	http.SetCookie(w, c)
}

func (s *Site) touch(id string) {
	s.presence.Lock()
	defer s.presence.Unlock()
	s.presence.seen[id] = s.now()
}

func (s *Site) authenticate(r *http.Request) (Session, error) {
	ctx := r.PathValue("context")
	var client, token string
	if auth := r.Header.Values("Authorization"); len(auth) != 0 {
		if len(auth) != 1 || len(r.Header.Values("Origin")) != 0 || ctx != "" || r.Header.Get("Cookie") != "" {
			return Session{}, errDenied
		}
		bearer, ok := strings.CutPrefix(auth[0], "Bearer ")
		if !ok {
			return Session{}, errLogin
		}
		token = bearer
		client = "node"
	} else {
		client = "web"
		cookies := r.CookiesNamed(cookieName(ctx))
		if len(cookies) != 1 {
			return Session{}, errLogin
		}
		token = cookies[0].Value
		if (r.Method != "GET" || r.Header.Get("Upgrade") != "") && r.Header.Get("Origin") != s.Config().Origin {
			return Session{}, errDenied
		}
	}
	raw := token
	if client == "web" {
		raw = strings.TrimPrefix(token, sessionOnlyPrefix)
	}
	if !validSecret(raw) {
		return Session{}, errLogin
	}
	u, err := s.lookup("l.token_digest", digest("token", ctx, token))
	if err != nil {
		return Session{}, err
	}
	if u.ContextID != ctx || u.Client != client {
		return Session{}, errLogin
	}
	if client == "web" {
		u.CSRF = csrf(token)
		if id := r.Header.Get("X-Session-Id"); r.Method == "GET" && id != "" && id != u.LoginID {
			return Session{}, errLogin
		}
		if r.Method != "GET" && (r.Header.Get("X-Session-Id") != u.LoginID ||
			subtle.ConstantTimeCompare([]byte(u.CSRF), []byte(r.Header.Get("X-CSRF-Token"))) != 1) {
			return Session{}, errDenied
		}
	}
	s.touch(u.LoginID)
	return u, nil
}

type loginRequest struct {
	CookieLifetime string `json:"cookie_lifetime,omitempty"`
	Username       string `json:"username"`
	Password       string `json:"password"`
	Kind           string `json:"kind"`
	Credential     string `json:"credential"`
	Client         string `json:"client"`
	SiteToken      string `json:"site_token"`
}

func (s *Site) signIn(req loginRequest, existing Session, peer string) (Session, string, string, error) {
	if req.CookieLifetime != "" && (req.CookieLifetime != "session" || req.Client != "web" || req.Kind != "") {
		return Session{}, "", "", errInvalid
	}
	var passwordAccount string
	switch req.Kind {
	case "":
		if req.Credential != "" {
			return Session{}, "", "", errInvalid
		}
		if !s.current.Load().admitted(req.SiteToken) {
			return Session{}, "", "", errDenied
		}
		var err error
		passwordAccount, err = s.verifyPassword(req, peer)
		if err != nil {
			return Session{}, "", "", err
		}
	case "browser_code":
		if req.Client != "web" || !validSecret(req.Credential) || req.Username != "" || req.Password != "" {
			return Session{}, "", "", errDenied
		}
	default:
		return Session{}, "", "", errInvalid
	}
	now := s.now().UTC().Truncate(time.Second)
	next := Session{LoginID: uuid.NewString(), Client: req.Client, ExpiresAt: now.Add(lifetime)}
	token := secret(32)
	if req.CookieLifetime == "session" {
		token = sessionOnlyPrefix + token
	}
	var target sql.NullString
	err := transaction(s.db, func(tx *sql.Tx) error {
		switch req.Kind {
		case "":
			if !s.current.Load().admitted(req.SiteToken) {
				return errDenied
			}
			err := tx.QueryRow("SELECT id,username FROM accounts WHERE id=? AND status<>'banned'", passwordAccount).Scan(&next.AccountID, &next.Username)
			if errors.Is(err, sql.ErrNoRows) {
				return errLogin
			}
			if err != nil {
				return err
			}
		case "browser_code":
			hash := digest("browser", req.Credential)
			err := tx.QueryRow(`SELECT a.username,l.account_id,c.target_machine_id FROM browser_codes c
                JOIN logins l ON c.login_id=l.id JOIN accounts a ON l.account_id=a.id
                WHERE c.digest=? AND c.target_machine_id IS NOT NULL AND c.consumed_at IS NULL AND c.expires_at>?
                AND l.revoked_at IS NULL AND l.expires_at>? AND a.status<>'banned'`, hash, now.Unix(), now.Unix()).Scan(&next.Username, &next.AccountID, &target)
			if errors.Is(err, sql.ErrNoRows) {
				return errExpired
			}
			if err != nil {
				return err
			}
			if err := one(tx.Exec("UPDATE browser_codes SET consumed_at=?,target_machine_id=NULL WHERE digest=? AND consumed_at IS NULL", now.Unix(), hash)); err != nil {
				return err
			}
		default:
			return errInvalid
		}
		var ctx sql.NullString
		if existing.LoginID != "" {
			var id string
			if err := tx.QueryRow("SELECT id FROM logins WHERE id=? AND revoked_at IS NULL AND expires_at>?", existing.LoginID, now.Unix()).Scan(&id); err != nil {
				return errLogin
			}
			if existing.AccountID == next.AccountID {
				next = existing
				token = ""
				return nil
			}
			// Keep other already-open tabs on their original browser login.
			next.ContextID = uuid.NewString()
			ctx = sql.NullString{String: next.ContextID, Valid: true}
		}
		if req.Client == "web" {
			next.CSRF = csrf(token)
		}
		_, err := tx.Exec(`INSERT INTO logins VALUES(?,?,?,?,?,?,?,NULL)`, next.LoginID, next.AccountID, digest("token", next.ContextID, token), req.Client, ctx, now.Unix(), next.ExpiresAt.Unix())
		return err
	})
	return next, token, target.String, err
}

func one(result sql.Result, err error) error {
	if err != nil {
		return err
	}
	n, err := result.RowsAffected()
	if err != nil {
		return err
	}
	if n != 1 {
		return errLogin
	}
	return nil
}

func (s *Site) renew(u Session) (Session, error) {
	now := s.now().UTC().Truncate(time.Second)
	if u.ExpiresAt.Sub(now) > lifetime/3 {
		return u, nil
	}
	var expiry int64
	err := s.db.QueryRow(`UPDATE logins SET expires_at=CASE WHEN expires_at<=? THEN ? ELSE expires_at END
         WHERE id=? AND revoked_at IS NULL AND expires_at>? RETURNING expires_at`,
		now.Add(lifetime/3).Unix(), now.Add(lifetime).Unix(), u.LoginID, now.Unix()).Scan(&expiry)
	if errors.Is(err, sql.ErrNoRows) {
		return Session{}, errLogin
	}
	u.ExpiresAt = time.Unix(expiry, 0).UTC()
	return u, err
}

func (s *Site) loginResult(u Session, token, target string) (map[string]any, error) {
	usage, err := s.summary(u.AccountID)
	if err != nil {
		return nil, err
	}
	result := map[string]any{"username": u.Username, "site_id": s.SiteID, "relay_account_id": u.AccountID, "login_id": u.LoginID,
		"mode": s.Config().AuthMode, "expires_at": u.ExpiresAt, "usage": usage}
	if u.Client == "web" {
		result["csrf_token"] = u.CSRF
	} else if token != "" {
		result["token"] = token
	}
	if target != "" {
		result["target_machine_id"] = target
	}
	if u.ContextID != "" {
		result["context_id"] = u.ContextID
	}
	return result, nil
}

func (s *Site) browserCode(u Session, target string) (map[string]any, error) {
	if !validID(target) {
		return nil, errInvalid
	}
	ttl := time.Minute
	token := secret(32)
	now := s.now().UTC().Truncate(time.Second)
	until := now.Add(ttl)
	err := one(s.db.Exec(`INSERT INTO browser_codes
        SELECT ?,id,?,?,NULL FROM logins WHERE id=? AND expires_at>? AND revoked_at IS NULL`,
		digest("browser", token), target, until.Unix(), u.LoginID, now.Unix()))
	return map[string]any{"code": token, "expires_at": until}, err
}

func (s *Site) sessions(u Session) (map[string]any, error) {
	// Copy rows first: relay callbacks may themselves need the database.
	rows, err := s.db.Query("SELECT id,client FROM logins WHERE account_id=? AND revoked_at IS NULL AND expires_at>? ORDER BY created_at DESC", u.AccountID, s.now().Unix())
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var list []Session
	for rows.Next() {
		var v Session
		if err := rows.Scan(&v.LoginID, &v.Client); err != nil {
			return nil, err
		}
		list = append(list, v)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	out := []map[string]any{}
	for _, v := range list {
		active := u.LoginID == v.LoginID || s.online != nil && s.online(v.LoginID)
		if !active {
			continue
		}
		s.presence.Lock()
		seen := s.presence.seen[v.LoginID]
		s.presence.Unlock()
		if seen.IsZero() {
			seen = s.now()
		}
		out = append(out, map[string]any{"login_id": v.LoginID, "client": v.Client, "current": v.LoginID == u.LoginID, "last_active_at": seen.UTC()})
	}
	return map[string]any{"items": out}, nil
}

// Use the same transaction for single-login logout, account ban and bulk
// suspension. Existing certificate expiry is preserved for offline sync.
func revokeLogins(tx *sql.Tx, account, login string, now int64) ([]string, error) {
	rows, err := tx.Query(`UPDATE logins SET revoked_at=? WHERE account_id=? AND (id=? OR ?='')
        AND revoked_at IS NULL AND expires_at>? RETURNING id,client`, now, account, login, login, now)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var ids []string
	node := false
	for rows.Next() {
		var id, client string
		if err := rows.Scan(&id, &client); err != nil {
			return nil, err
		}
		node = node || client == "node"
		ids = append(ids, id)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if node {
		if _, err := tx.Exec("UPDATE accounts SET revocation_revision=revocation_revision+1 WHERE id=?", account); err != nil {
			return nil, err
		}
	}
	_, err = tx.Exec(`DELETE FROM browser_codes WHERE login_id IN
        (SELECT id FROM logins WHERE account_id=? AND revoked_at IS NOT NULL)`, account)
	return ids, err
}

func (s *Site) afterRevoke(ids []string) {
	for _, id := range ids {
		s.presence.Lock()
		delete(s.presence.seen, id)
		s.presence.Unlock()
		if s.revoke != nil {
			s.revoke(id)
		}
	}
}

func (s *Site) logout(u Session, id string) error {
	if !validID(id) {
		return errInvalid
	}
	var ids []string
	err := transaction(s.db, func(tx *sql.Tx) error {
		var err error
		ids, err = revokeLogins(tx, u.AccountID, id, s.now().Unix())
		return err
	})
	if err == nil {
		s.afterRevoke(ids)
	}
	return err
}
