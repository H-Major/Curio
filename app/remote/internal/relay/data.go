package relay

import (
	"context"
	"curio/remote/internal/quota"
	"curio/remote/internal/site"
	. "curio/remote/internal/wire"
	"encoding/json"
	"github.com/coder/websocket"
	"net/http"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
)

type flow struct {
	file, asset bool
	seq         [2]uint64
	end         [2]bool
	pending     [2]atomic.Int64
}

func (h *Hub) data(w http.ResponseWriter, r *http.Request, u site.Session) {
	ticket := r.Header.Get("X-Relay-Ticket")
	if ticket == "" {
		http.Error(w, "", 403)
		return
	}
	h.mu.Lock()
	var l *route
	var side int
	for _, p := range h.links {
		for i, n := range []*node{p.client, p.host} {
			if n != nil && n.session.LoginID == u.LoginID && p.ticket[i] == ticket && time.Now().Before(p.deadline) {
				l = p
				side = i
				p.ticket[i] = ""
			}
		}
	}
	h.mu.Unlock()
	if l == nil {
		http.Error(w, "", 403)
		return
	}
	c, e := websocket.Accept(w, r, nil)
	if e != nil {
		return
	}
	defer c.CloseNow()
	c.SetReadLimit(Max)
	h.mu.Lock()
	if h.links[l.id] != l || time.Now().After(l.deadline) {
		h.mu.Unlock()
		return
	}
	l.sides[side] = c
	l.activate()
	h.mu.Unlock()
	ctx, cancel := context.WithCancel(l.ctx)
	defer cancel()
	go Alive(ctx, c)
	for {
		t, b, e := c.Read(ctx)
		if e != nil || t != websocket.MessageBinary {
			break
		}
		f, e := Decode(b)
		if e != nil {
			break
		}
		h.mu.Lock()
		if l.sides[side] != c {
			h.mu.Unlock()
			return
		}
		if f.Type == Control {
			var dest *websocket.Conn
			dest, f, e = l.switchFrame(side, f)
			h.mu.Unlock()
			if e == nil && dest != nil {
				e = Write(ctx, dest, websocket.MessageBinary, f.Encode())
			}
		} else {
			e = l.forward(side, f)
			h.mu.Unlock()
		}
		if e != nil {
			break
		}
	}
	h.mu.Lock()
	if l.sides[side] == c {
		l.close("data_closed")
	}
	h.mu.Unlock()
}

// Called under Hub.mu. A stalled consumer never causes unbounded buffering.
func (l *route) forward(side int, f Frame) error {
	h := l.h
	if h.links[l.id] != l || l.projection == nil || f.Link.String() != l.id || int(f.Epoch) != l.path || l.resume != nil && l.resume.stage != "committed" || f.Stream%2 != 1 {
		return Invalid
	}
	s := l.streams[f.Stream]
	if s == nil && f.Type == Ack && l.client != nil {
		s = l.terminal[f.Stream]
	}
	if f.Type == Open {
		if side != 0 || s != nil || l.terminal[f.Stream] != nil || len(l.streams) >= 64 {
			return Invalid
		}
		var req Request
		if json.Unmarshal(f.Body, &req) != nil {
			return Invalid
		}
		s = &flow{}
		if !l.admitted {
			if req.Kind != "workspace" || l.state != "opening" || time.Now().After(l.deadline) {
				return Invalid
			}
			l.admitted = true
			l.timer.Stop()
			h.notifyUsage(l.account)
		} else if err := l.classify(s, req); err != nil {
			return err
		}
		l.streams[f.Stream] = s
	}
	if s == nil {
		if f.Type == Ack || f.Type == Reset || f.Type == Fin {
			return nil
		}
		return Invalid
	}
	if f.Type != Ack {
		if s.end[side] && f.Type != Reset || s.seq[side]+1 != f.Seq {
			return Invalid
		}
		s.seq[side]++
		if f.Type == Fin {
			s.end[side] = true
		}
		if f.Type == Reset || s.end[0] && s.end[1] {
			delete(l.streams, f.Stream)
			if l.client != nil {
				if len(l.terminal) >= 1024 {
					for k := range l.terminal {
						if k+2048 <= f.Stream {
							delete(l.terminal, k)
						}
					}
				}
				if len(l.terminal) < 1024 {
					l.terminal[f.Stream] = s
				}
			}
		}
	}
	c := l.sides[1-side]
	mux := l.mux
	send := func() error {
		if l.ctx.Err() != nil {
			return Invalid
		}
		if c == nil {
			if mux == nil {
				return Invalid
			}
			return mux.Dispatch(f)
		}
		return Write(l.ctx, c, websocket.MessageBinary, f.Encode())
	}
	// Queue headers, payloads and FIN in stream order, including empty FIN.
	size := int64(40 + len(f.Body))
	s.pending[side].Add(size)
	l.pending.Add(size)
	h.bytes.Add(size)
	l.writes.Add(1)
	drop := func() { defer l.writes.Done(); s.pending[side].Add(-size); l.pending.Add(-size); h.bytes.Add(-size) }
	if s.pending[side].Load() > 128<<10 || l.pending.Load() > 2<<20 || h.bytes.Load() > 256<<20 {
		drop()
		return Invalid
	}
	cost := 0
	if f.Type == Data && !s.asset {
		cost = len(f.Body)
	}
	a := h.account(l.account)
	a.budget.Submit(quota.Job{Ctx: l.ctx, Link: l.id, Stream: strconv.Itoa(int(f.Stream)) + "/" + strconv.Itoa(side), Size: cost, File: s.file, Send: l.deferredDelivery(f, side, send), Drop: drop, Commit: func(day string) {
		if cost > 0 {
			var up, down int64
			if side == 0 {
				up = int64(cost)
			} else {
				down = int64(cost)
			}
			h.record(l.account, day, up, down)
		}
	}})
	return nil
}

func (l *route) classify(s *flow, req Request) error {
	switch req.Kind {
	case "http", "ws":
		o, e := l.projection.Check(req)
		if e != nil {
			return e
		}
		s.file = o.Traffic == "file"
		if s.file && len(l.streams) >= 56 {
			files := 0
			for _, stream := range l.streams {
				if stream.file {
					files++
				}
			}
			if files >= 56 {
				return Invalid
			}
		}
	case "management":
		if !(req.Path == "/host" && req.Method == "PATCH" || req.Path == "/host/actions" && req.Method == "POST") {
			return Invalid
		}
	case "asset":
		if l.renderer != "host" || l.client != nil || req.Method != "GET" || !(req.Path == "/bundle" || strings.HasPrefix(req.Path, "/assets/")) {
			return Invalid
		}
		s.asset = true
		s.file = true
	default:
		return Invalid
	}

	return nil
}
