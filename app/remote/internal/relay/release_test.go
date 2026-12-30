package relay

import (
	"curio/remote/internal/wire"
	"testing"
)

func TestReleaseHints(t *testing.T) {
	n := node{send: make(chan wire.M, 1)}
	n.notifyRelease("1.0.0")
	if len(n.send) != 0 {
		t.Fatal("legacy node received hint")
	}
	n.releaseHints = true
	n.notifyRelease("1.0.0")
	n.notifyRelease("1.0.1") // full queue must not disconnect the node
	for _, version := range []string{"1.0.0", "1.0.1"} {
		if len(n.send) != 1 {
			t.Fatal("missing hint")
		}
		msg := <-n.send
		if msg["type"] != "release.available" || wire.Map(msg["data"])["version"] != version {
			t.Fatal(msg)
		}
		n.notifyRelease(version)
		if len(n.send) != 0 {
			t.Fatal("duplicate hint")
		}
		n.notifyRelease("1.0.1")
	}
}
