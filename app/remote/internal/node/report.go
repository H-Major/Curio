package node

import (
	. "curio/remote/internal/wire"
	"github.com/coder/websocket"
	"slices"
	"strings"
	"time"
)

type reporter struct {
	socket  *websocket.Conn
	last    []DirectState
	at      time.Time
	writing bool
}

// Called on the existing maintenance tick. A single snapshot replaces the
// previous list, including on disconnect. A slow site never blocks a path.
func (s *session) report(now time.Time) {
	r := &s.reports
	if s.control == nil || !s.synced || r.writing {
		return
	}
	current := make([]DirectState, 0)
	for _, l := range s.links {
		if l.current == nil || l.state != "ready" || l.mode == "relay" || !l.disconnected.IsZero() || !l.current.valid() {
			continue
		}
		current = append(current, DirectState{Link: l.id, Peer: l.peer, Host: l.epoch, Epoch: l.pathEpoch, Mode: l.mode, Incoming: l.incoming})
	}
	slices.SortFunc(current, func(a, b DirectState) int { return strings.Compare(a.Link, b.Link) })
	if len(current) > 128 {
		current = current[:128]
	}
	if r.socket != s.control && len(current) == 0 {
		return
	}
	if r.socket == s.control && slices.Equal(r.last, current) && (len(current) == 0 || now.Sub(r.at) < 15*time.Second) {
		return
	}
	r.socket, r.last, r.at = s.control, current, now
	r.writing = true
	go func(c *websocket.Conn) {
		err := Write(s.ctx, c, websocket.MessageText, JSON(Event("path.snapshot", M{"items": current})))
		s.mu.Lock()
		defer s.mu.Unlock()
		r.writing = false
		if err != nil {
			r.socket = nil
		}
	}(s.control)
}
