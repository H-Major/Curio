package relay

import (
	"curio/remote/internal/site"
	. "curio/remote/internal/wire"
	"github.com/google/uuid"
	"testing"
	"time"
)

func TestCoordinationWithoutDataPlane(t *testing.T) {
	// No quota store or relay map is available to this test.
	h := &Hub{nodes: map[string]*node{}, exchanges: map[string]*exchange{}}
	account := ID()
	version := Parse(JSON(Version()))
	peer := func() *node {
		n := &node{id: ID(), session: site.Session{AccountID: account, LoginID: ID(), ExpiresAt: time.Now().Add(time.Hour)}, version: version, send: make(chan M, 8)}
		h.nodes[n.session.LoginID] = n
		return n
	}
	c, target, other := peer(), peer(), peer()
	other.session.AccountID = ID()
	target.host = M{"host_epoch": ID(), "policy": M{"relay": false, "p2p": true}, "version": version}
	msg := M{"link_id": ID(), "attempt_id": ID(), "target_machine_id": target.id, "host_epoch": target.host["host_epoch"], "version": version}
	h.handle(other, "p2p.prepare", msg)
	if len(h.exchanges) != 0 || len(target.send) != 0 {
		t.Fatal("cross-account offer")
	}
	h.handle(c, "p2p.prepare", msg)
	if len(h.links) != 0 || len(h.exchanges) != 1 || len(target.send) != 1 {
		t.Fatal("wrong routing")
	}
	offer := <-target.send
	if S(offer, "type") != "p2p.offer" || S(Map(offer["data"]), "login_id") != c.session.LoginID {
		t.Fatal("identity")
	}
	h.handle(target, "p2p.accept", msg)
	if len(c.send) != 1 || S(<-c.send, "type") != "p2p.accept" {
		t.Fatal("missing acceptance")
	}
	h.handle(other, "p2p.close", msg)
	if len(h.exchanges) != 1 {
		t.Fatal("unrelated close")
	}
	h.handle(target, "withdraw", M{"host_epoch": msg["host_epoch"]})
	if len(h.exchanges) != 0 || len(h.links) != 0 {
		t.Fatal("withdraw")
	}
}

func TestResumeStreamProjection(t *testing.T) {
	h := &Hub{links: map[string]*route{}}
	l := &route{id: ID(), epoch: ID(), attempt: ID(), h: h, path: 2, client: &node{}, projection: Local, reserve: ID(), streams: map[uint32]*flow{}}
	h.links[l.id] = l
	l.resume = &restoration{stage: "switch.ready", rx: [2]map[uint32]Receipt{
		{3: {Stream: 3, Ack: 4}}, {3: {Stream: 3, Ack: 2, Fin: true}},
	}}
	f := Frame{Link: uuid.MustParse(l.id), Type: Control, Epoch: 2}
	d := l.signal()
	d["stream_id"] = 3
	for _, path := range []string{"/api/v1/admin/network", "/api/v1/projects"} {
		d["open"] = Request{Kind: "http", Method: "GET", Path: path}
		f.Body = JSON(Event("resume.stream", d))
		_, _, err := l.switchFrame(0, f)
		if (err == nil) != (path == "/api/v1/projects") {
			t.Fatal("projection", path, err)
		}
	}
	s := l.streams[3]
	if s == nil || s.seq != [2]uint64{2, 4} || !s.end[0] || s.end[1] {
		t.Fatal("direction")
	}
	if err := l.forward(1, Frame{Link: f.Link, Type: Data, Epoch: 2, Stream: 3, Seq: 5}); err == nil {
		t.Fatal("data before commit")
	}
}

func TestAdminDirectRequiresBothOnlineReports(t *testing.T) {
	account, epoch, link := ID(), ID(), ID()
	h := &Hub{nodes: map[string]*node{}, links: map[string]*route{}}
	add := func() *node {
		n := &node{management: site.OnlineItem{ID: ID()}, session: site.Session{AccountID: account, LoginID: ID()}}
		h.nodes[n.session.LoginID] = n
		return n
	}
	a, b := add(), add()
	b.host = M{"host_epoch": epoch, "policy": M{"p2p": true}}
	give := func(n, peer *node, in bool, seq uint32) {
		n.report(M{"items": []DirectState{{Link: link, Peer: peer.session.LoginID, Host: epoch, Epoch: seq, Mode: "p2p", Incoming: in}}})
	}
	check := func(expected int) {
		t.Helper()
		items := h.directItems(nil, a, time.Now())
		if len(items) != expected {
			t.Fatal("unexpected count", len(items))
		}
		if expected > 0 && (items[0].ID == link || items[0].Source != a.management.ID || items[0].Target != b.management.ID) {
			t.Fatal("bad identity")
		}
		if active, waiting := h.count(account); active != 0 || waiting != 0 {
			t.Fatal("direct path counted as relay")
		}
	}
	give(a, b, false, 2)
	check(0)
	give(b, a, true, 1)
	check(0)
	give(b, a, true, 2)
	check(1)
	b.session.AccountID = ID()
	check(0)
	b.session.AccountID = account
	b.reported = time.Now().Add(-time.Minute)
	check(0)
	give(b, a, true, 2)
	h.links[link] = &route{client: a, admitted: true}
	check(0)
	delete(h.links, link)
	a.report(M{"items": []DirectState{}})
	check(0)
}
