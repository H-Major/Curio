// Package node is a child of the local Curio service. The only management
// endpoint is the inherited framed pipe. No secrets are read from arguments.
package node

import (
	"context"
	"curio/remote/internal/direct"
	. "curio/remote/internal/wire"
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
	if S(msg, "type") != "ipc.hello" || !Installed(Map(d["version"])) {
		return
	}
	a.gen = S(d, "agent_generation")
	a.identity = S(d, "identity_generation")
	a.respond(msg, 200, M{"password_login": true, "instance_nonce": d["instance_nonce"], "agent_generation": a.gen, "version": Version()})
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
			if !Installed(Map(d["version"])) || S(d, "projection_id") != Local.ID || N(Map(d["version"]), "api_protocol_major") != Local.Major {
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
	if kind == "revocations" {
		cfg["revocations"] = changes
	} else {
		cfg["material"] = material
	}
	cfg["revision"] = res["revision"]
	if kind == "login" {
		cfg["allow_inbound"] = res["allow_inbound"] == true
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
func (a *agent) request(d M) (int, any) {
	a.mu.Lock()
	cfg := Copy(a.config)
	s := a.current
	a.mu.Unlock()
	m, p, b := S(d, "method"), S(d, "path"), Map(d["body"])
	if p == "/probe" {
		start := time.Now()
		status, meta := api(a.ctx, b, "GET", "/meta", nil, false)
		if status != 200 {
			return status, meta
		}
		return 200, M{"meta": meta, "rtt_ms": time.Since(start).Milliseconds(), "stun_status": direct.Probe(a.ctx, direct.Servers(meta["stun"]))}
	}
	// Explicit logout is also available to a disabled one-shot agent.
	if p == "/session" && m == http.MethodDelete && S(Map(cfg["material"]), "token") != "" {
		if s != nil {
			s.stop()
		}
		ctx, cancel := context.WithTimeout(a.ctx, 2*time.Second)
		defer cancel()
		return api(ctx, cfg, "DELETE", "/session", nil, true)
	}
	if cfg["enabled"] != true {
		return 403, Failure("ADMISSION_DENIED")
	}
	if m == "GET" && p == "/meta" {
		return api(a.ctx, cfg, "GET", "/meta", nil, false)
	}
	if m == "POST" && p == "/enroll" {
		return api(a.ctx, cfg, "POST", "/accounts", b, false)
	}
	if m == "POST" && p == "/login" {
		data := Copy(b)
		data["client"] = "node"
		status, acct := api(a.ctx, cfg, "POST", "/sessions", data, false)
		if status/100 != 2 {
			return status, acct
		}
		if S(acct, "username") == "" || S(acct, "token") == "" || S(acct, "login_id") == "" {
			return 503, Failure("LOGIN_INVALID")
		}
		changes := M{"token": acct["token"]}
		delete(acct, "token")
		if Map(cfg["policy"])["lan"] == true || Map(cfg["policy"])["p2p"] == true {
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
	if m == "POST" && p == "/browser-code" {
		if cfg["allow_inbound"] != true || Map(cfg["policy"])["relay"] != true ||
			S(b, "login_id") != S(Map(cfg["account"]), "login_id") || S(b, "origin") != S(cfg, "origin") {
			return 403, Failure("ADMISSION_DENIED")
		}
		status, res := api(s.ctx, cfg, "POST", "/browser-codes", M{"target_machine_id": cfg["machine_id"]}, true)
		if status != 201 {
			return status, res
		}
		return 200, M{"code": res["code"], "expires_at": res["expires_at"]}
	}
	if p == "/sessions" || strings.HasPrefix(p, "/sessions/") {
		return api(a.ctx, cfg, m, p, nil, true)
	}
	return s.request(m, p, b, S(d, "view_id"))
}
