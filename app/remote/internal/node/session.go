package node

import (
	"context"
	. "curio/remote/internal/wire"
	"github.com/coder/websocket"
	"github.com/coder/websocket/wsjson"
	"github.com/google/uuid"
	"strings"
	"sync"
	"time"
)

type session struct {
	a            *agent
	ctx          context.Context
	cancel       context.CancelFunc
	cfg, profile M
	lanChange    chan struct{}
	mu           sync.Mutex
	control      *websocket.Conn
	welcomed     bool
	machines     map[string]M
	links        map[string]*link
	views        map[string]int
	revoked      map[string]M
	lan          *localNetwork
}
type link struct {
	s                                                                    *session
	ctx                                                                  context.Context
	cancel                                                               context.CancelFunc
	id, attempt, view, machine, epoch, peer, expires, grant, state, mode string
	incoming                                                             bool
	position, serial                                                     int
	workspace                                                            M
	send                                                                 Sender
	outbound                                                             chan Frame
	mux                                                                  *Mux
	admitted                                                             bool
}

func start(a *agent, cfg M) *session {
	ctx, cancel := context.WithCancel(a.ctx)
	s := &session{a: a, ctx: ctx, cancel: cancel, cfg: Copy(cfg), profile: Copy(cfg), lanChange: make(chan struct{}, 1), machines: map[string]M{}, links: map[string]*link{}, views: map[string]int{}, revoked: map[string]M{}}
	if items, ok := Map(cfg["revocations"])["items"].([]any); ok {
		for _, v := range items {
			s.revoked[S(Map(v), "login_id")] = Map(v)
		}
	}
	go s.run()
	go s.startLAN()
	return s
}
func (s *session) stop() { s.cancel() }
func (s *session) host() M {
	m := M{}
	for _, k := range []string{"machine_id", "name", "platform", "host_epoch", "version", "policy"} {
		m[k] = s.profile[k]
	}
	return m
}
func (s *session) run() {
	defer func() {
		s.mu.Lock()
		defer s.mu.Unlock()
		for _, l := range s.links {
			l.remove(false)
		}
	}()
	for delay := time.Second; s.ctx.Err() == nil; delay = min(30*time.Second, delay*2) {
		code, res := api(s.ctx, s.cfg, "GET", "/session", nil, true)
		if code == 401 || code == 403 || code == 200 && (S(res, "site_id") != S(Map(s.cfg["account"]), "site_id") || S(res, "login_id") != S(Map(s.cfg["account"]), "login_id")) {
			_ = s.a.persist("logout", M{}, nil)
			s.cancel()
			return
		}
		if code == 200 {
			if expiry, e := time.Parse(time.RFC3339, S(res, "expires_at")); e == nil && time.Until(expiry) < 30*24*time.Hour {
				if status, acct := api(s.ctx, s.cfg, "POST", "/session/renew", M{}, true); status == 200 {
					_ = s.a.persist("renew", M{}, acct)
				}
			}
			if c, e := dial(s.ctx, s.cfg, "control", ""); e == nil {
				s.readControl(c)
				delay = time.Second
			}
		}
		select {
		case <-s.ctx.Done():
			return
		case <-time.After(delay):
		}
	}
}

// Keep long-running desktops current without resetting their active routes.
func (s *session) maintain(ctx context.Context) {
	tick := time.NewTicker(6 * time.Hour)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
			status, acct := api(ctx, s.cfg, "POST", "/session/renew", M{}, true)
			if ctx.Err() != nil {
				return
			}
			if status == 401 || status == 403 {
				_ = s.a.persist("logout", M{}, nil)
				s.cancel()
				return
			}
			if status != 200 {
				continue
			}
			s.a.mu.Lock()
			expiry := S(Map(s.a.config["account"]), "expires_at")
			s.a.mu.Unlock()
			if S(acct, "expires_at") != expiry {
				_ = s.a.persist("renew", M{}, acct)
			}
		}
	}
}
func (s *session) readControl(c *websocket.Conn) {
	ctx, cancel := context.WithCancel(s.ctx)
	defer cancel()
	defer c.CloseNow()
	s.mu.Lock()
	s.control = c
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		defer s.mu.Unlock()
		s.control = nil
		s.welcomed = false
		s.machines = map[string]M{}
		for _, l := range s.links {
			if l.mode == "relay" {
				l.offline()
			}
		}
	}()
	s.mu.Lock()
	hello := M{"release_hints": true, "version": s.cfg["version"], "machine_id": s.cfg["machine_id"], "allow_inbound": s.profile["allow_inbound"], "host": s.host()}
	s.mu.Unlock()
	if s.signal("hello", hello) != nil {
		return
	}
	go Alive(ctx, c)
	go s.maintain(ctx)
	var items []M
	for {
		var event M
		if wsjson.Read(ctx, c, &event) != nil {
			return
		}
		d := Map(event["data"])
		switch S(event, "type") {
		case "release.available":
			// Deliver once per installation even when there are no open views.
			if version := S(d, "version"); version != "" && len(version) <= 64 {
				_ = s.a.control(Event("ipc.event", M{"event": M{"type": "release.available", "data": M{"version": version}}}))
			}
		case "welcome":
			s.mu.Lock()
			s.welcomed = true
			s.broadcast("usage.changed", Map(d["usage"]))
			s.mu.Unlock()
		case "revocations.snapshot", "revocations.changed":
			if entries, ok := d["items"].([]any); ok {
				for _, e := range entries {
					items = append(items, Map(e))
				}
			}
			if d["last"] == true {
				s.mu.Lock()
				changed := false
				for _, r := range items {
					id := S(r, "login_id")
					if s.revoked[id] == nil {
						s.revoked[id] = r
						changed = true
					}
				}
				for _, l := range s.links {
					if s.revoked[l.peer] != nil {
						l.remove(true)
					}
				}
				all := []M{}
				for _, r := range s.revoked {
					all = append(all, r)
				}
				s.mu.Unlock()
				if changed {
					if s.a.persist("revocations", M{"revision": d["revision"], "items": all}, nil) != nil {
						s.cancel()
						return
					}
				}
				items = nil
			}
		case "snapshot":
			s.mu.Lock()
			if rows, ok := d["items"].([]any); ok {
				for _, v := range rows {
					m := Map(v)
					s.machines[S(m, "machine_id")] = m
					s.broadcast("machine.upsert", m)
				}
			}
			s.mu.Unlock()
		case "machine.upsert", "machine.remove", "usage.changed":
			s.mu.Lock()
			t := S(event, "type")
			if t == "machine.upsert" {
				d = Map(d["machine"])
				s.machines[S(d, "machine_id")] = d
			} else if t == "machine.remove" {
				delete(s.machines, S(d, "machine_id"))
			} else {
				d = Map(d["usage"])
			}
			s.broadcast(t, d)
			s.mu.Unlock()
		default:
			s.handle(S(event, "type"), d)
		}
	}
}
func (s *session) signal(t string, m M) error {
	s.mu.Lock()
	c := s.control
	s.mu.Unlock()
	if c == nil {
		return Invalid
	}
	return Write(s.ctx, c, websocket.MessageText, JSON(Event(t, m)))
}
func (s *session) emit(v, t string, m any) {
	if _, ok := s.views[v]; !ok {
		return
	}
	s.views[v]++
	_ = s.a.control(Event("ipc.event", M{"view_id": v, "event": M{"type": t, "revision": s.views[v], "data": m}}))
}
func (s *session) broadcast(t string, m M) {
	for v := range s.views {
		s.emit(v, t, m)
	}
}
func (l *link) info() M {
	d := M{"link_id": l.id, "machine_id": l.machine, "view_id": l.view, "host_epoch": l.epoch, "state": l.state, "probe_state": "idle", "path_epoch": 1, "mode": l.mode, "renderer": "client"}
	if l.state == "offline" && !l.s.welcomed {
		d["error"] = "SIGNAL_UNAVAILABLE"
	}
	if l.state == "opening" {
		d["state"] = "connecting"
	}
	if l.position > 0 {
		d["position"] = l.position
	}
	if m := l.s.machines[l.machine]; m != nil {
		d["peer_version"] = m["version"]
	}
	return d
}
func (l *link) signal() M {
	return M{"link_id": l.id, "host_epoch": l.epoch, "path_epoch": 1, "attempt_id": l.attempt}
}
func (l *link) offline() {
	l.state = "offline"
	l.remove(false)
}
func (l *link) remove(notify bool) {
	s := l.s
	if s.links[l.id] != l {
		return
	}
	delete(s.links, l.id)
	l.cancel()
	if !l.incoming {
		if l.state != "offline" {
			l.state = "closed"
		}
		s.emit(l.view, "link.changed", l.info())
	}
	d := l.signal()
	d["reason"] = "closed"
	if notify && l.mode == "relay" {
		go s.signal("release", Copy(d))
	}
	go s.a.call("ipc.revoke", d)
}
func (s *session) drop(id string, notify bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if l := s.links[id]; l != nil {
		l.remove(notify)
	}
}
func (s *session) newLink(id, attempt, view, target, epoch string, in bool) *link {
	ctx, cancel := context.WithCancel(s.ctx)
	l := &link{s: s, ctx: ctx, cancel: cancel, id: id, attempt: attempt, view: view, machine: target, epoch: epoch, incoming: in, state: "connecting", mode: "relay", outbound: make(chan Frame, 128)}
	s.links[id] = l
	return l
}
func (s *session) request(method, p string, b M, v string) (int, any) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if v == "" {
		v = S(b, "view_id")
	}
	machines := s.list()
	switch p {
	case "/events":
		if method == "DELETE" {
			delete(s.views, v)
			return 204, nil
		}
		s.views[v] = 1
		links := []M{}
		for _, l := range s.links {
			if l.view == v {
				links = append(links, l.info())
			}
		}
		return 200, M{"machines": machines, "links": links, "usage": Map(s.cfg["account"])["usage"]}
	case "/machines":
		return 200, M{"items": machines, "signal_ready": s.welcomed}
	case "/links":
		target := S(b, "machine_id")
		if uuid.Validate(v) != nil || uuid.Validate(target) != nil {
			return 422, Failure("INVALID_REQUEST")
		}
		for _, l := range s.links {
			if l.view == v && l.machine == target && l.state == "offline" {
				delete(s.links, l.id)
				l.cancel()
				continue
			}
			if l.view == v && l.machine == target {
				return 200, l.info()
			}
		}
		var host M
		for _, m := range machines {
			if S(m, "machine_id") == target {
				host = m
			}
		}
		l := s.newLink(ID(), ID(), v, target, S(host, "host_epoch"), false)
		if host == nil {
			l.state = "offline"
		} else if N(Map(host["version"]), "api_protocol_major") != Local.Major {
			l.state = "incompatible"
		} else {
			go l.connect(host)
		}
		return 202, l.info()
	}
	parts := strings.Split(strings.Trim(p, "/"), "/")
	if len(parts) >= 2 {
		l := s.links[parts[1]]
		if l != nil && ((parts[0] == "inbound" && l.incoming) || (parts[0] == "links" && !l.incoming && v == l.view)) {
			if len(parts) == 2 {
				if method == "DELETE" {
					l.remove(true)
					return 204, nil
				}
				return 200, l.info()
			}
			switch parts[2] {
			case "workspace":
				if l.state == "ready" {
					return 200, l.workspace
				}
				return 503, Failure("BUSY")
			case "actions":
				if l.state == "offline" {
					for _, m := range machines {
						if S(m, "machine_id") == l.machine {
							l.epoch = S(m, "host_epoch")
							l.state = "connecting"
							go l.connect(m)
						}
					}
				}
				return 202, l.info()
			case "browser":
				if l.state != "incompatible" {
					return 409, Failure("REVISION_CONFLICT")
				}
				s.mu.Unlock()
				status, res := api(s.ctx, s.cfg, "POST", "/browser-codes", M{"target_machine_id": l.machine}, true)
				s.mu.Lock()
				if status != 201 {
					return status, res
				}
				return 200, M{"url": S(s.cfg, "origin") + "/connect#handoff=" + S(res, "code"), "expires_at": res["expires_at"]}
			}
		}
	}
	return 404, Failure("LINK_GONE")
}
func (l *link) connect(host M) {
	s := l.s
	if l.tryLAN() {
		return
	}
	s.mu.Lock()
	allow := Map(s.profile["policy"])["relay"] == true
	s.mu.Unlock()
	if !allow || Map(host["policy"])["relay"] == false {
		s.mu.Lock()
		l.offline()
		s.mu.Unlock()
		return
	}
	d := l.signal()
	d["target_machine_id"] = l.machine
	d["version"] = s.cfg["version"]
	d["modes"] = []string{"relay"}
	if s.signal("prepare", d) != nil {
		s.mu.Lock()
		l.offline()
		s.mu.Unlock()
	}
}
func (s *session) fromHost(f Frame) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if l := s.links[f.Link.String()]; l != nil && f.Epoch == 1 {
		select {
		case l.outbound <- f:
		default:
			l.remove(true)
		}
	}
}

func (s *session) update(cfg M) {
	s.mu.Lock()
	defer s.mu.Unlock()
	prev := s.profile
	s.profile = Copy(cfg)
	for _, l := range s.links {
		if l.incoming && l.epoch != S(cfg, "host_epoch") || Map(cfg["policy"])[l.mode] != true {
			l.remove(true)
		}
	}
	if cfg["allow_inbound"] == true {
		go s.signal("publish", M{"host": s.host()})
	} else if prev["allow_inbound"] == true {
		go s.signal("withdraw", M{"host_epoch": prev["host_epoch"]})
	}
	if prev["allow_inbound"] == cfg["allow_inbound"] && Map(prev["policy"])["lan"] == Map(cfg["policy"])["lan"] {
		return
	}
	select {
	case s.lanChange <- struct{}{}:
	default:
	}
}
