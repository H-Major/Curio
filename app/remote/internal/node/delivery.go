package node

import (
	. "curio/remote/internal/wire"
)

func (s *session) fromHost(f Frame) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if l := s.links[f.Link.String()]; l != nil && f.Epoch == l.pathEpoch && l.registered {
		if l.out(f) != nil {
			l.offline()
		}
	}
}

func (l *link) out(f Frame) error {
	if l.ctx.Err() != nil || f.Stream%2 == 0 || l.incoming && f.Type == Open {
		return Invalid
	}
	p := l.current
	if !l.resumable {
		if p == nil {
			return Invalid
		}
		return p.enqueue(f)
	}
	if l.log.live[f.Stream] == nil && (f.Type == Ack || f.Type == Reset) {
		return nil
	}
	frozen := p == nil || l.pending != nil
	f, err := l.log.retain(f, !frozen && p.mode == "relay")
	if err != nil {
		return err
	}
	if frozen {
		if p != nil && l.pending != nil {
			if len(l.pending.queued) >= 4096 {
				return Invalid
			}
			l.pending.queued = append(l.pending.queued, f)
		}
		return nil
	}
	return p.enqueue(f)
}

func (l *link) deliver(f Frame) error {
	if !l.incoming && f.Stream == 1 {
		if l.mux == nil {
			return Invalid
		}
		return l.mux.Dispatch(f)
	}
	return l.s.a.send(f)
}

func (p *path) receive(f Frame) error {
	l := p.l
	if f.Link.String() != l.id || !p.valid() {
		return Invalid
	}
	if f.Type == Control {
		return p.onControl(f)
	}
	if f.Epoch != p.epoch || f.Stream%2 != 1 || !l.incoming && f.Type == Open {
		return Invalid
	}
	if l.current != p {
		if !l.incoming || l.pathEpoch != 0 || p.epoch != 1 || f.Stream != 1 || f.Type != Open || f.Seq != 1 || S(Parse(f.Body), "kind") != "workspace" {
			return Invalid
		}
		l.bind(p)
		if p.register() != nil {
			return Invalid
		}
		l.state = "ready"
		l.notify()
	}
	if !l.registered {
		return Invalid
	}
	if !l.resumable {
		return l.deliver(f)
	}
	// Once frozen the old path can only contribute through replay. The
	// snapshot is immutable until commit or explicit abort.
	if l.pending != nil {
		if len(l.pending.held) >= 256 {
			return Invalid
		}
		l.pending.held = append(l.pending.held, f)
		return nil
	}
	j := &l.log
	if j.live[f.Stream] == nil {
		if f.Type == Ack {
			return nil
		}
		if j.terminal(f.Stream) {
			if r, ok := j.ended[f.Stream]; ok && f.Seq <= r.Ack {
				return p.enqueue(r.Frame(f.Link, p.epoch))
			}
			return Invalid
		}
	}
	x, e := j.stream(f)
	if e != nil {
		return e
	}
	if f.Type == Ack {
		r := Receipt{Stream: f.Stream, Ack: f.Confirmed(), Credit: f.Credit()}
		if r.Ack < x.acked || r.Credit < x.credit {
			return nil
		}
		if !x.valid(r) {
			return Invalid
		}
		j.confirm(x, r)
		ended := j.finish(x)
		if ended && p.mode != "relay" {
			p.enqueue(Frame{Stream: f.Stream})
		}
		return l.deliver(f)
	}
	if f.Seq <= x.rx.Ack {
		return p.enqueue(x.rx.Frame(f.Link, p.epoch))
	}
	if f.Seq != x.rx.Ack+1 || x.rx.Fin && f.Type != Reset || x.rx.Reset || f.Type == Open && f.Seq != 1 {
		return Invalid
	}
	if e = l.deliver(f); e != nil {
		return e
	}
	x.rx.Ack = f.Seq
	x.rx.Fin = f.Type == Fin
	x.rx.Reset = f.Type == Reset
	ended := j.finish(x)
	if err := p.enqueue(x.rx.Frame(f.Link, p.epoch)); err != nil {
		return err
	}
	if ended && p.mode != "relay" {
		return p.enqueue(Frame{Stream: f.Stream})
	}
	return nil
}
