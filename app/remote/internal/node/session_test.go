package node

import (
	"curio/remote/internal/wire"
	"testing"
)

func TestRelaySignalStatus(t *testing.T) {
	s := &session{}
	l := &link{s: s, state: "offline"}
	for _, ready := range []bool{false, true} {
		s.welcomed = ready
		_, data := s.request("GET", "/machines", nil, "")
		if data.(wire.M)["signal_ready"] != ready {
			t.Fatal(data)
		}
		if (l.info()["error"] == "SIGNAL_UNAVAILABLE") == ready {
			t.Fatal(l.info())
		}
	}
}
