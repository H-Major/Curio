package relay

import (
	"bytes"
	"context"
	"curio/remote/internal/site"
	. "curio/remote/internal/wire"
	"embed"
	"github.com/coder/websocket"
	"github.com/coder/websocket/wsjson"
	"github.com/google/uuid"
	"io"
	"mime"
	"net/http"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
)

//go:embed all:portal
var ui embed.FS

var introAsset = regexp.MustCompile(`^/intro/[0-9a-f]{16}/(assets/)?[a-zA-Z0-9_-][a-zA-Z0-9_.-]*$`)

func readIntro(dataDir, name string) ([]byte, error) {
	root, err := os.OpenRoot(filepath.Join(dataDir, "intro"))
	if err != nil {
		return nil, err
	}
	defer root.Close()
	return root.ReadFile(name)
}

var introTitle = regexp.MustCompile(`<title>[^<]*</title>`)

func static(w http.ResponseWriter, r *http.Request, dataDir, version string) {
	p := r.URL.Path
	if p == "/connect" || p == "/" {
		p = "/index.html"
	}
	if p != path.Clean(p) || strings.HasSuffix(p, ".map") || p == "/missing.txt" || r.Method != "GET" && r.Method != "HEAD" {
		http.NotFound(w, r)
		return
	}
	external := introAsset.MatchString(p)
	var b []byte
	var e error
	switch {
	case external:
		b, e = readIntro(dataDir, strings.TrimPrefix(p, "/intro/"))
	case p == "/index.html" && r.URL.Path != "/connect":
		w.Header().Set("X-Curio-Intro", "1")
		b, e = readIntro(dataDir, "index.html")
		if e != nil || len(b) == 0 {
			b, e = ui.ReadFile("portal/index.html")
		}
		// Bind the title and all download links to one snapshot before computing the ETag.
		title := `<title data-curio-release="` + version + `">Curio·v` + version + `</title>`
		b = introTitle.ReplaceAllLiteral(b, []byte(title))
	default:
		b, e = ui.ReadFile("portal" + p)
	}
	if e != nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Cache-Control", "no-cache")
	if external || strings.HasPrefix(p, "/assets/") {
		w.Header().Set("Cache-Control", "public,max-age=31536000,immutable")
	}
	w.Header().Set("Content-Type", mime.TypeByExtension(path.Ext(p)))
	w.Header().Set("ETag", `"`+Fingerprint(b)+`"`)
	w.Header().Set("Referrer-Policy", "no-referrer")
	http.ServeContent(w, r, p, time.Time{}, bytes.NewReader(b))
}
func (h *Hub) Drain(deadline time.Time) {
	h.mu.Lock()
	defer h.mu.Unlock()
	for _, n := range h.nodes {
		n.emit("server.draining", M{"deadline": deadline})
	}
}
func (h *Hub) Close() error {
	h.mu.Lock()
	defer h.mu.Unlock()
	for _, l := range h.links {
		l.close("shutdown")
	}
	for _, n := range h.nodes {
		n.cancel()
	}
	for _, v := range h.views {
		v.cancel()
	}
	return nil
}
func (h *Hub) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	p, ok := strings.CutPrefix(r.URL.Path, "/relay/v1/")
	if !ok {
		static(w, r, h.s.Config().DataDir, h.s.IntroVersion())
		return
	}
	u, ok := site.SessionOf(r)
	if !ok {
		Reply(w, 401, Failure("LOGIN_INVALID"))
		return
	}
	if u.Client == "node" {
		switch p {
		case "control":
			h.socket(w, r, u, true)
		case "data":
			h.data(w, r, u)
		default:
			http.NotFound(w, r)
		}
		return
	}
	if u.Client != "web" {
		http.NotFound(w, r)
		return
	}
	switch r.Method + " " + p {
	case "GET events":
		h.socket(w, r, u, false)
		return
	case "GET machines":
		h.mu.Lock()
		m := h.machines(u.AccountID, "")
		h.mu.Unlock()
		Reply(w, 200, M{"items": m})
		return
	case "POST links":
		b, e := io.ReadAll(io.LimitReader(r.Body, 65537))
		d := Parse(b)
		if e != nil || len(b) > 65536 || !Compatible(Map(d["version"])) || uuid.Validate(S(d, "view_id")) != nil || uuid.Validate(S(d, "machine_id")) != nil {
			Reply(w, 422, Failure("INVALID_REQUEST"))
			return
		}
		h.mu.Lock()
		view := S(d, "view_id")
		machine := S(d, "machine_id")
		for _, l := range h.links {
			if l.source.LoginID == u.LoginID && l.view == view && l.machine == machine {
				m := l.info()
				h.mu.Unlock()
				Reply(w, 200, m)
				return
			}
		}
		d["link_id"] = ID()
		d["attempt_id"] = ID()
		d["target_machine_id"] = machine
		l := h.prepare(u, nil, view, d)
		if l == nil {
			h.mu.Unlock()
			Reply(w, 404, Failure("HOST_UNAVAILABLE"))
			return
		}
		m := l.info()
		h.mu.Unlock()
		Reply(w, 202, m)
		return
	}
	parts := strings.SplitN(p, "/", 3)
	if len(parts) == 3 && parts[0] == "bundles" && r.Method == "GET" && path.Clean(p) == p {
		h.mu.Lock()
		var target *route
		for _, l := range h.links {
			if l.source.LoginID == u.LoginID && l.state == "ready" && l.renderer == "host" && l.build == parts[1] {
				target = l
				break
			}
		}
		h.mu.Unlock()
		if target != nil {
			target.http(w, r, Request{Kind: "asset", Method: "GET", Path: "/assets/" + parts[2]})
			return
		}
	}
	if len(parts) < 2 || parts[0] != "links" {
		http.NotFound(w, r)
		return
	}
	h.mu.Lock()
	l := h.links[parts[1]]
	if l == nil || l.source.LoginID != u.LoginID || l.client != nil {
		h.mu.Unlock()
		Reply(w, 404, Failure("LINK_GONE"))
		return
	}
	if len(parts) == 3 && parts[2] == "api/v1/ws" && r.Method == "GET" && l.state == "ready" {
		h.mu.Unlock()
		l.ws(w, r, u)
		return
	}
	if l.view != r.Header.Get("X-Curio-View") || r.Header.Get("X-Session-Id") != u.LoginID {
		h.mu.Unlock()
		Reply(w, 403, Failure("ACCESS_REVOKED"))
		return
	}
	if len(parts) == 2 {
		switch r.Method {
		case "DELETE":
			l.close("closed")
			h.mu.Unlock()
			Reply(w, 204, nil)
		case "GET":
			m := l.info()
			h.mu.Unlock()
			Reply(w, 200, m)
		default:
			h.mu.Unlock()
			http.NotFound(w, r)
		}
		return
	}
	if parts[2] == "actions" && r.Method == "POST" {
		raw, err := io.ReadAll(io.LimitReader(r.Body, 1024))
		if err != nil || S(Parse(raw), "action") != "reconnect" {
			h.mu.Unlock()
			Reply(w, 422, Failure("INVALID_REQUEST"))
			return
		}
		m := l.info()
		h.mu.Unlock()
		Reply(w, 202, m)
		return
	}
	if l.state != "ready" {
		h.mu.Unlock()
		Reply(w, 503, Failure("HOST_UNAVAILABLE"))
		return
	}
	h.mu.Unlock()
	q := Request{Kind: "http", Method: r.Method, Path: "/" + parts[2], Headers: map[string]string{}}
	var keys []string
	switch parts[2] {
	case "workspace":
		if r.Method != "GET" {
			http.NotFound(w, r)
			return
		}
		Reply(w, 200, l.workspace)
		return
	case "bundle":
		if l.renderer != "host" || r.Method != "GET" {
			http.NotFound(w, r)
			return
		}
		q.Kind = "asset"
	case "host", "host/actions":
		if parts[2] == "host" && r.Method != "PATCH" || parts[2] == "host/actions" && r.Method != "POST" {
			http.NotFound(w, r)
			return
		}
		q.Kind = "management"
		keys = []string{"content-type", "if-match", "idempotency-key", "content-length"}
	default:
		o := l.projection.Match(q.Method, q.Path)
		if o == nil {
			Reply(w, 404, Failure("NOT_FOUND"))
			return
		}
		if r.Header.Get("X-Library-Id") != S(l.workspace, "library_id") {
			Reply(w, 409, Failure("LIBRARY_CHANGED"))
			return
		}
		keys = o.Request
	}
	for _, key := range keys {
		values := r.Header.Values(key)
		if len(values) > 1 {
			Reply(w, 422, Failure("INVALID_REQUEST"))
			return
		}
		if len(values) > 0 {
			q.Headers[key] = values[0]
		}
	}
	if r.ContentLength > 0 {
		q.Headers["content-length"] = strconv.FormatInt(r.ContentLength, 10)
	}
	for k, v := range r.URL.Query() {
		for _, x := range v {
			q.Query = append(q.Query, []string{k, x})
		}
	}
	if q.Kind == "http" {
		if _, e := l.projection.Check(q); e != nil {
			Reply(w, 422, Failure("INVALID_REQUEST"))
			return
		}
	}
	l.http(w, r, q)
}
func (l *route) http(w http.ResponseWriter, r *http.Request, q Request) {
	s, e := l.mux.Start(r.Context(), q)
	if e != nil {
		Reply(w, 503, Failure("BUSY"))
		return
	}
	defer s.End()
	finished := false
	defer func() {
		if !finished {
			_ = s.Send(Reset, 0, JSON(M{"code": "cancelled"}))
		}
	}()
	if s.Upload(r.Body) != nil {
		Reply(w, 503, Failure("HOST_UNAVAILABLE"))
		return
	}
	status, headers, e := s.Response()
	if e != nil {
		Reply(w, 503, Failure("HOST_UNAVAILABLE"))
		return
	}
	allowed := []string{"content-type", "content-length", "content-encoding", "content-disposition", "vary", "etag", "retry-after"}
	if q.Kind == "http" {
		allowed = l.projection.Match(q.Method, q.Path).Response
	}
	for k, v := range headers {
		if slices.Contains(allowed, k) {
			w.Header().Set(k, v)
		}
	}
	if q.Kind == "asset" && status == 200 && q.Path != "/bundle" {
		w.Header().Set("Cache-Control", "public,max-age=31536000,immutable")
	} else {
		w.Header().Set("Cache-Control", "no-store")
	}
	w.WriteHeader(status)
	for {
		f, e := s.Receive()
		if e != nil {
			panic(http.ErrAbortHandler)
		}
		if f.Type == Fin {
			finished = true
			_ = s.Consume(f)
			return
		}
		if f.Type != Data {
			panic(http.ErrAbortHandler)
		}
		if _, e = w.Write(f.Body); e != nil {
			return
		}
		if s.Consume(f) != nil {
			return
		}
	}
}
func (l *route) ws(w http.ResponseWriter, r *http.Request, u site.Session) {
	c, e := websocket.Accept(w, r, nil)
	if e != nil {
		return
	}
	defer c.CloseNow()
	c.SetReadLimit(1 << 20)
	ctx, cancel := context.WithCancel(l.ctx)
	defer cancel()
	auth, stop := context.WithTimeout(ctx, 5*time.Second)
	var hello M
	e = wsjson.Read(auth, c, &hello)
	stop()
	lib := S(l.workspace, "library_id")
	if e != nil || S(hello, "type") != "auth" || S(hello, "view_id") != l.view || S(hello, "session_id") != u.LoginID || S(hello, "csrf_token") != u.CSRF || S(hello, "library_id") != lib {
		_ = c.Close(4403, "")
		return
	}
	s, e := l.mux.Start(ctx, Request{Kind: "ws", Method: "WS", Path: "/api/v1/ws", Headers: map[string]string{"x-library-id": lib}})
	if e != nil {
		return
	}
	defer s.End()
	if status, _, e := s.Response(); e != nil || status != 101 {
		_ = c.Close(4403, "")
		return
	}
	go Alive(ctx, c)
	go func() {
		defer cancel()
		defer func() { _ = s.Send(Fin, 0, JSON(M{"code": 1000})) }()
		for {
			t, b, e := c.Read(ctx)
			if e != nil || t != websocket.MessageText {
				return
			}
			for len(b) > Chunk {
				if s.Send(Data, 0, b[:Chunk]) != nil {
					return
				}
				b = b[Chunk:]
			}
			if s.Send(Data, 1, b) != nil {
				return
			}
		}
	}()
	var buf bytes.Buffer
	for {
		f, e := s.Receive()
		if e != nil {
			return
		}
		if f.Type == Fin {
			_ = c.Close(websocket.StatusCode(N(Parse(f.Body), "code")), "")
			return
		}
		if f.Type != Data || buf.Len()+len(f.Body) > 8<<20 {
			return
		}
		buf.Write(f.Body)
		if f.Flags == 1 {
			if Write(ctx, c, websocket.MessageText, buf.Bytes()) != nil {
				return
			}
			buf.Reset()
		}
		if s.Consume(f) != nil {
			return
		}
	}
}
