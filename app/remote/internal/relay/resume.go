package relay

import (
	. "curio/remote/internal/wire"
	"encoding/json"
	"github.com/coder/websocket"
	"time"
)

// Only the admitted data sockets see these snapshots. They never enter
// station signalling, management, logs or durable storage.
type restoration struct {
	stage string
	rx    [2]map[uint32]Receipt
}

func (l *route) switchFrame(side int, f Frame) (*websocket.Conn, Frame, error) {
	bad := func() (*websocket.Conn, Frame, error) { return nil, Frame{}, Invalid }
	msg := Parse(f.Body)
	d := Map(msg["data"])
	kind := S(msg, "type")
	r := l.resume
	if r == nil || l.h.links[l.id] != l || f.Link.String() != l.id || int(f.Epoch) != l.path || l.client == nil || l.projection == nil || l.reserve == "" || S(d, "link_id") != l.id || S(d, "attempt_id") != l.attempt || S(d, "host_epoch") != l.epoch || N(d, "path_epoch") != l.path {
		return bad()
	}
	switch kind {
	case "resume":
		if side != 0 || l.admitted || l.state != "opening" || time.Now().After(l.deadline) || S(d, "projection_id") != l.projectionID || S(d, "machine_id") != l.client.id || S(d, "target_machine_id") != l.machine || !Supports(Map(d["version"]), ResumeFeature) {
			return bad()
		}
		l.admitted = true
		l.timer.Stop()
		l.h.notifyUsage(l.account)
		r.stage = "resume"
	case "switch.prepare", "switch.ready":
		if !(side == 0 && kind == "switch.prepare" && r.stage == "resume" || side == 1 && kind == "switch.ready" && r.stage == "switch.prepare") {
			return bad()
		}
		receipts, e := Receipts(d)
		if e != nil {
			return bad()
		}
		r.rx[side] = receipts
		r.stage = kind
	case "resume.stream":
		if side != 0 || r.stage != "switch.ready" || len(l.streams) >= 64 {
			return bad()
		}
		id := uint32(N(d, "stream_id"))
		a, b := r.rx[0][id], r.rx[1][id]
		if id%2 == 0 || a.Stream != id || b.Stream != id || b.Ack == 0 || a.Reset || b.Reset || a.Fin && b.Fin || l.streams[id] != nil {
			return bad()
		}
		var req Request
		s := &flow{seq: [2]uint64{b.Ack, a.Ack}, end: [2]bool{b.Fin, a.Fin}}
		if json.Unmarshal(JSON(d["open"]), &req) != nil || l.classify(s, req) != nil {
			return bad()
		}
		l.streams[id] = s
		return nil, Frame{}, nil
	case "resume.end":
		if side != 0 || r.stage != "switch.ready" || d["count"] == nil || N(d, "count") != len(l.streams) {
			return bad()
		}
		for id, b := range r.rx[1] {
			a := r.rx[0][id]
			if b.Ack != 0 && !a.Reset && !b.Reset && !(a.Fin && b.Fin) && l.streams[id] == nil {
				return bad()
			}
		}
		r.stage = "bound"
		f.Body = JSON(Event("resume.bound", l.signal()))
		return l.sides[0], f, nil
	case "switch.commit":
		if side != 0 || r.stage != "bound" && r.stage != "committing" && r.stage != "committed" {
			return bad()
		}
		if r.stage != "committed" {
			r.stage = "committing"
		}
	case "switch.committed":
		if side != 1 || r.stage != "committing" && r.stage != "committed" {
			return bad()
		}
		r.stage = "committed"
	case "switch.status", "switch.abort":
		if !l.admitted {
			return bad()
		}
	default:
		return bad()
	}
	return l.sides[1-side], f, nil
}
