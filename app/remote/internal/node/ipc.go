// Package node is a child of the local Curio service. The only management
// endpoint is the inherited framed pipe. No secrets are read from arguments.
package node

import (
	"context"
	"crypto/rand"
	. "curio/remote/internal/wire"
	"encoding/base64"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"
)

type agent struct {
	ctx                  context.Context
	out                  io.Writer
	write, mu, persistMu sync.Mutex
	gen, identity        string
	waiting              sync.Map
	config               M
	current              *session
}

func Run(in io.Reader, out io.Writer) {
	ctx, stop := context.WithCancel(context.Background())
	defer stop()
	a := &agent{ctx: ctx, out: out}
	f, e := Read(in)
	if e != nil || f.Type != Control {
		return
	}
	msg := Parse(f.Body)
	d := Map(msg["data"])
	if S(msg, "type") != "ipc.hello" || !Compatible(Map(d["version"])) {
		return
	}
	a.gen = S(d, "agent_generation")
	a.identity = S(d, "identity_generation")
	a.respond(msg, 200, M{"instance_nonce": d["instance_nonce"], "agent_generation": a.gen, "version": Version()})
	for {
		f, e = Read(in)
		if e != nil {
			return
		}
		if f.Type != Control {
			a.mu.Lock()
			s := a.current
			a.mu.Unlock()
			if s != nil {
				s.fromHost(f)
			}
			continue
		}
		m := Parse(f.Body)
		d := Map(m["data"])
		if S(d, "agent_generation") != a.gen || S(d, "identity_generation") != a.identity {
			return
		}
		if reply := S(m, "reply_to"); reply != "" {
			if ch, ok := a.waiting.LoadAndDelete(reply); ok {
				ch.(chan M) <- d
			}
			continue
		}
		switch S(m, "type") {
		case "ipc.stop":
			a.respond(m, 204, nil)
			return
		case "ipc.configure":
			if S(d, "projection_id") != Local.ID || N(Map(d["version"]), "api_protocol_major") != Local.Major {
				a.respond(m, 426, Failure("PROJECTION_INCOMPATIBLE"))
				continue
			}
			a.apply(d)
			status := "enabled"
			if S(Map(d["account"]), "login_id") != "" {
				status = "online"
			}
			a.respond(m, 200, M{"revision": d["revision"], "status": status})
		case "ipc.request":
			go func() { status, body := a.request(d); a.respond(m, status, body) }()
		case "ipc.revoke":
			a.mu.Lock()
			s := a.current
			a.mu.Unlock()
			if s != nil {
				s.drop(S(d, "link_id"), true)
			}
			a.respond(m, 204, nil)
		default:
			a.respond(m, 422, Failure("INVALID_FRAME"))
		}
	}
}
func (a *agent) send(f Frame) error {
	if len(f.Body) > 65536 {
		return Invalid
	}
	a.write.Lock()
	defer a.write.Unlock()
	_, e := a.out.Write(f.Encode())
	return e
}
func (a *agent) control(m M) error {
	d := Map(m["data"])
	d["agent_generation"] = a.gen
	d["identity_generation"] = a.identity
	return a.send(Frame{Type: Control, Body: JSON(m)})
}
func (a *agent) respond(m M, status int, body any) {
	r := Event("ipc.response", M{"status": status, "body": body})
	r["reply_to"] = m["id"]
	if a.control(r) != nil {
		r["data"] = M{"status": 413, "body": Failure("FRAME_TOO_LARGE")}
		_ = a.control(r)
	}
}
func (a *agent) call(t string, d M) (M, error) {
	m := Event(t, d)
	ch := make(chan M, 1)
	a.waiting.Store(m["id"], ch)
	defer a.waiting.Delete(m["id"])
	if e := a.control(m); e != nil {
		return nil, e
	}
	select {
	case r := <-ch:
		if N(r, "status")/100 == 2 {
			return Map(r["body"]), nil
		}
		return nil, Invalid
	case <-time.After(10 * time.Second):
		return nil, Invalid
	case <-a.ctx.Done():
		return nil, io.EOF
	}
}
func (a *agent) apply(cfg M) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if old := a.current; old != nil && old.ctx.Err() == nil && cfg["enabled"] == true &&
		S(Map(old.cfg["account"]), "login_id") == S(Map(cfg["account"]), "login_id") && S(old.cfg, "origin") == S(cfg, "origin") {
		a.config = Copy(cfg)
		old.update(cfg)
		return
	}
	if a.current != nil {
		a.current.stop()
		a.current = nil
	}
	a.config = Copy(cfg)
	if cfg["enabled"] != true || S(Map(cfg["material"]), "token") == "" || S(Map(cfg["account"]), "login_id") == "" {
		return
	}
	s := start(a, cfg)
	a.current = s
}
func (a *agent) persist(kind string, changes, account M) error {
	a.persistMu.Lock()
	defer a.persistMu.Unlock()
	a.mu.Lock()
	cfg := Copy(a.config)
	a.mu.Unlock()
	r := M{"revision": cfg["revision"], "operation_id": ID(), "kind": kind, "changes": changes}
	if account != nil {
		r["account"] = account
	}
	res, e := a.call("ipc.persist", r)
	if e != nil {
		return e
	}
	material := Copy(Map(cfg["material"]))
	for k, v := range changes {
		if v == nil {
			delete(material, k)
		} else {
			material[k] = v
		}
	}
	if account != nil {
		cfg["account"] = account
	}
	switch kind {
	case "pending":
		cfg["pending"] = changes
		if len(changes) == 0 {
			delete(cfg, "pending")
		}
	case "revocations":
		cfg["revocations"] = changes
	case "login":
		delete(cfg, "pending")
		cfg["material"] = material
	default:
		cfg["material"] = material
	}
	cfg["revision"] = res["revision"]
	if kind == "login" {
		a.apply(cfg)
	} else {
		a.mu.Lock()
		if N(a.config, "revision") == N(r, "revision") {
			a.config = cfg
		}
		a.mu.Unlock()
	}
	return nil
}
func secret() string {
	b := make([]byte, 32)
	_, _ = rand.Read(b)
	return base64.RawURLEncoding.EncodeToString(b)
}
func (a *agent) request(d M) (int, any) {
	a.mu.Lock()
	cfg := Copy(a.config)
	s := a.current
	a.mu.Unlock()
	m, p, b := S(d, "method"), S(d, "path"), Map(d["body"])
	mat := Map(cfg["material"])
	if p == "/probe" {
		start := time.Now()
		status, meta := api(a.ctx, b, "GET", "/meta", nil, false)
		if status != 200 {
			return status, meta
		}
		return 200, M{"meta": meta, "rtt_ms": time.Since(start).Milliseconds(), "stun_status": "not_advertised"}
	}
	if cfg["enabled"] != true {
		return 403, Failure("ADMISSION_DENIED")
	}
	if m == "POST" && (p == "/login" || p == "/enroll") {
		data := Copy(b)
		if p == "/enroll" {
			pending := Map(cfg["pending"])
			if len(pending) == 0 {
				pending = Copy(b)
				pending["pass"] = secret()
				pending["recovery"] = secret()
				pending["enrollment_id"] = ID()
				if a.persist("pending", pending, nil) != nil {
					return 503, Failure("BUSY")
				}
			}
			status, res := api(a.ctx, cfg, "POST", "/accounts", pending, false)
			if status/100 != 2 {
				if status >= 400 && status < 500 && status != 429 {
					_ = a.persist("pending", M{}, nil)
				}
				return status, res
			}
			data = M{"kind": "pass", "credential": pending["pass"]}
			if v := S(pending, "site_token"); v != "" {
				data["site_token"] = v
			}
			mat = Copy(mat)
			mat["recovery"] = pending["recovery"]
		}
		data["client"] = "node"
		status, acct := api(a.ctx, cfg, "POST", "/sessions", data, false)
		if status/100 != 2 {
			return status, acct
		}
		if S(acct, "token") == "" || S(acct, "login_id") == "" {
			return 503, Failure("LOGIN_INVALID")
		}
		changes := M{"token": acct["token"], "pending": nil}
		delete(acct, "token")
		if key := S(data, "kind"); key == "pass" || key == "recovery" {
			changes[key] = data["credential"]
		}
		if p == "/enroll" {
			changes["recovery"] = mat["recovery"]
		}
		if Map(cfg["policy"])["lan"] == true {
			tmp := Copy(cfg)
			tmp["account"] = acct
			tmp["material"] = changes
			ctx, cancel := context.WithTimeout(a.ctx, 4*time.Second)
			temp := &session{ctx: ctx, cfg: tmp}
			material := temp.directMaterial()
			cancel()
			if temp.certificate(material) != nil {
				for k, v := range material {
					changes[k] = v
				}
			}
		}
		if a.persist("login", changes, acct) != nil {
			return 503, Failure("BUSY")
		}
		return 200, acct
	}
	if s == nil {
		return 401, Failure("LOGIN_INVALID")
	}
	switch {
	case p == "/session" && m == http.MethodDelete:
		s.stop()
		ctx, cancel := context.WithTimeout(a.ctx, 2*time.Second)
		defer cancel()
		_, _ = api(ctx, cfg, "DELETE", "/session", nil, true)
		return 204, nil
	case p == "/sessions" || strings.HasPrefix(p, "/sessions/"):
		return api(a.ctx, cfg, m, p, nil, true)
	case p == "/credentials/copy":
		kind := S(b, "kind")
		if kind == "browser_code" {
			status, res := api(a.ctx, cfg, "POST", "/browser-codes", M{}, true)
			if status != 201 {
				return status, res
			}
			return 200, M{"value": res["code"], "expires_at": res["expires_at"]}
		}
		if kind != "pass" && kind != "recovery" {
			return 422, Failure("INVALID_REQUEST")
		}
		v := S(mat, kind)
		if v == "" {
			v = secret()
			status, res := api(a.ctx, cfg, "POST", "/credentials", M{"kind": kind, "credential": v}, true)
			if status != 201 {
				return status, res
			}
			if a.persist("credential", M{kind: v}, nil) != nil {
				return 503, Failure("BUSY")
			}
		}
		return 200, M{"value": v}
	}
	return s.request(m, p, b, S(d, "view_id"))
}
