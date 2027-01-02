package site

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"math"
	"mime"
	"net"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/google/uuid"
)

var Version = "0.4.6"

type counters struct {
	bytes    atomic.Int64
	issued   atomic.Int64
	enrolled atomic.Int64
	limited  atomic.Int64
	banned   atomic.Int64
}

type bucket struct {
	tokens float64
	since  time.Time
}

type limiter struct {
	mu      sync.Mutex
	buckets map[string]bucket
	sweep   time.Time
}

func (l *limiter) allow(action, peer string, rate, burst int, t time.Time) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.buckets == nil {
		l.buckets = make(map[string]bucket)
	}
	if !t.Before(l.sweep) {
		for key, b := range l.buckets {
			if t.Sub(b.since) >= 2*time.Minute {
				delete(l.buckets, key)
			}
		}
		l.sweep = t.Add(time.Minute)
	}
	key := action + "/" + peer
	b, ok := l.buckets[key]
	if !ok {
		if len(l.buckets) >= 100000 {
			return false
		}
		b.tokens = float64(burst)
	} else {
		b.tokens = math.Min(float64(burst), b.tokens+t.Sub(b.since).Minutes()*float64(rate))
	}
	b.since = t
	pass := b.tokens >= 1
	if pass {
		b.tokens--
	}
	l.buckets[key] = b
	return pass
}

func (e *environment) peer(r *http.Request) string {
	addr, _, _ := net.SplitHostPort(r.RemoteAddr)
	if e.TrustedProxy != "" && addr == e.TrustedProxy {
		if ip := net.ParseIP(r.Header.Get("X-Real-IP")); ip != nil {
			return ip.String()
		}
	}
	return addr
}

func jsonResponse(w http.ResponseWriter, status int, v any) {
	if status == 204 {
		w.WriteHeader(status)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(v)
}

func (s *Site) failure(w http.ResponseWriter, err error) {
	status, code := 503, "BUSY"
	switch {
	case errors.Is(err, errInviteTaken):
		status, code = 422, "INVITE_TAKEN"
	case errors.Is(err, errInvalid):
		status, code = 422, "INVALID_REQUEST"
	case errors.Is(err, errDenied):
		status, code = 403, "ADMISSION_DENIED"
	case errors.Is(err, errLogin):
		status, code = 401, "LOGIN_INVALID"
	case errors.Is(err, errUsernameTaken):
		status, code = 409, "USERNAME_TAKEN"
	case errors.Is(err, errConflict):
		status, code = 409, "REVISION_CONFLICT"
	case errors.Is(err, errExpired):
		status, code = 410, "CODE_EXPIRED"
	case errors.Is(err, errLimited):
		status, code = 429, "RATE_LIMITED"
		s.stats.limited.Add(1)
	}
	body := map[string]any{"code": code, "request_id": uuid.NewString()}
	if status == 429 || status == 503 {
		seconds := int64(6)
		var backoff passwordRetryAfter
		if errors.As(err, &backoff) {
			seconds = int64((time.Duration(backoff) + time.Second - 1) / time.Second)
		}
		w.Header().Set("Retry-After", strconv.FormatInt(seconds, 10))
		body["retry_after_ms"] = seconds * 1000
	}
	jsonResponse(w, status, body)
}

func decode(r *http.Request, v any) error {
	mt, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if err != nil || mt != "application/json" {
		return errInvalid
	}
	raw, err := io.ReadAll(io.LimitReader(r.Body, 65537))
	if err != nil || len(raw) > 65536 {
		return errInvalid
	}
	// All station management DTOs are flat objects. Do not allow duplicate
	// fields or case aliases to change an enrollment during decoding.
	tokens := json.NewDecoder(bytes.NewReader(raw))
	first, err := tokens.Token()
	if err != nil || first != json.Delim('{') {
		return errInvalid
	}
	seen := map[string]bool{}
	for tokens.More() {
		token, err := tokens.Token()
		name, ok := token.(string)
		if err != nil || !ok || seen[name] || name != strings.ToLower(name) {
			return errInvalid
		}
		seen[name] = true
		value, err := tokens.Token()
		if _, ok := value.(string); err != nil || !ok {
			return errInvalid
		}
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(v) != nil || decoder.Decode(new(any)) != io.EOF {
		return errInvalid
	}
	return nil
}

func webLoginAllowed(r *http.Request, origin string) bool {
	return r.Header.Get("Origin") == origin && len(r.Header.Values("Authorization")) == 0
}
func nativeLoginAllowed(r *http.Request) bool {
	return len(r.Header.Values("Origin")) == 0 && len(r.Header.Values("Authorization")) == 0 && len(r.Header.Values("Cookie")) == 0
}

func (s *Site) startSession(w http.ResponseWriter, r *http.Request, peer string) (any, error) {
	var req loginRequest
	if err := decode(r, &req); err != nil {
		return nil, err
	}
	var existing Session
	switch req.Client {
	case "web":
		if !webLoginAllowed(r, s.Config().Origin) {
			return nil, errDenied
		}
		if len(r.CookiesNamed(sessionCookie)) > 1 {
			return nil, errDenied
		}
		if len(r.CookiesNamed(sessionCookie)) > 0 {
			u, err := s.authenticate(r)
			if err != nil && !errors.Is(err, errLogin) {
				return nil, err
			}
			if err == nil {
				existing = u
			}
		}
	case "node":
		if !nativeLoginAllowed(r) {
			return nil, errDenied
		}
	default:
		return nil, errInvalid
	}
	if !s.limits.allow("auth", peer, 20, 20, s.now()) {
		return nil, errLimited
	}
	u, token, target, err := s.signIn(req, existing, peer)
	if err != nil {
		return nil, err
	}
	if u.Client == "web" && token != "" {
		saveCookie(w, u.ContextID, token, u.ExpiresAt)
	}
	return s.loginResult(u, token, target)
}

func (s *Site) private(w http.ResponseWriter, r *http.Request, path string, u Session) (int, any, error) {
	switch r.Method + " " + path {
	case "GET /session":
		v, err := s.loginResult(u, "", "")
		return 200, v, err
	case "POST /session/renew":
		var empty struct{}
		if err := decode(r, &empty); err != nil {
			return 0, nil, err
		}
		next, err := s.renew(u)
		if err != nil {
			return 0, nil, err
		}
		if u.Client == "web" {
			saveCookie(w, u.ContextID, r.CookiesNamed(cookieName(u.ContextID))[0].Value, next.ExpiresAt)
		}
		v, err := s.loginResult(next, "", "")
		return 200, v, err
	case "DELETE /session":
		if err := s.logout(u, u.LoginID); err != nil {
			return 0, nil, err
		}
		if u.Client == "web" {
			saveCookie(w, u.ContextID, "", time.Time{})
		}
		return 204, nil, nil
	case "GET /sessions":
		v, err := s.sessions(u)
		return 200, v, err
	case "GET /usage":
		v, err := s.summary(u.AccountID)
		return 200, v, err
	}
	if r.Method == "DELETE" && strings.HasPrefix(path, "/sessions/") {
		return 204, nil, s.logout(u, strings.TrimPrefix(path, "/sessions/"))
	}
	if u.Client != "node" || r.Method != "POST" {
		return 0, nil, errDenied
	}
	switch path {
	case "/browser-codes":
		var data struct {
			Target string `json:"target_machine_id"`
		}
		if err := decode(r, &data); err != nil {
			return 0, nil, err
		}
		v, err := s.browserCode(u, data.Target)
		return 201, v, err
	case "/direct-certificates":
		var data struct {
			Machine string `json:"machine_id"`
			CSR     string `json:"csr_der"`
		}
		if err := decode(r, &data); err != nil {
			return 0, nil, err
		}
		v, err := s.signDirect(u, data.Machine, data.CSR)
		return 201, v, err
	default:
		return 0, nil, errInvalid
	}
}

func (s *Site) meta() (map[string]any, error) {
	mode := s.Config().AuthMode
	if mode == "invite_code" {
		_, left, err := s.registration()
		if err != nil {
			return nil, err
		}
		if left > 0 {
			mode = "none"
		}
	}
	health := "ready"
	if s.draining.Load() {
		health = "draining"
	}
	return map[string]any{"health": health, "password_login": true, "auth_mode": mode, "stun": append([]string{}, s.Config().STUN...),
		"version": map[string]any{"wire_major": 1, "wire_minor": 0, "api_protocol_major": 1, "api_protocol_minor": 0, "app_version": Version,
			"features": []string{"portal_mount_v1", "projection_v1", "p2p_ice_v1", "path_resume_v1"}}}, nil
}

// Strip an authenticated handoff prefix exactly once. The gateway cannot
// select an identity by path and never receives the bearer or browser cookies.
func (s *Site) Handler(gateway http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		env := s.current.Load()
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Cache-Control", "no-store")
		if !strings.EqualFold(r.Host, strings.TrimPrefix(env.Origin, "https://")) ||
			(env.TLSMode != "proxy" && r.TLS == nil) ||
			len(r.Header.Values("Origin")) > 1 ||
			(r.Header.Get("Origin") != "" && r.Header.Get("Origin") != env.Origin) {
			s.failure(w, errDenied)
			return
		}
		if r.URL.Path == "/admin" || strings.HasPrefix(r.URL.Path, "/admin/") {
			s.adminHTTP(w, r)
			return
		}
		if len(r.Header.Values("X-Curio-Admin")) != 0 {
			s.failure(w, errDenied)
			return
		}
		if r.URL.Path == "/api/release/update" {
			s.pushIntro(w, r, env)
			return
		}
		if !strings.HasPrefix(r.URL.Path, prefix+"/") {
			gateway.ServeHTTP(w, r)
			return
		}
		if r.URL.RawPath != "" || strings.Contains(r.URL.Path, "//") || strings.ContainsAny(r.URL.Path, "\\\x00") {
			s.failure(w, errInvalid)
			return
		}
		for _, name := range []string{"X-Session-Id", "X-CSRF-Token", "Authorization", "X-Curio-View"} {
			if len(r.Header.Values(name)) > 1 {
				s.failure(w, errInvalid)
				return
			}
		}
		path := strings.TrimPrefix(r.URL.Path, prefix)
		if r.Method == "GET" && path == "/meta" && r.URL.RawQuery == "" {
			meta, err := s.meta()
			if err != nil {
				s.failure(w, err)
				return
			}
			jsonResponse(w, 200, meta)
			return
		}
		if s.draining.Load() {
			s.failure(w, errBusy)
			return
		}
		if token := r.Header.Get("Sec-Fetch-Site"); token != "" && token != "same-origin" && token != "none" {
			s.failure(w, errDenied)
			return
		}
		if strings.HasPrefix(path, "/contexts/") {
			ctx, rest, ok := strings.Cut(strings.TrimPrefix(path, "/contexts/"), "/")
			if !ok || !validID(ctx) {
				s.failure(w, errDenied)
				return
			}
			r = r.Clone(r.Context())
			r.SetPathValue("context", ctx)
			path = "/" + rest
			r.URL.Path = prefix + path
		}
		// A compatibility import may retry exactly once with a fresh module URL.
		if r.Method == "GET" && strings.HasPrefix(path, "/bundles/") && r.URL.RawQuery == "retry=1" {
			r = r.Clone(r.Context())
			r.URL.RawQuery = ""
		}
		if !strings.HasPrefix(path, "/links/") && r.URL.RawQuery != "" {
			s.failure(w, errInvalid)
			return
		}
		if r.Method == "POST" && !strings.HasPrefix(path, "/links/") {
			ctrl := http.NewResponseController(w)
			ctrl.SetReadDeadline(time.Now().Add(15 * time.Second))
			defer ctrl.SetReadDeadline(time.Time{})
		}
		status := 201
		var result any
		var err error
		switch {
		case path == "/accounts" && r.Method == "POST" && r.PathValue("context") == "":
			if !nativeLoginAllowed(r) {
				s.failure(w, errDenied)
				return
			}
			var e enrollment
			if err = decode(r, &e); err != nil {
				break
			}
			var id string
			var created bool
			id, created, err = s.enroll(e, env.peer(r))
			if err == nil && created {
				s.stats.enrolled.Add(1)
			}
			if !created {
				status = 200
			}
			result = map[string]any{"site_id": s.SiteID, "relay_account_id": id}
		case path == "/sessions" && r.Method == "POST" && r.PathValue("context") == "":
			result, err = s.startSession(w, r, env.peer(r))
		default:
			var u Session
			u, err = s.authenticate(r)
			if err != nil {
				break
			}
			switch {
			case strings.HasPrefix(path, "/links/"), path == "/links", path == "/machines", path == "/events", strings.HasPrefix(path, "/bundles/"), path == "/control", path == "/data":
				if (path == "/control" || path == "/data") != (u.Client == "node") {
					s.failure(w, errDenied)
					return
				}
				req := r.Clone(withSession(r, u).Context())
				req.Header.Del("Cookie")
				req.Header.Del("Authorization")
				gateway.ServeHTTP(w, req)
				return
			default:
				status, result, err = s.private(w, r, path, u)
			}
		}
		if err != nil {
			s.failure(w, err)
			return
		}
		jsonResponse(w, status, result)
	})
}
