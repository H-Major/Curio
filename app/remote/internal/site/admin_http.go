package site

import (
	"embed"
	"encoding/json"
	"io"
	"net/http"
	"strings"
	"time"
)

//go:embed console
var console embed.FS

type adminInput struct {
	Q, Status, Invite                         string
	Name, Password, Key, NewPassword, Section string
	Revision                                  *int64
	Command                                   command
	Page                                      int
	Source, Action, Target, Result            string
	From, Until                               int64
}

func (s *Site) adminHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
	w.Header().Set("Cross-Origin-Opener-Policy", "same-origin")
	w.Header().Set("Cross-Origin-Resource-Policy", "same-origin")
	if r.URL.RawPath != "" || r.URL.RawQuery != "" || s.draining.Load() {
		s.failure(w, errDenied)
		return
	}
	if r.Method == "GET" {
		file := strings.TrimPrefix(r.URL.Path, "/admin")
		switch file {
		case "", "/":
			file = "/index.html"
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
		case "/admin.css":
			w.Header().Set("Content-Type", "text/css; charset=utf-8")
		case "/admin.js", "/panels.js":
			w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
		default:
			http.NotFound(w, r)
			return
		}
		body, err := console.ReadFile("console" + file)
		if err != nil {
			http.NotFound(w, r)
			return
		}
		w.Write(body)
		return
	}
	op, ok := strings.CutPrefix(r.URL.Path, "/admin/api/")
	if !ok || r.Method != "POST" || !webLoginAllowed(r, s.Config().Origin) || len(r.Header.Values("X-Curio-Admin")) > 1 || len(r.Header.Values("Cookie")) > 0 || r.Header.Get("Content-Type") != "application/json" {
		s.failure(w, errDenied)
		return
	}
	ctrl := http.NewResponseController(w)
	ctrl.SetReadDeadline(time.Now().Add(10 * time.Second))
	defer ctrl.SetReadDeadline(time.Time{})
	var input adminInput
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 16384))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&input) != nil || decoder.Decode(new(any)) != io.EOF {
		s.failure(w, errInvalid)
		return
	}
	m := &s.management
	if op == "register" || op == "login" || op == "password" {
		if !m.limits.allow("admin", s.current.Load().peer(r), 10, 8, s.now()) || !m.limits.allow("total", "", 60, 20, s.now()) {
			s.failure(w, errLimited)
			return
		}
	}
	m.Lock()
	output, err := s.adminRequest(op, r.Header.Get("X-Curio-Admin"), input)
	m.Unlock()
	if err != nil {
		s.failure(w, err)
		return
	}
	jsonResponse(w, 200, output)
}

func (s *Site) adminRequest(op, token string, input adminInput) (any, error) {
	m := &s.management
	if op == "state" {
		a, err := s.owner()
		return map[string]bool{"register": a.Name == ""}, err
	}
	k := string(digest("admin", token))
	session, found := m.sessions[k]
	if op != "register" && op != "login" && (!found || !session.valid(s.now())) {
		delete(m.sessions, k)
		return nil, errLogin
	}
	switch op {
	case "register", "login", "password":
		return s.audited("Web", command{Op: op}, func() (any, error) { return s.authenticateAdmin(op, input) })
	case "logout":
		return s.audited("Web", command{Op: op}, func() (any, error) { delete(m.sessions, k); return nil, nil })
	case "snapshot":
		return s.snapshot(input)
	case "apply", "touch":
		session.last = s.now()
		m.sessions[k] = session
		if op == "touch" {
			return nil, nil
		}
		if input.Revision == nil {
			return nil, errInvalid
		}
		return s.apply(input)
	default:
		return nil, errInvalid
	}
}
