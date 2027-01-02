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

func (s *session) inboundLink(d M, mode string) *link {
	id, peer, machine := S(d, "link_id"), S(d, "login_id"), S(d, "machine_id")
	if uuid.Validate(id) != nil || uuid.Validate(S(d, "attempt_id")) != nil || uuid.Validate(peer) != nil || s.revoked[peer] != nil || s.profile["allow_inbound"] != true || Map(s.profile["policy"])[mode] != true || S(d, "host_epoch") != S(s.profile, "host_epoch") || S(d, "target_machine_id") != S(s.profile, "machine_id") {
		return nil
	}
	if l := s.links[id]; l != nil {
		if !l.incoming || l.epoch != S(d, "host_epoch") || l.peer != peer || l.peerMachine != machine || mode == "relay" && l.relay != nil || mode != "relay" && l.direct != nil {
			return nil
		}
		return l
	}
	l := s.newLink(id, "", S(s.profile, "machine_id"), S(d, "host_epoch"), true)
	l.peer, l.peerMachine = peer, machine
	return l
}

func (s *session) handle(t string, d M) {
	s.mu.Lock()
	defer s.mu.Unlock()
	id, attempt := S(d, "link_id"), S(d, "attempt_id")
	l := s.links[id]
	switch t {
	case "switch.status":
		if l != nil && s.synced {
			l.status(d)
		}
		return
	case "p2p.offer", "p2p.accept", "candidate", "p2p.close":
		s.iceSignal(t, d, l)
		return
	case "offer":
		l = s.inboundLink(d, "relay")
		if l == nil {
			return
		}
		p := l.candidate("relay", attempt)
		p.peer, p.machine, p.expires = l.peer, l.peerMachine, S(d, "peer_expires_at")
		p.resume = d["resumable"] == true
		if p.resume && (!Installed(Map(d["version"])) || uuid.Validate(p.machine) != nil) {
			p.stop(true)
			return
		}
		if N(d, "path_epoch") != int(p.epoch) || p.epoch > 1 && (!l.registered || !l.resumable || !p.resume) {
			p.stop(true)
			return
		}
		reply := p.signal()
		reply["version"] = s.profile["version"]
		reply["modes"] = []string{"relay"}
		reply["projection_id"] = Local.ID
		if build := S(s.profile, "build_id"); build != "" {
			reply["build_id"] = build
			reply["mount"] = 1
		}
		go p.coordinate("accept", reply)
		return
	}
	if l == nil {
		return
	}
	if t == "released" && S(d, "host_epoch") == l.epoch && (l.releaseAttempt == attempt || l.current != nil && l.current.attempt == attempt || l.relay != nil && l.relay.attempt == attempt) {
		l.releaseAttempt = attempt
		l.released = "confirmed"
		l.notify()
		return
	}
	if t == "peer.renewed" {
		if l.incoming && l.mode == "relay" && S(d, "login_id") == l.peer && l.registered {
			d["grant_id"] = l.grant
			d["peer_login_id"] = l.peer
			go s.a.call("ipc.renew", d)
		}
		return
	}
	p := l.relay
	if p == nil || p.attempt != attempt {
		p = l.current
	}
	if p == nil || p.mode != "relay" || p.attempt != attempt || t != "close" && (S(d, "host_epoch") != l.epoch || N(d, "path_epoch") != int(p.epoch)) {
		return
	}
	switch t {
	case "projection.get":
		msg := p.signal()
		go func() {
			for b, part := protocol.Projection, 0; len(b) > 0; part++ {
				k := min(len(b), 40960)
				msg["part"] = part
				msg["last"] = k == len(b)
				msg["projection_id"] = Local.ID
				msg["bytes"] = base64.RawURLEncoding.EncodeToString(b[:k])
				if p.coordinate("projection.part", msg) != nil {
					return
				}
				b = b[k:]
			}
		}()
	case "close":
		if p.resume && l.releaseAttempt != p.attempt {
			l.released = "pending"
			l.releaseAttempt = p.attempt
		}
		switch S(d, "reason") {
		case "revoked", "host_changed", "view_closed", "link_closed":
			l.remove(false)
		default:
			p.stop(false)
		}
	case "accept":
		if l.incoming || p.peer != "" {
			return
		}
		p.peer, p.machine, p.expires = S(d, "login_id"), l.machine, S(d, "peer_expires_at")
		p.resume = d["resumable"] == true && S(d, "projection_id") == Local.ID && Installed(Map(d["version"]))
		if !p.valid() || !p.resume {
			p.stop(true)
		}
	case "waiting":
		if l.relay != p {
			return
		}
		p.serial++
		p.send = nil
		p.admitted = false
		l.position = N(d, "position")
		if !l.registered {
			l.state = "waiting"
		}
		l.notify()
	case "relay.ready":
		if l.relay != p || !p.valid() {
			return
		}
		p.serial++
		p.reservation = S(d, "reservation_id")
		l.position = 0
		if !l.registered {
			l.state = "connecting"
		}
		go p.dialRelay(S(d, "ticket"), p.serial)
	case "admit":
		if l.relay != p || !p.valid() || !p.activated || l.incoming {
			return
		}
		p.reservation = S(d, "reservation_id")
		p.admitted = true
		p.selectReady()
	}
}

func (p *path) activate() {
	l := p.l
	if l.incoming || l.relay != p || p.send == nil || p.activated || !p.valid() {
		return
	}
	if wait := time.Until(l.raceUntil); l.direct != nil && wait > 0 {
		time.AfterFunc(wait, func() { l.s.mu.Lock(); defer l.s.mu.Unlock(); p.activate() })
		return
	}
	p.activated = true
	go p.coordinate("activate", p.signal())
}

func (p *path) dialRelay(ticket string, serial int) {
	l, s := p.l, p.l.s
	defer func() {
		// The station closes standby sockets when it queues a reservation.
		select {
		case <-p.ctx.Done():
			return
		case <-time.After(400 * time.Millisecond):
		}
		s.mu.Lock()
		defer s.mu.Unlock()
		if p.serial == serial {
			p.stop(true)
		}
	}()
	ctx, cancel := context.WithCancel(p.ctx)
	defer cancel()
	c, e := dial(ctx, s.cfg, "data", ticket)
	if e != nil {
		return
	}
	defer c.CloseNow()
	go Alive(ctx, c, func(elapsed time.Duration) {
		s.mu.Lock()
		defer s.mu.Unlock()
		if p.serial == serial && l.current == p {
			p.rtt = elapsed.Milliseconds()
			l.notify()
		}
	})
	s.mu.Lock()
	if !p.valid() || p.serial != serial || l.relay != p {
		s.mu.Unlock()
		return
	}
	p.attach(func(f Frame) error { return Write(ctx, c, websocket.MessageBinary, f.Encode()) })
	p.activate()
	p.selectReady()
	s.mu.Unlock()
	for {
		t, b, e := c.Read(ctx)
		if e != nil || t != websocket.MessageBinary {
			return
		}
		f, e := Decode(b)
		if e != nil {
			return
		}
		s.mu.Lock()
		if p.serial != serial {
			s.mu.Unlock()
			return
		}
		e = p.receive(f)
		s.mu.Unlock()
		if e != nil {
			return
		}
	}
}
