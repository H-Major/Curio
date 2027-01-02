package node

import (
	"bytes"
	"context"
	. "curio/remote/internal/wire"
	"github.com/google/uuid"
	"testing"
	"time"
)

func TestReplayLedger(t *testing.T) {
	var j journal
	f := Frame{Link: uuid.New(), Type: Open, Epoch: 1, Stream: 3, Seq: 1, Body: JSON(Request{Kind: "http", Method: "POST", Path: "/api/v1/branches"})}
	if _, err := j.retain(f, true); err != nil {
		t.Fatal(err)
	}
	x := j.live[3]
	f.Seq, f.Type, f.Body = 2, Data, []byte("relayed")
	_, _ = j.retain(f, true)
	f.Seq, f.Body = 3, []byte("direct")
	_, _ = j.retain(f, false)
	if j.validate(map[uint32]Receipt{}) == nil {
		t.Fatal("missing receipt")
	}
	r := Receipt{Stream: 3, Ack: 2, Credit: Chunk}
	j.confirm(x, r)
	if j.saved != 0 || len(x.frames) != 1 || x.frames[0].frame.Seq != 3 || len(x.open) == 0 {
		t.Fatal("lost receipt or metadata")
	}
	if x.valid(Receipt{Stream: 3, Ack: 4, Credit: Chunk}) || x.valid(Receipt{Stream: 3, Ack: 1, Credit: Chunk}) {
		t.Fatal("invalid resume")
	}
	r.Ack = 3
	j.confirm(x, r)
	j.confirm(x, r)
	if j.saved != 6 || j.bytes != 0 {
		t.Fatal("duplicate accounting")
	}
}
func TestOpenDispatchedOnceAndSwitchStatus(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	var pipe bytes.Buffer
	s := &session{a: &agent{out: &pipe}, ctx: ctx, profile: M{"allow_inbound": true, "host_epoch": ID(), "policy": M{"p2p": true}}, links: map[string]*link{}}
	l := s.newLink(ID(), "", ID(), S(s.profile, "host_epoch"), true)
	p := l.candidate("p2p", ID())
	p.resume = true
	p.epoch = 2
	p.queue = make(chan Frame, 8)
	l.bind(p)
	l.registered = true
	f := Frame{Type: Open, Epoch: 2, Link: uuid.MustParse(l.id), Stream: 3, Seq: 1, Body: JSON(Request{Kind: "http", Method: "POST"})}
	if p.receive(f) != nil || p.receive(f) != nil || pipe.Len() != len(f.Encode()) || len(p.queue) != 2 {
		t.Fatal("repeated OPEN")
	}
	for _, kind := range []string{"switch.status", "switch.commit", "switch.abort"} {
		cmd := Frame{Type: Control, Link: f.Link, Epoch: 2, Body: JSON(Event(kind, p.signal()))}
		if p.receive(cmd) != nil {
			t.Fatal(kind)
		}
	}
	<-p.queue
	<-p.queue
	status := Map(Parse((<-p.queue).Body)["data"])
	if N(status, "committed_epoch") != 2 || S(status, "committed_attempt_id") != p.attempt {
		t.Fatal("unconfirmed")
	}
	for range 2 {
		if S(Parse((<-p.queue).Body), "type") != "switch.committed" {
			t.Fatal("not idempotent")
		}
	}
	late := l.candidate("p2p", ID())
	l.pending = late
	l.incoming = false
	late.resume = true
	late.queue = make(chan Frame, 2)
	late.phase = "committing"
	late.check = time.Now().Add(-3 * time.Second)
	late.checkSwitch(time.Now())
	if len(late.queue) != 1 || S(Parse((<-late.queue).Body), "type") != "switch.status" || l.current != p {
		t.Fatal("ambiguous commit")
	}
}
