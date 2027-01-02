package node

import (
	"context"
	"curio/remote/internal/direct"
	. "curio/remote/internal/wire"
	"github.com/google/uuid"
	"github.com/quic-go/quic-go"
	"net"
	"time"
)

func (l *link) startICE() bool {
	s := l.s
	host := s.machines[l.machine]
	if !l.allowed("p2p") || !s.synced || s.lan == nil || host == nil || !Installed(Map(host["version"])) || l.direct != nil || l.pending != nil {
		return false
	}
	p := l.candidate("p2p", ID())
	p.local = l.allowed("lan")
	p.machine = l.machine
	l.tried = true
	d := p.binding()
	d["target_machine_id"] = l.machine
	d["version"] = s.cfg["version"]
	d["lan"] = p.local
	go func() {
		if p.coordinate("p2p.prepare", d) != nil {
			p.failed()
		}
	}()
	return true
}

func (s *session) iceSignal(t string, d M, l *link) {
	attempt := S(d, "attempt_id")
	if t == "p2p.offer" {
		if s.lan != nil && s.synced && uuid.Validate(S(d, "machine_id")) == nil && Installed(Map(d["version"])) {
			if l = s.inboundLink(d, "p2p"); l != nil {
				p := l.candidate("p2p", attempt)
				p.peer, p.machine, p.expires = l.peer, l.peerMachine, S(d, "peer_expires_at")
				p.local = d["lan"] == true && l.allowed("lan")
				go p.punch(s.lan, s.stun)
				return
			}
		}
		go s.signal("p2p.close", M{"link_id": d["link_id"], "host_epoch": d["host_epoch"], "attempt_id": attempt, "reason": "rejected"})
		return
	}
	if l == nil || l.direct == nil || !l.direct.ice || attempt != l.direct.attempt || S(d, "host_epoch") != l.epoch {
		return
	}
	p := l.direct
	switch t {
	case "p2p.accept":
		if l.incoming || p.peer != "" || s.lan == nil || S(d, "machine_id") != l.machine || !Installed(Map(d["version"])) || uuid.Validate(S(d, "login_id")) != nil {
			p.stop(true)
			return
		}
		p.peer, p.expires = S(d, "login_id"), S(d, "peer_expires_at")
		p.local = p.local && d["lan"] == true && l.allowed("lan")
		if !p.valid() {
			p.stop(true)
			return
		}
		go p.punch(s.lan, s.stun)
	case "candidate":
		select {
		case p.candidates <- d:
		default:
			p.stop(true)
		}
	case "p2p.close":
		if S(d, "reason") != "selected" && p.send == nil {
			p.stop(false)
		}
	}
}

func (p *path) punch(n *localNetwork, servers any) {
	defer p.failed()
	s := n.s
	ctx, cancel := context.WithTimeout(p.ctx, 14*time.Second)
	defer cancel()
	if p.l.incoming {
		d := p.binding()
		d["version"] = s.cfg["version"]
		d["lan"] = p.local
		if p.coordinate("p2p.accept", d) != nil {
			return
		}
	}
	cfg := direct.Config{Client: !p.l.incoming, LAN: p.local, OnLAN: onLAN, Servers: direct.Servers(servers), Receive: p.candidates, Send: func(b Batch) error {
		d := Parse(JSON(b))
		for k, v := range p.binding() {
			d[k] = v
		}
		return p.coordinate("candidate", d)
	}}
	packet, e := cfg.Connect(ctx)
	if e != nil {
		return
	}
	defer packet.Close()
	ip := packet.RemoteAddr().(*net.UDPAddr).IP
	s.mu.Lock()
	if ip.IsPrivate() {
		if !p.local || !onLAN(ip) {
			s.mu.Unlock()
			return
		}
		p.mode = "lan"
	}
	ok := p.valid()
	s.mu.Unlock()
	if !ok {
		return
	}
	tr := quic.Transport{Conn: packet}
	defer tr.Close()
	qc := quicConfig.Clone()
	qc.InitialPacketSize = 1200
	qc.DisablePathMTUDiscovery = true
	if !p.l.incoming {
		c, e := tr.Dial(ctx, packet.RemoteAddr(), n.tls(false), qc)
		if e != nil {
			return
		}
		defer c.CloseWithError(0, "")
		p.outgoing(ctx, n, c)
		return
	}
	ln, e := tr.Listen(n.tls(true), qc)
	if e != nil {
		return
	}
	defer ln.Close()
	c, e := ln.Accept(ctx)
	if e != nil {
		return
	}
	defer c.CloseWithError(0, "")
	st, e := c.AcceptStream(ctx)
	if e != nil {
		return
	}
	_ = st.SetDeadline(time.Now().Add(4 * time.Second))
	f, e := Read(st)
	if e != nil || f.Type != Control {
		return
	}
	n.inbound(ctx, c, st, Parse(f.Body), p)
}

func (p *path) dialLAN(n *localNetwork, addr string) {
	defer p.failed()
	ctx, cancel := context.WithTimeout(p.ctx, 400*time.Millisecond)
	defer cancel()
	c, e := quic.DialAddr(ctx, addr, n.tls(false), quicConfig)
	if e != nil {
		return
	}
	defer c.CloseWithError(0, "")
	p.outgoing(ctx, n, c)
}

func (p *path) verify(n *localNetwork, c *quic.Conn, v M) bool {
	s := n.s
	cert := c.ConnectionState().TLS.PeerCertificates[0]
	peer, machine, e := s.identity(cert)
	if !p.valid() || e != nil || peer != p.peer || machine != p.machine || n != s.lan || !Installed(v) || N(v, "api_protocol_major") != Local.Major {
		return false
	}
	until := cert.NotAfter
	if n.cert.Leaf.NotAfter.Before(until) {
		until = n.cert.Leaf.NotAfter
	}
	if p.ice {
		expires, err := time.Parse(time.RFC3339, p.expires)
		if err != nil {
			return false
		}
		if expires.Before(until) {
			until = expires
		}
	}
	if time.Until(until) <= 0 {
		return false
	}
	p.expires = until.UTC().Format(time.RFC3339)
	p.resume = true
	return true
}
func directControl(st *quic.Stream, t string, d M) error {
	_, err := st.Write((Frame{Type: Control, Body: JSON(Event(t, d))}).Encode())
	return err
}
func (p *path) readControl(st *quic.Stream, t string) M {
	f, e := Read(st)
	if e != nil || f.Type != Control {
		return nil
	}
	event := Parse(f.Body)
	d := Map(event["data"])
	if S(event, "type") != t || S(d, "link_id") != p.l.id || S(d, "attempt_id") != p.attempt || S(d, "host_epoch") != p.l.epoch {
		return nil
	}
	return d
}
func (p *path) outgoing(ctx context.Context, n *localNetwork, c *quic.Conn) {
	s := n.s
	st, err := c.OpenStreamSync(ctx)
	if err != nil {
		return
	}
	until, _ := ctx.Deadline()
	_ = st.SetDeadline(until)
	d := p.binding()
	d["machine_id"] = s.cfg["machine_id"]
	d["target_machine_id"] = p.l.machine
	d["version"] = s.cfg["version"]
	d["projection_id"] = Local.ID
	d["mode"] = p.mode
	if directControl(st, "hello", d) != nil {
		return
	}
	reply := p.readControl(st, "accept")
	s.mu.Lock()
	ok := reply != nil && S(reply, "projection_id") == Local.ID && p.verify(n, c, Map(reply["version"]))
	s.mu.Unlock()
	if !ok {
		return
	}
	if p.ice && (S(reply, "mode") != p.mode || directControl(st, "ping", p.binding()) != nil || p.readControl(st, "pong") == nil) {
		return
	}
	p.transfer(c, st)
}
func (n *localNetwork) inbound(ctx context.Context, c *quic.Conn, st *quic.Stream, event M, p *path) {
	s := n.s
	d := Map(event["data"])
	peer, machine, e := s.identity(c.ConnectionState().TLS.PeerCertificates[0])
	if e != nil || ctx.Err() != nil || S(event, "type") != "hello" || S(d, "machine_id") != machine || S(d, "target_machine_id") != S(s.cfg, "machine_id") || S(d, "projection_id") != Local.ID {
		return
	}
	s.mu.Lock()
	if p == nil {
		d["login_id"] = peer
		l := s.inboundLink(d, "lan")
		if l == nil {
			s.mu.Unlock()
			return
		}
		p = l.candidate("lan", S(d, "attempt_id"))
		p.peer, p.machine = peer, machine
		defer p.failed()
	}
	if S(d, "link_id") != p.l.id || S(d, "attempt_id") != p.attempt || S(d, "host_epoch") != p.l.epoch || S(d, "mode") != p.mode || !p.verify(n, c, Map(d["version"])) {
		s.mu.Unlock()
		return
	}
	reply := p.signal()
	reply["version"] = s.cfg["version"]
	reply["projection_id"] = Local.ID
	reply["modes"] = []string{p.mode}
	reply["mode"] = p.mode
	s.mu.Unlock()
	if directControl(st, "accept", reply) != nil {
		return
	}
	if p.ice && (p.readControl(st, "ping") == nil || directControl(st, "pong", p.binding()) != nil) {
		return
	}
	p.transfer(c, st)
}
