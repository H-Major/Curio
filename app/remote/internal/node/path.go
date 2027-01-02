package node

import (
	"context"
	. "curio/remote/internal/wire"
	"github.com/coder/websocket"
	"github.com/google/uuid"
	"net"
	"slices"
	"strings"
	"time"
)

// One path owns one physical transport. All selection, revocation and
// journal changes run under session.mu. I/O runs outside the lock.
type path struct {
	socket                                               *websocket.Conn
	l                                                    *link
	ctx                                                  context.Context
	cancel                                               context.CancelFunc
	mode, attempt, peer, machine, expires, reservation   string
	epoch                                                uint32
	resume, activated, admitted, ice, local, lanFallback bool
	candidates                                           chan M
	send                                                 Sender
	queue                                                chan Frame
	remote                                               map[uint32]Receipt
	bound                                                map[uint32]bool
	held, queued                                         []Frame
	phase                                                string
	started, check                                       time.Time
	rtt                                                  int64
	serial                                               int
	stats                                                uint64
	statTime                                             time.Time
}

func (l *link) candidate(mode, attempt string) *path {
	ctx, cancel := context.WithCancel(l.ctx)
	p := &path{l: l, socket: l.s.control, ctx: ctx, cancel: cancel, attempt: attempt, mode: mode, epoch: l.pathEpoch + 1, started: time.Now(), ice: mode == "p2p"}
	if p.ice {
		p.candidates = make(chan M, 36)
	}
	if mode == "relay" {
		l.relay = p
	} else {
		l.direct = p
	}
	return p
}

// A candidate belongs to exactly one presence, even after the same
// login reconnects. Never send credentials on a replacement socket.
func (p *path) coordinate(kind string, d M) error {
	s := p.l.s
	s.mu.Lock()
	allowed := p.socket != nil && p.socket == s.control && p.ctx.Err() == nil && p.l.allowed(p.mode)
	s.mu.Unlock()
	if !allowed {
		return Invalid
	}
	return Write(s.ctx, p.socket, websocket.MessageText, JSON(Event(kind, d)))
}

func (p *path) binding() M {
	return M{"link_id": p.l.id, "host_epoch": p.l.epoch, "attempt_id": p.attempt}
}
func (p *path) signal() M {
	d := p.binding()
	d["path_epoch"] = p.epoch
	if p.reservation != "" {
		d["reservation_id"] = p.reservation
	}
	return d
}
func (p *path) release() {
	l := p.l
	if p.mode != "relay" {
		return
	}
	if p.resume && l.releaseAttempt != p.attempt {
		l.released = "pending"
		l.releaseAttempt = p.attempt
	}
	msg := p.signal()
	control := p.socket
	go func() {
		for _, delay := range []time.Duration{0, 2 * time.Second, 5 * time.Second} {
			if delay > 0 {
				select {
				case <-l.ctx.Done():
					return
				case <-time.After(delay):
				}
				l.s.mu.Lock()
				retry := l.released == "pending" && l.releaseAttempt == p.attempt && l.s.control == control
				l.s.mu.Unlock()
				if !retry {
					return
				}
			}
			if control == nil {
				return
			}
			if Write(l.s.ctx, control, websocket.MessageText, JSON(Event("release", msg))) != nil {
				return
			}
		}
	}()
}
func (p *path) closeExchange(reason string) {
	if !p.ice {
		return
	}
	d := p.binding()
	d["reason"] = reason
	if p.socket != nil {
		go Write(p.l.s.ctx, p.socket, websocket.MessageText, JSON(Event("p2p.close", d)))
	}
}

func (l *link) allowed(mode string) bool {
	s := l.s
	if Map(s.profile["policy"])[mode] != true {
		return false
	}
	if l.incoming {
		return s.profile["allow_inbound"] == true && S(s.profile, "host_epoch") == l.epoch
	}
	host := s.machines[l.machine]
	return host == nil || S(host, "host_epoch") == l.epoch && Map(host["policy"])[mode] != false
}
func (p *path) valid() bool {
	l := p.l
	return p.ctx.Err() == nil && l.s.links[l.id] == l && l.allowed(p.mode) && l.s.revoked[p.peer] == nil && (l.peer == "" || l.peer == p.peer) && (l.peerMachine == "" || p.machine == l.peerMachine)
}
func (l *link) policyChanged() {
	for _, p := range []*path{l.direct, l.relay, l.current} {
		if p != nil && (!l.allowed(p.mode) || p.ice && p.send == nil && p.local && !l.allowed("lan")) {
			p.stop(true)
		}
	}
	if l.ctx.Err() == nil && !l.incoming && l.resumable && l.current != nil && Map(l.s.profile["policy"])["auto_upgrade"] == true {
		l.nextProbe = time.Now()
	}
}
func (l *link) connect(host M, recovery bool) {
	if !recovery {
		l.epoch = S(host, "host_epoch")
	}
	if l.epoch == "" || l.incoming || l.ctx.Err() != nil || l.pending != nil {
		return
	}
	if l.probeLAN(true) {
		return
	}
	l.race()
}
func (l *link) race() {
	s := l.s
	if l.direct == nil && l.startICE() {
		l.raceUntil = time.Now().Add(1500 * time.Millisecond)
	}
	if l.allowed("relay") && l.relay == nil && l.current == nil && s.welcomed && s.machines[l.machine] != nil && (!l.registered || Supports(s.siteVersion, ResumeFeature)) {
		p := l.candidate("relay", ID())
		d := p.signal()
		d["version"] = s.cfg["version"]
		d["target_machine_id"] = l.machine
		d["modes"] = []string{"relay"}
		d["projection_id"] = Local.ID
		go func() {
			if p.coordinate("prepare", d) != nil {
				p.failed()
			}
		}()
	}
	l.exhausted()
}
func (l *link) probeLAN(fallback bool) bool {
	s := l.s
	if s.lan == nil || !l.allowed("lan") || l.direct != nil {
		return false
	}
	remote := s.lan.peers[l.machine]
	if remote.addr == "" || time.Since(remote.seen) > 45*time.Second || S(remote.host, "host_epoch") != l.epoch || s.revoked[remote.login] != nil {
		return false
	}
	p := l.candidate("lan", ID())
	p.peer, p.machine = remote.login, l.machine
	p.lanFallback = fallback
	l.tried = true
	go p.dialLAN(s.lan, remote.addr)
	return true
}
func (l *link) probe() {
	if l.direct != nil || l.pending != nil || l.incoming || l.mode == "lan" || !l.resumable && l.registered {
		return
	}
	l.nextProbe = time.Now().Add([]time.Duration{30, 60, 120, 300}[min(l.delay, 3)] * time.Second)
	l.delay++
	if !l.probeLAN(l.mode != "p2p") && l.mode != "p2p" {
		l.startICE()
	}
	if l.direct != nil {
		l.notify()
	}
}
func (l *link) exhausted() {
	if l.ctx.Err() != nil || l.current != nil || l.direct != nil || l.relay != nil || l.pending != nil {
		return
	}
	if !l.registered {
		if !l.incoming {
			l.offline()
		} else {
			l.remove(false)
		}
	} else if !l.incoming {
		l.nextProbe = time.Now().Add(time.Second)
	}
}
func (p *path) failed() {
	s := p.l.s
	s.mu.Lock()
	defer s.mu.Unlock()
	p.stop(true)
}
func (p *path) stop(release bool) {
	l := p.l
	if p.ctx.Err() != nil {
		return
	}
	p.cancel()
	if release {
		p.release()
		p.closeExchange("cancelled")
	}
	if l.direct == p {
		l.direct = nil
		l.raceUntil = time.Time{}
	}
	if l.relay == p {
		l.relay = nil
		l.position = 0
	}
	if l.pending == p {
		l.lostCandidate(p)
	}
	if l.ctx.Err() != nil {
		return
	}
	if l.current == p {
		l.current = nil
		if !l.registered || !l.resumable || l.state != "ready" {
			l.offline()
			return
		}
		l.disconnected = time.Now()
		l.nextProbe = time.Now()
		if !l.incoming && l.pending == nil {
			l.connect(l.s.machines[l.machine], true)
		}
	} else if p.lanFallback && p.send == nil && !l.incoming {
		if l.current == nil {
			l.race()
		} else if l.mode == "relay" {
			l.startICE()
		}
	}
	if l.relay != nil {
		l.relay.activate()
	}
	l.exhausted()
	if l.ctx.Err() == nil && l.state == "ready" {
		l.notify()
	}
}
func (p *path) attach(send Sender) {
	p.send = send
	p.queue = make(chan Frame, 4096)
	ctx, q := p.ctx, p.queue
	go func() {
		for {
			select {
			case <-ctx.Done():
				return
			case f := <-q:
				if ctx.Err() != nil {
					return
				}
				if send(f) != nil {
					p.failed()
					return
				}
			}
		}
	}()
}
func (p *path) enqueue(f Frame) error {
	if !p.valid() {
		return Invalid
	}
	f.Epoch = p.epoch
	select {
	case p.queue <- f:
		return nil
	default:
		return Invalid
	}
}
func (p *path) control(kind string, fields M) error {
	d := p.signal()
	for k, v := range fields {
		d[k] = v
	}
	body := JSON(Event(kind, d))
	if len(body) > 65536 {
		return Invalid
	}
	return p.enqueue(Frame{Type: Control, Link: uuid.MustParse(p.l.id), Body: body})
}
func (p *path) registerData() M {
	l := p.l
	d := p.signal()
	if l.incoming {
		d["direction"] = "inbound"
		d["grant_id"] = l.grant
	} else {
		d["direction"] = "outbound"
		d["view_id"] = l.view
	}
	d["machine_id"] = l.machine
	d["mode"] = p.mode
	d["projection_id"] = Local.ID
	d["resumable"] = p.resume
	d["peer_login_id"] = p.peer
	d["peer_expires_at"] = p.expires
	return d
}
func (p *path) selectReady() {
	l := p.l
	if l.incoming || !p.valid() || p.send == nil || l.pending != nil || p.mode == "relay" && !p.admitted {
		return
	}
	if l.current == p {
		return
	}
	if l.pathEpoch == 0 {
		l.bind(p)
		l.state = "opening"
		go p.open()
		return
	}
	if l.state != "ready" {
		return
	}
	if !l.resumable || !p.resume || p.mode == "relay" && l.current != nil {
		p.stop(true)
		return
	}
	l.pending = p
	p.epoch = l.pathEpoch + 1
	p.phase = "preparing"
	p.check = time.Now()
	go p.begin()
}
func (l *link) bind(p *path) {
	if l.direct == p {
		l.direct = nil
	}
	if l.relay == p {
		l.relay = nil
	}
	l.current = p
	l.pathEpoch = p.epoch
	l.mode = p.mode
	l.peer = p.peer
	l.peerMachine = p.machine
	l.committed = p.attempt
	l.resumable = p.resume
	l.position = 0
	l.delay = 0
	l.nextProbe = time.Now().Add(30 * time.Second)
	l.disconnected = time.Time{}
	if p.mode == "relay" {
		l.released = ""
	} else if l.relay != nil {
		l.relay.stop(true)
	}
}
func (p *path) register() error {
	l, s := p.l, p.l.s
	if !p.valid() || p.peer == "" || l.registered || l.current != p {
		return Invalid
	}
	d := p.registerData()
	s.mu.Unlock()
	grant, e := s.a.call("ipc.register", d)
	s.mu.Lock()
	if e != nil {
		return e
	}
	if !p.valid() || l.current != p {
		go s.a.call("ipc.revoke", p.signal())
		return Invalid
	}
	l.registered = true
	l.grant = S(grant, "grant_id")
	return nil
}
func (p *path) open() {
	l, s := p.l, p.l.s
	s.mu.Lock()
	defer s.mu.Unlock()
	if p.register() != nil {
		p.stop(true)
		return
	}
	l.mux = NewMux(l.ctx, l.id, func(f Frame) error {
		s.mu.Lock()
		defer s.mu.Unlock()
		return l.out(f)
	})
	s.mu.Unlock()
	info, e := l.mux.Workspace()
	s.mu.Lock()
	if !p.valid() || l.current != p {
		return
	}
	if e != nil {
		l.offline()
		return
	}
	l.workspace = info
	l.state = "ready"
	l.record(p.mode != "relay")
	l.notify()
	if l.direct != nil {
		l.direct.selectReady()
	}
}

func networks() string {
	addrs, _ := net.InterfaceAddrs()
	list := []string{}
	for _, a := range addrs {
		list = append(list, a.String())
	}
	slices.Sort(list)
	return strings.Join(list, ",")
}
func (s *session) monitor() {
	tick := time.NewTicker(time.Second)
	defer tick.Stop()
	prev, addr := time.Now(), networks()
	count := 0
	for {
		select {
		case <-s.ctx.Done():
			return
		case now := <-tick.C:
			count++
			changed := now.Sub(prev) > 5*time.Second
			if changed || count%5 == 0 {
				next := networks()
				changed = changed || next != addr
				addr = next
			}
			prev = now
			s.mu.Lock()
			for _, l := range s.links {
				l.tick(now, changed)
			}
			s.report(now)
			s.mu.Unlock()
		}
	}
}
func (l *link) tick(now time.Time, changed bool) {
	if !l.disconnected.IsZero() && now.Sub(l.disconnected) >= 30*time.Second {
		l.offline()
		return
	}
	if l.pending != nil {
		l.pending.checkSwitch(now)
		return
	}
	if d := l.direct; d != nil && now.Sub(d.started) > 15*time.Second {
		d.stop(true)
	}
	if l.ctx.Err() != nil {
		return
	}
	if p := l.current; p != nil && l.state == "ready" && p.resume && p.mode != "relay" && (p.statTime.IsZero() || p.stats != l.log.saved) {
		p.stats = l.log.saved
		p.statTime = now
		_ = p.control("direct.stats", M{"tx_bytes": p.stats})
		l.notify()
	}
	if l.incoming || l.direct != nil || l.state == "offline" || l.state == "incompatible" {
		return
	}
	if l.current == nil && l.registered && l.relay == nil && now.After(l.nextProbe) {
		l.connect(nil, true)
		return
	}
	if l.mode == "lan" || !l.nextProbe.IsZero() && !changed && now.Before(l.nextProbe) {
		return
	}
	if changed {
		l.delay = 0
	}
	if l.state == "waiting" || l.state == "ready" && l.resumable && Map(l.s.profile["policy"])["auto_upgrade"] == true {
		l.probe()
	}
}
