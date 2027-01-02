package wire

import (
	"bytes"
	"context"
	"encoding/json"
	"github.com/google/uuid"
	"io"
	"sync"
	"sync/atomic"
	"time"
)

type Sender func(Frame) error

// Mux demultiplexes one link. Unrelated streams must never block its reader.
type Mux struct {
	epoch   atomic.Uint32
	mu      sync.Mutex
	link    uuid.UUID
	send    Sender
	streams map[uint32]*Stream
	next    uint32
	ctx     context.Context
	cancel  context.CancelFunc
}
type Stream struct {
	mux                              *Mux
	id                               uint32
	ctx                              context.Context
	cancel                           context.CancelFunc
	recv                             chan Frame
	credit                           chan uint64
	next, received, tx, limit, total uint64
}

func NewMux(parent context.Context, id string, send Sender) *Mux {
	ctx, cancel := context.WithCancel(parent)
	m := &Mux{link: uuid.MustParse(id), send: send, streams: map[uint32]*Stream{}, next: 1, ctx: ctx, cancel: cancel}
	m.epoch.Store(1)
	return m
}
func (m *Mux) Advance(epoch uint32) bool { return epoch > 1 && m.epoch.CompareAndSwap(epoch-1, epoch) }
func (m *Mux) Close()                    { m.cancel() }
func (m *Mux) Dispatch(f Frame) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if f.Link != m.link || f.Epoch != m.epoch.Load() {
		return Invalid
	}
	s := m.streams[f.Stream]
	if s == nil {
		return nil
	}
	switch f.Type {
	case Ack:
		select {
		case s.credit <- f.Credit():
		default:
			select {
			case <-s.credit:
			default:
			}
			s.credit <- f.Credit()
		}
	case Reset:
		s.cancel()
	default:
		if f.Seq != s.next {
			return Invalid
		}
		s.next++
		select {
		case s.recv <- f:
		default:
			s.cancel()
			return Invalid
		}
	}
	return nil
}
func (m *Mux) Start(parent context.Context, r Request) (*Stream, error) {
	m.mu.Lock()
	if len(m.streams) >= 64 || m.next >= 0xfffffffd || m.ctx.Err() != nil {
		m.mu.Unlock()
		return nil, Invalid
	}
	ctx, cancel := context.WithCancel(parent)
	s := &Stream{mux: m, id: m.next, ctx: ctx, cancel: cancel, recv: make(chan Frame, 128), credit: make(chan uint64, 1), next: 1, limit: Chunk}
	m.next += 2
	m.streams[s.id] = s
	m.mu.Unlock()
	if e := s.Send(Open, 0, JSON(r)); e != nil {
		s.End()
		return nil, e
	}
	return s, nil
}
func (s *Stream) End() {
	s.cancel()
	s.mux.mu.Lock()
	delete(s.mux.streams, s.id)
	s.mux.mu.Unlock()
}
func (s *Stream) Send(kind, flags byte, b []byte) error {
	if len(b) > 65536 {
		return Invalid
	}
	if kind == Data {
		for s.total+uint64(len(b)) > s.limit {
			select {
			case limit := <-s.credit:
				s.limit = max(s.limit, limit)
			case <-s.ctx.Done():
				return io.EOF
			case <-s.mux.ctx.Done():
				return io.EOF
			}
		}
		s.total += uint64(len(b))
	}
	s.tx++
	return s.mux.send(Frame{kind, flags, s.mux.link, s.mux.epoch.Load(), s.id, s.tx, b})
}
func (s *Stream) Upload(src io.Reader) error {
	for {
		b := make([]byte, Chunk)
		n, e := src.Read(b)
		if n > 0 {
			if err := s.Send(Data, 0, b[:n]); err != nil {
				return err
			}
		}
		if e == io.EOF {
			return s.Send(Fin, 0, nil)
		}
		if e != nil {
			return e
		}
	}
}
func (s *Stream) Receive() (Frame, error) {
	select {
	case f := <-s.recv:
		return f, nil
	case <-s.ctx.Done():
		return Frame{}, io.EOF
	case <-s.mux.ctx.Done():
		return Frame{}, io.EOF
	}
}
func (s *Stream) Consume(f Frame) error {
	if f.Type == Data {
		s.received += uint64(len(f.Body))
	}
	return s.mux.send(f.Receipt(s.received))
}
func (s *Stream) Response() (int, map[string]string, error) {
	f, e := s.Receive()
	if e != nil || f.Type != Headers {
		return 0, nil, Invalid
	}
	var h struct {
		Status  int
		Headers map[string]string
	}
	if json.Unmarshal(f.Body, &h) != nil || h.Status < 100 || h.Status > 599 {
		return 0, nil, Invalid
	}
	return h.Status, h.Headers, nil
}
func (m *Mux) Workspace() (M, error) {
	ctx, cancel := context.WithTimeout(m.ctx, 30*time.Second)
	defer cancel()
	s, e := m.Start(ctx, Request{Kind: "workspace"})
	if e != nil {
		return nil, e
	}
	defer s.End()
	if e = s.Send(Fin, 0, nil); e != nil {
		return nil, e
	}
	status, _, e := s.Response()
	if e != nil || status != 200 {
		return nil, Invalid
	}
	var buf bytes.Buffer
	for {
		f, e := s.Receive()
		if e != nil {
			return nil, e
		}
		if f.Type == Fin {
			_ = s.Consume(f)
			break
		}
		if f.Type != Data || buf.Len()+len(f.Body) > 1<<20 {
			return nil, Invalid
		}
		buf.Write(f.Body)
		if e = s.Consume(f); e != nil {
			return nil, e
		}
	}
	d := Parse(buf.Bytes())
	if S(d, "library_id") == "" {
		return nil, Invalid
	}
	return d, nil
}
