package node

import (
	"context"
	. "curio/remote/internal/wire"
	"errors"
	"github.com/quic-go/quic-go"
	"sync"
	"time"
)

// QUIC stream IDs are transport-local. A resumed exchange must be bound
// explicitly, including requests whose upload direction already finished.
type quicPipe struct {
	p       *path
	c       *quic.Conn
	control *quic.Stream
	mu      sync.Mutex
	streams map[uint32]*quic.Stream
	changed chan struct{}
}

func (p *path) transfer(c *quic.Conn, st *quic.Stream) {
	s := p.l.s
	const linkClosed quic.ApplicationErrorCode = 0x101
	defer func() {
		if p.l.ctx.Err() != nil {
			_ = c.CloseWithError(linkClosed, "")
			return
		}
		var appErr *quic.ApplicationError
		if errors.As(context.Cause(c.Context()), &appErr) && appErr.Remote && appErr.ErrorCode == linkClosed {
			s.mu.Lock()
			if p.l.committed == p.attempt {
				p.l.remove(false)
			}
			s.mu.Unlock()
		}
	}()
	_ = st.SetDeadline(time.Time{})
	pipe := &quicPipe{p: p, c: c, control: st, streams: map[uint32]*quic.Stream{}, changed: make(chan struct{})}
	s.mu.Lock()
	if !p.valid() {
		s.mu.Unlock()
		return
	}
	expires, _ := time.Parse(time.RFC3339, p.expires)
	p.rtt = c.ConnectionStats().SmoothedRTT.Milliseconds()
	p.attach(pipe.write)
	p.closeExchange("selected")
	p.selectReady()
	s.mu.Unlock()
	go pipe.controls()
	if p.l.incoming {
		go func() {
			for {
				stream, err := c.AcceptStream(p.ctx)
				if err != nil {
					return
				}
				go pipe.read(stream, 0)
			}
		}()
	}
	timer := time.NewTimer(time.Until(expires))
	defer timer.Stop()
	update := time.NewTicker(5 * time.Second)
	defer update.Stop()
	for {
		select {
		case <-update.C:
			s.mu.Lock()
			p.rtt = c.ConnectionStats().SmoothedRTT.Milliseconds()
			s.mu.Unlock()
		case <-p.ctx.Done():
			return
		case <-c.Context().Done():
			return
		case <-timer.C:
			return
		}
	}
}
func (q *quicPipe) controls() {
	for {
		f, err := Read(q.control)
		if err != nil || f.Type != Control || q.deliver(f) != nil {
			q.p.failed()
			return
		}
	}
}
func (q *quicPipe) deliver(f Frame) error {
	s := q.p.l.s
	s.mu.Lock()
	defer s.mu.Unlock()
	return q.p.receive(f)
}
func (q *quicPipe) add(id uint32, st *quic.Stream) bool {
	q.mu.Lock()
	defer q.mu.Unlock()
	if q.streams[id] != nil || len(q.streams) >= 64 || id%2 == 0 {
		return false
	}
	q.streams[id] = st
	close(q.changed)
	q.changed = make(chan struct{})
	return true
}
func (q *quicPipe) read(st *quic.Stream, id uint32) {
	p := q.p
	for {
		f, err := Read(st)
		if err != nil {
			return
		}
		if id == 0 {
			if f.Type == Control {
				e := Parse(f.Body)
				d := Map(e["data"])
				id = uint32(N(d, "stream_id"))
				p.l.s.mu.Lock()
				allowed := p.l.current == p && S(e, "type") == "stream.bind" && p.bound[id] && f.Link.String() == p.l.id && f.Epoch == p.epoch && S(d, "attempt_id") == p.attempt
				delete(p.bound, id)
				p.l.s.mu.Unlock()
				if !allowed || !q.add(id, st) {
					p.failed()
					return
				}
				continue
			}
			id = f.Stream
			if f.Type != Open || !q.add(id, st) {
				p.failed()
				return
			}
		}
		if f.Stream != id || f.Type == Control || q.deliver(f) != nil {
			p.failed()
			return
		}
	}
}
func (q *quicPipe) closeWriter(id uint32) {
	q.mu.Lock()
	st := q.streams[id]
	delete(q.streams, id)
	q.mu.Unlock()
	if st != nil {
		_ = st.Close()
	}
}

func (q *quicPipe) write(f Frame) error {
	if f.Type == 0 {
		q.closeWriter(f.Stream)
		return nil
	}
	id := f.Stream
	if f.Type == Control {
		msg := Parse(f.Body)
		if S(msg, "type") != "stream.bind" {
			_, err := q.control.Write(f.Encode())
			return err
		}
		id = uint32(N(Map(msg["data"]), "stream_id"))
	}
	var st *quic.Stream
	if (f.Type == Open || f.Type == Control) && !q.p.l.incoming {
		var err error
		st, err = q.c.OpenStreamSync(q.p.ctx)
		if err != nil || !q.add(id, st) {
			return Invalid
		}
		go q.read(st, id)
	} else {
		for st == nil {
			q.mu.Lock()
			st = q.streams[id]
			changed := q.changed
			q.mu.Unlock()
			if st == nil {
				if f.Type == Ack || f.Type == Reset {
					return nil
				}
				if !q.p.l.incoming {
					return Invalid
				}
				select {
				case <-changed:
				case <-q.p.ctx.Done():
					return Invalid
				case <-time.After(5 * time.Second):
					return Invalid
				}
			}
		}
	}
	if _, err := st.Write(f.Encode()); err != nil {
		return err
	}
	return nil
}
