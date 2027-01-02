// Package relay joins authenticated, account-scoped sessions. A route is
// private to a single view and never addresses a caller-supplied upstream.
package relay

import (
	"context"
	"curio/remote/internal/quota"
	"curio/remote/internal/site"
	. "curio/remote/internal/wire"
	"github.com/coder/websocket"
	"github.com/google/uuid"
	"net/http"
	"slices"
	"sync"
	"sync/atomic"
	"time"
)

type Hub struct {
	s         *site.Site
	mu        sync.Mutex
	exchanges map[string]*exchange
	nodes     map[string]*node
	links     map[string]*route
	accounts  map[string]*account
	views     map[string]*view
	bytes     atomic.Int64
	rev       int
}
type account struct {
	day       string
	threshold [2]int
	flush     *time.Timer
	waiting   []*route
	budget    quota.Scheduler
}
type node struct {
	paths        map[string]reportedPath
	reported     time.Time
	released     []M
	version      M
	releaseHints bool
	lastRelease  string
	management   site.OnlineItem
	session      site.Session
	presence, id string
	host         M
	send         chan M
	cancel       context.CancelFunc
}
type view struct {
	management site.OnlineItem
	session    site.Session
	id         string
	send       chan M
	cancel     context.CancelFunc
	rev        int
}
type route struct {
	path                                          int
	resume                                        *restoration
	writes                                        sync.WaitGroup
	terminal                                      map[uint32]*flow
	management                                    site.OnlineItem
	h                                             *Hub
	id, attempt, account, view, epoch, machine    string
	source                                        site.Session
	client, host                                  *node
	ctx                                           context.Context
	cancel                                        context.CancelFunc
	sides                                         [2]*websocket.Conn
	ticket                                        [2]string
	reserve, state, renderer, projectionID, build string
	parts                                         []byte
	part, position                                int
	deadline                                      time.Time
	timer                                         *time.Timer
	activated, admitted                           bool
	projection                                    *Projection
	mux                                           *Mux
	workspace                                     M
	streams                                       map[uint32]*flow
	pending                                       atomic.Int64
}

// An update hint must never evict a slow node from the control channel.
// Called under h.mu for both initial sync and subsequent releases.
func (n *node) notifyRelease(version string) {
	if !n.releaseHints || n.lastRelease == version {
		return
	}
	select {
	case n.send <- Event("release.available", M{"version": version}):
		n.lastRelease = version
	default:
	}
}

func New(s *site.Site) http.Handler {
	h := &Hub{s: s, exchanges: map[string]*exchange{}, nodes: map[string]*node{}, links: map[string]*route{}, accounts: map[string]*account{}, views: map[string]*view{}}
	s.OnRelease(func(version string) {
		h.mu.Lock()
		defer h.mu.Unlock()
		for _, n := range h.nodes {
			n.notifyRelease(version)
		}
	})
	s.OnUsage(func(id string) (int, int) { h.mu.Lock(); defer h.mu.Unlock(); return h.count(id) })
	s.OnOnline(func(id string) bool {
		h.mu.Lock()
		defer h.mu.Unlock()
		if h.nodes[id] != nil {
			return true
		}
		for _, v := range h.views {
			if v.session.LoginID == id {
				return true
			}
		}
		return false
	})
	s.OnRevoke(h.revoke)
	s.OnManagement(h.onlineItems, h.disconnect)
	s.OnPause(func(id string) {
		h.mu.Lock()
		defer h.mu.Unlock()
		for _, l := range h.links {
			if l.account == id {
				l.close("relay_suspended")
			}
		}
	})
	return h
}
func (h *Hub) count(id string) (int, int) {
	var active, waiting int
	for _, l := range h.links {
		if l.account == id {
			if l.admitted {
				active++
			} else if l.state == "waiting" {
				waiting++
			}
		}
	}
	return active, waiting
}
func (h *Hub) account(id string) *account {
	a := h.accounts[id]
	if a == nil {
		a = &account{}
		h.accounts[id] = a
		a.budget.Policy = func() (quota.Policy, error) {
			u, e := h.s.Usage(id)
			w := h.s.Config().Scheduler
			return quota.Policy{Day: u.Day, Remaining: u.Remaining(), NormalRate: u.NormalBytesPerSecond, Rate: u.OverageBytesPerSecond, Interactive: w.InteractiveWeight, File: w.FileWeight}, e
		}
	}
	return a
}
func (n *node) emit(t string, d any) {
	if n == nil {
		return
	}
	select {
	case n.send <- Event(t, d):
	default:
		n.cancel()
	}
}
func (v *view) emit(t string, d any) {
	v.rev++
	select {
	case v.send <- M{"type": t, "revision": v.rev, "data": d}:
	default:
		v.cancel()
	}
}
func (h *Hub) machines(id, except string) []M {
	out := []M{}
	for _, n := range h.nodes {
		if n.session.AccountID == id && n.id != except && n.host != nil {
			out = append(out, n.host)
		}
	}
	return out
}
func (h *Hub) publish(n *node, m M) {
	old := n.host
	n.host = m
	for _, x := range h.exchanges {
		if x.host == n && (x.epoch != S(m, "host_epoch") || Map(m["policy"])["p2p"] != true || x.lan && Map(m["policy"])["lan"] != true) {
			h.endExchange(x, "cancelled")
		}
	}
	for _, r := range h.links {
		if r.host == n && Map(m["policy"])["relay"] == false {
			r.close("policy")
		}
	}
	h.rev++
	if old != nil && S(old, "host_epoch") != S(m, "host_epoch") {
		clear(n.paths)
		for _, l := range h.links {
			if l.host == n {
				l.close("host_changed")
			}
		}
	}
	t := "machine.upsert"
	d := m
	body := M{"revision": h.rev, "machine": m}
	if m == nil {
		if old == nil {
			return
		}
		t = "machine.remove"
		d = M{"host_epoch": S(old, "host_epoch"), "machine_id": n.id}
		body = Copy(d)
		body["revision"] = h.rev
	}
	for _, p := range h.nodes {
		if p != n && p.session.AccountID == n.session.AccountID {
			p.emit(t, body)
		}
	}
	for _, v := range h.views {
		if v.session.AccountID == n.session.AccountID {
			v.emit(t, d)
		}
	}
}
func (h *Hub) revoke(login string) {
	h.mu.Lock()
	if n := h.nodes[login]; n != nil {
		n.cancel()
		h.cancelExchanges(n)
		h.publish(n, nil)
		delete(h.nodes, login)
	}
	for _, v := range h.views {
		if v.session.LoginID == login {
			v.cancel()
		}
	}
	for _, l := range h.links {
		if l.source.LoginID == login || l.host.session.LoginID == login {
			l.close("revoked")
		}
	}
	nodes := make([]*node, 0, len(h.nodes))
	for _, n := range h.nodes {
		nodes = append(nodes, n)
	}
	h.mu.Unlock()
	for _, n := range nodes {
		h.syncRevocations(n)
	}
}
func (h *Hub) syncRevocations(n *node) {
	rev, items, e := h.s.Revocations(n.session.AccountID)
	if e != nil {
		n.cancel()
		return
	}
	for part := 0; ; part++ {
		k := min(len(items), 100)
		n.emit("revocations.snapshot", M{"revision": rev, "part": part, "last": k == len(items), "items": items[:k]})
		if k == len(items) {
			return
		}
		items = items[k:]
	}
}
func (l *route) signal() M {
	return M{"link_id": l.id, "attempt_id": l.attempt, "path_epoch": l.path, "host_epoch": l.epoch, "reservation_id": l.reserve}
}
func (l *route) info() M {
	m := M{"link_id": l.id, "view_id": l.view, "machine_id": l.machine, "host_epoch": l.epoch, "state": l.state, "mode": "relay", "path_epoch": l.path, "renderer": l.renderer, "probe_state": "disabled", "peer_version": l.host.host["version"]}
	if l.renderer == "host" && l.state == "ready" {
		m["build_id"] = l.build
		m["projection_id"] = l.projectionID
	}
	if l.state == "opening" {
		m["state"] = "connecting"
	}
	if l.position > 0 {
		m["position"] = l.position
	}
	return m
}
func (l *route) notify() {
	if v := l.h.views[l.source.LoginID+l.view]; v != nil {
		v.emit("link.changed", l.info())
	}
}
func (l *route) close(reason string) {
	h := l.h
	if h.links[l.id] != l {
		return
	}
	delete(h.links, l.id)
	l.cancel()
	if l.client != nil {
		// Cancellation prevents queued sends. Wait for a successful in-flight
		// write to finish accounting before acknowledging the release.
		go func(d M) {
			l.writes.Wait()
			h.mu.Lock()
			defer h.mu.Unlock()
			for _, n := range []*node{l.client, l.host} {
				if h.nodes[n.session.LoginID] != n {
					continue
				}
				n.released = append(n.released, d)
				if len(n.released) > 64 {
					n.released = n.released[1:]
				}
				n.emit("released", d)
			}
		}(l.signal())
	}
	if l.timer != nil {
		l.timer.Stop()
	}
	l.state = "closed"
	switch reason {
	case "disconnected", "reservation_expired", "workspace_unavailable", "data_closed", "shutdown":
		l.state = "offline"
	}
	l.notify()
	d := l.signal()
	d["reason"] = reason
	l.client.emit("close", d)
	l.host.emit("close", d)
	for _, c := range l.sides {
		if c != nil {
			go c.CloseNow()
		}
	}
	a := h.accounts[l.account]
	if a != nil {
		a.waiting = slices.DeleteFunc(a.waiting, func(p *route) bool { return p == l })
	}
	h.notifyUsage(l.account)
	go h.promote(l.account)
}
func (l *route) timeout() {
	if l.timer != nil {
		l.timer.Stop()
	}
	l.deadline = time.Now().Add(10 * time.Second)
	deadline := l.deadline
	l.timer = time.AfterFunc(10*time.Second, func() {
		l.h.mu.Lock()
		defer l.h.mu.Unlock()
		if l.deadline == deadline && !l.admitted && l.state != "waiting" {
			l.close("reservation_expired")
		}
	})
}
func (l *route) tickets() {
	l.timeout()
	for i, n := range []*node{l.client, l.host} {
		if n == nil {
			continue
		}
		l.ticket[i] = ID()
		d := l.signal()
		d["role"] = []string{"client", "host"}[i]
		d["expires_at"] = l.deadline.UTC()
		d["ticket"] = l.ticket[i]
		n.emit("relay.ready", d)
	}
}
func (h *Hub) promote(id string) {
	plan, e := h.s.Plan(id)
	if e != nil || plan.Paused || !h.s.SettlementReady() {
		return
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	a := h.accounts[id]
	if a == nil {
		return
	}
	slots := plan.Slots
	for _, p := range h.links {
		if p.account == id && p.reserve != "" {
			slots--
		}
	}
	for slots > 0 && len(a.waiting) > 0 {
		p := a.waiting[0]
		a.waiting = a.waiting[1:]
		if Map(p.host.host["policy"])["relay"] == false || h.nodes[p.host.session.LoginID] != p.host {
			p.close("policy")
			continue
		}
		p.reserve = ID()
		p.position = 0
		p.state = "connecting"
		p.tickets()
		p.notify()
		slots--
	}
	for i, p := range a.waiting {
		p.wait(i + 1)
	}
}
func (l *route) wait(pos int) {
	if l.position == pos {
		return
	}
	l.position = pos
	l.state = "waiting"
	l.timer.Stop()
	for i, c := range l.sides {
		l.ticket[i] = ""
		if c != nil {
			l.sides[i] = nil
			go c.CloseNow()
		}
	}
	d := l.signal()
	d["position"] = pos
	l.client.emit("waiting", d)
	l.host.emit("waiting", d)
	l.notify()
	l.h.notifyUsage(l.account)
}
func (l *route) activate() {
	if !l.activated || l.sides[1] == nil || l.client != nil && l.sides[0] == nil || l.admitted || l.state == "waiting" || l.state == "opening" {
		return
	}
	h := l.h
	plan, e := h.s.Plan(l.account)
	if e != nil || plan.Paused || !h.s.SettlementReady() || Map(l.host.host["policy"])["relay"] == false {
		l.close("relay_suspended")
		return
	}
	a := h.account(l.account)
	if l.reserve == "" {
		slots := plan.Slots
		for _, p := range h.links {
			if p.account == l.account && p.reserve != "" {
				slots--
			}
		}
		if slots <= 0 || len(a.waiting) > 0 {
			a.waiting = append(a.waiting, l)
			l.wait(len(a.waiting))
			go h.promote(l.account)
			return
		}
		l.reserve = ID()
		l.timeout()
	}
	l.state = "opening"
	d := l.signal()
	d["expires_at"] = l.deadline.UTC()
	if l.client != nil {
		l.client.emit("admit", d)
		return
	}
	l.mux = NewMux(l.ctx, l.id, func(f Frame) error { h.mu.Lock(); defer h.mu.Unlock(); return l.forward(0, f) })
	go func() {
		info, e := l.mux.Workspace()
		h.mu.Lock()
		defer h.mu.Unlock()
		if e != nil {
			l.close("workspace_unavailable")
			return
		}
		if h.links[l.id] == l {
			l.workspace = info
			l.state = "ready"
			l.notify()
		}
	}()
}
func (h *Hub) prepare(session site.Session, client *node, view string, d M) *route {
	id, target := S(d, "link_id"), S(d, "target_machine_id")
	if uuid.Validate(id) != nil || h.links[id] != nil {
		return nil
	}
	var host *node
	for _, n := range h.nodes {
		if n != client && n.session.AccountID == session.AccountID && n.host != nil && n.id == target {
			host = n
			break
		}
	}
	if host == nil || Map(host.host["policy"])["relay"] == false || client != nil && Map(client.host["policy"])["relay"] == false {
		return nil
	}
	epoch := S(host.host, "host_epoch")
	if val := S(d, "host_epoch"); val != "" && val != epoch {
		return nil
	}
	renderer := "client"
	if N(Map(host.host["version"]), "api_protocol_major") != N(Map(d["version"]), "api_protocol_major") {
		if client != nil {
			return nil
		}
		renderer = "host"
	}
	path := 1
	if client != nil {
		path = N(d, "path_epoch")
		if path < 1 || uint64(path) > 0xffffffff || S(d, "projection_id") != Local.ID {
			return nil
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	l := &route{management: site.OnlineItem{ID: uuid.NewString(), Account: session.AccountID, Since: time.Now()}, h: h, id: id, account: session.AccountID, attempt: S(d, "attempt_id"), view: view, machine: target, epoch: epoch, host: host, client: client, source: session, ctx: ctx, cancel: cancel, renderer: renderer, state: "connecting", activated: client == nil, streams: map[uint32]*flow{}}
	l.path = path
	if path > 1 {
		l.resume = &restoration{}
	}
	l.terminal = map[uint32]*flow{}
	h.links[id] = l
	l.timeout()
	offer := l.signal()
	offer["target_machine_id"] = target
	offer["version"] = d["version"]
	offer["login_id"] = session.LoginID
	if client != nil {
		offer["machine_id"] = client.id
	}
	offer["resumable"] = client != nil
	offer["peer_expires_at"] = session.ExpiresAt
	offer["modes"] = []string{"relay"}
	offer["renderer"] = renderer
	host.emit("offer", offer)
	return l
}
