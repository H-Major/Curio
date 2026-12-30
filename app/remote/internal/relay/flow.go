package relay

import (
	. "curio/remote/internal/wire"
	"github.com/coder/websocket"
	"time"
)

// Only the relay can announce flow control. Short waits need no signalling.
// Synchronize the resume before delivery so a late wait cannot suspend the
// next read on this stream. Dead connections cancel both writes.
func (l *route) deferredDelivery(f Frame, side int, send func() error) func() error {
	if f.Type != Data {
		return send
	}
	peers := l.sides
	notify := func(kind string) {
		data := M{"stream_id": f.Stream, "direction": []string{"up", "down"}[side]}
		if kind == "flow.wait" {
			data["reason"] = "quota"
		}
		msg := Frame{Type: Control, Link: f.Link, Epoch: f.Epoch, Body: JSON(Event(kind, data))}
		for _, peer := range peers {
			if peer != nil {
				_ = Write(l.ctx, peer, websocket.MessageBinary, msg.Encode())
			}
		}
	}
	done := make(chan struct{})
	timer := time.AfterFunc(time.Second, func() {
		defer close(done)
		if l.ctx.Err() == nil {
			notify("flow.wait")
		}
	})
	return func() error {
		if !timer.Stop() {
			<-done
			notify("flow.resume")
		}
		return send()
	}
}
