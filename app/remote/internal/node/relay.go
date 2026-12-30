package node

import (
	"context"
	. "curio/remote/internal/wire"
	"curio/remote/protocol"
	"encoding/base64"
	"github.com/coder/websocket"
	"github.com/google/uuid"
	"time"
)

func (s *session) handle(t string, d M) {
	s.mu.Lock()
	defer s.mu.Unlock()
	id := S(d, "link_id")
	l := s.links[id]
	attempt := S(d, "attempt_id")
	if t == "offer" {
		if l != nil || uuid.Validate(id) != nil || s.profile["allow_inbound"] != true || Map(s.profile["policy"])["relay"] != true || S(d, "host_epoch") != S(s.profile, "host_epoch") || S(d, "target_machine_id") != S(s.profile, "machine_id") {
			return
		}
		l = s.newLink(id, attempt, "", S(s.profile, "machine_id"), S(d, "host_epoch"), true)
		l.peer = S(d, "login_id")
		l.expires = S(d, "peer_expires_at")
		reply := l.signal()
		reply["version"] = s.profile["version"]
		reply["modes"] = []string{"relay"}
		reply["projection_id"] = Local.ID
		if build := S(s.profile, "build_id"); build != "" {
			reply["build_id"] = build
			reply["mount"] = 1
		}
		go s.signal("accept", reply)
		return
	}
	if l == nil || l.attempt != attempt && t != "peer.renewed" {
		return
	}
	switch t {
	case "peer.renewed":
		if l.incoming && S(d, "login_id") == l.peer {
			d["grant_id"] = l.grant
			d["peer_login_id"] = l.peer
			go s.a.call("ipc.renew", d)
		}
	case "projection.get":
		go func() {
			for b, part := protocol.Projection, 0; len(b) > 0; part++ {
				k := min(len(b), 40960)
				msg := l.signal()
				msg["part"] = part
				msg["last"] = k == len(b)
				msg["projection_id"] = Local.ID
				msg["bytes"] = base64.RawURLEncoding.EncodeToString(b[:k])
				if s.signal("projection.part", msg) != nil {
					return
				}
				b = b[k:]
			}
		}()
	case "close":
		switch S(d, "reason") {
		case "disconnected", "reservation_expired", "unavailable", "data_closed", "shutdown":
			l.offline()
		default:
			l.remove(false)
		}
	case "accept":
		l.peer = S(d, "login_id")
		l.expires = S(d, "peer_expires_at")
	case "waiting":
		l.state = "waiting"
		l.position = N(d, "position")
		l.serial++
		if !l.incoming {
			s.emit(l.view, "link.changed", l.info())
		}
	case "relay.ready":
		l.mux = nil
		l.admitted = false
		l.serial++
		l.state = "connecting"
		l.position = 0
		go l.relay(S(d, "ticket"), l.serial)
	case "admit":
		l.admitted = true
		l.openWhenReady()
	}
}

// A new data connection and the control-plane reservation may race.
func (l *link) openWhenReady() {
	if l.admitted && !l.incoming && l.mux != nil && l.state == "connecting" {
		l.state = "opening"
		go l.open(l.mux)
	}
}
func (l *link) register() error {
	s := l.s
	s.mu.Lock()
	if l.ctx.Err() != nil || s.revoked[l.peer] != nil || l.peer == "" {
		s.mu.Unlock()
		return Invalid
	}
	d := l.signal()
	d["direction"] = "outbound"
	d["view_id"] = l.view
	if l.incoming {
		d["direction"] = "inbound"
		delete(d, "view_id")
	}
	d["mode"] = l.mode
	d["projection_id"] = Local.ID
	d["peer_login_id"] = l.peer
	d["peer_expires_at"] = l.expires
	d["machine_id"] = l.machine
	s.mu.Unlock()
	grant, e := s.a.call("ipc.register", d)
	if e != nil {
		return e
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if l.ctx.Err() != nil {
		go s.a.call("ipc.revoke", l.signal())
		return Invalid
	}
	l.grant = S(grant, "grant_id")
	return nil
}
func (l *link) open(mux *Mux) {
	info, e := mux.Workspace()
	s := l.s
	s.mu.Lock()
	defer s.mu.Unlock()
	if l.ctx.Err() != nil || l.mux != mux {
		return
	}
	if e != nil {
		l.remove(true)
		return
	}
	l.workspace = info
	l.state = "ready"
	s.emit(l.view, "link.changed", l.info())
}
func (l *link) attach(ctx context.Context, send Sender) *Mux {
	s := l.s
	s.mu.Lock()
	defer s.mu.Unlock()
	l.send = send
	if !l.incoming {
		l.mux = NewMux(ctx, l.id, send)
	}
	go func() {
		for {
			select {
			case <-ctx.Done():
				return
			case f := <-l.outbound:
				if send(f) != nil {
					return
				}
			}
		}
	}()
	return l.mux
}
func (l *link) deliver(mux *Mux, f Frame) error {
	if f.Link.String() != l.id || f.Epoch != 1 || l.ctx.Err() != nil {
		return Invalid
	}
	if f.Type == Control {
		e := Parse(f.Body)
		t := S(e, "type")
		if l.mode != "relay" || t != "flow.wait" && t != "flow.resume" {
			return Invalid
		}
		d := Map(e["data"])
		if d == nil {
			return Invalid
		}
		d["link_id"] = l.id
		d["path_epoch"] = 1
		return l.s.a.control(Event(t, d))
	}
	if !l.incoming && f.Stream == 1 {
		return mux.Dispatch(f)
	}
	return l.s.a.send(f)
}
func (l *link) relay(ticket string, serial int) {
	s := l.s
	defer func() {
		// A deliberate close of the standby channel can precede the waiting signal.
		select {
		case <-l.ctx.Done():
			return
		case <-time.After(400 * time.Millisecond):
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		if l.serial == serial {
			l.offline()
		}
	}()
	if l.register() != nil {
		return
	}
	ctx, cancel := context.WithCancel(l.ctx)
	defer cancel()
	c, e := dial(ctx, s.cfg, "data", ticket)
	if e != nil {
		return
	}
	defer c.CloseNow()
	go Alive(ctx, c)
	mux := l.attach(ctx, func(f Frame) error { return Write(ctx, c, websocket.MessageBinary, f.Encode()) })
	if !l.incoming {
		s.mu.Lock()
		l.openWhenReady()
		s.mu.Unlock()
		_ = s.signal("activate", l.signal())
	}
	for {
		t, b, e := c.Read(ctx)
		if e != nil || t != websocket.MessageBinary {
			return
		}
		f, e := Decode(b)
		if e != nil || l.deliver(mux, f) != nil {
			return
		}
	}
}
