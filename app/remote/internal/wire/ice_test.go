package wire

import (
	"net/netip"
	"testing"
)

func TestTrickleBounds(t *testing.T) {
	for _, addr := range []string{"127.0.0.1", "10.0.0.1", "100.64.0.1", "255.255.255.255", "2001:db8::1", "fc00::1", "224.0.0.1", "fe80::1", "::ffff:10.0.0.1"} {
		if UsableIP(netip.MustParseAddr(addr), false) {
			t.Fatalf("accepted special address %s", addr)
		}
	}
	if !UsableIP(netip.MustParseAddr("2001:abcd::2"), false) {
		t.Fatal("global IPv6")
	}
	c := Candidate{Foundation: "1", Component: 1, Transport: "udp", Address: "10.0.0.1", Port: 5555, Priority: 2, Type: "host"}
	msg := Parse(JSON(Batch{Kind: "ice", Ufrag: "abcd", Password: "abcdefghijklmnopqrstuvwxyz", Candidates: []Candidate{c}}))
	var stream Trickle
	if _, err := stream.Receive(msg, false); err == nil {
		t.Fatal("private candidate without LAN")
	}
	if b, e := stream.Receive(msg, true); e != nil || b == nil {
		t.Fatal(e)
	}
	if b, e := stream.Receive(msg, true); e != nil || b != nil {
		t.Fatal("duplicate")
	}
	msg["end"] = true
	if _, err := stream.Receive(msg, true); err == nil {
		t.Fatal("conflicting repeat")
	}
	for _, part := range []Batch{
		{Kind: "ice", Part: 2, End: true, Candidates: []Candidate{}},
		{Kind: "ice", Part: 1, Candidates: make([]Candidate, 32)},
	} {
		if _, err := stream.Receive(Parse(JSON(part)), true); err == nil {
			t.Fatal("unbounded or out of order")
		}
	}
	c.Type = "srflx"
	if _, err := stream.Receive(Parse(JSON(Batch{Kind: "ice", Part: 1, Candidates: []Candidate{c}})), true); err == nil {
		t.Fatal("private reflection")
	}
}
