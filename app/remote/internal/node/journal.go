package node

import (
	. "curio/remote/internal/wire"
	"slices"
)

// The journal belongs to the authenticated link. Only the network epoch
// changes on replay. Access is serialized by session.mu.
type journal struct {
	live  map[uint32]*exchange
	ended map[uint32]Receipt
	last  uint32
	bytes int
	saved uint64
}

type exchange struct {
	rx                       Receipt
	tx, acked, credit, total uint64
	fin, reset               bool
	open                     []byte
	frames                   []retained
	bytes                    int
}
type retained struct {
	frame   Frame
	relayed bool
}

func (j *journal) stream(f Frame) (*exchange, error) {
	if j.live == nil {
		j.live = map[uint32]*exchange{}
		j.ended = map[uint32]Receipt{}
	}
	x := j.live[f.Stream]
	if x == nil && f.Type == Open && f.Stream%2 == 1 && f.Seq == 1 && !j.terminal(f.Stream) && len(j.live) < 64 {
		x = &exchange{rx: Receipt{Stream: f.Stream}, open: f.Body}
		j.live[f.Stream] = x
		j.last = max(j.last, f.Stream)
	}
	if x == nil {
		return nil, Invalid
	}
	return x, nil
}
func (j *journal) terminal(id uint32) bool {
	return j.ended[id].Stream != 0 || j.last > 2048 && id <= j.last-2048
}
func (j *journal) finish(x *exchange) bool {
	if !x.rx.Reset && !(x.acked == x.tx && (x.reset || x.fin && x.rx.Fin)) {
		return false
	}
	j.bytes -= x.bytes
	j.ended[x.rx.Stream] = x.rx
	delete(j.live, x.rx.Stream)
	if len(j.ended) > 1024 {
		for id := range j.ended {
			if id+2048 <= j.last {
				delete(j.ended, id)
			}
		}
	}
	return true
}
func (j *journal) retain(f Frame, relay bool) (Frame, error) {
	x, err := j.stream(f)
	if err != nil {
		return Frame{}, err
	}
	if f.Type == Ack {
		if f.Confirmed() > x.rx.Ack {
			return Frame{}, Invalid
		}
		x.rx.Credit = max(x.rx.Credit, f.Credit())
		return x.rx.Frame(f.Link, f.Epoch), nil
	}
	size := len(f.Body) + 40
	if f.Seq != x.tx+1 || x.reset || x.fin && f.Type != Reset || x.bytes+size > 128<<10 || j.bytes+size > 4<<20 {
		return Frame{}, Invalid
	}
	x.tx = f.Seq
	x.fin = f.Type == Fin
	x.reset = f.Type == Reset
	if f.Type == Data {
		x.total += uint64(len(f.Body))
	}
	x.frames = append(x.frames, retained{f, relay})
	x.bytes += size
	j.bytes += size
	return f, nil
}

func (x *exchange) valid(r Receipt) bool {
	if r.Ack < x.acked || r.Ack > x.tx || r.Credit < x.credit || r.Credit > x.total+128<<10 {
		return false
	}
	if r.Fin && (!x.fin || r.Ack != x.tx) || r.Reset && (!x.reset || r.Ack != x.tx) {
		return false
	}
	return true
}
func (j *journal) confirm(x *exchange, r Receipt) {
	x.acked, x.credit = r.Ack, r.Credit
	for len(x.frames) > 0 && x.frames[0].frame.Seq <= r.Ack {
		a := x.frames[0]
		if !a.relayed && a.frame.Type == Data {
			j.saved += uint64(len(a.frame.Body))
		}
		size := len(a.frame.Body) + 40
		x.bytes -= size
		j.bytes -= size
		x.frames[0] = retained{}
		x.frames = x.frames[1:]
	}
}

// At most 64 live streams. Include recent terminal receipts so a lost
// last ACK cannot reopen a completed HTTP request on the other side.
func (j *journal) snapshot(wanted map[uint32]Receipt) ([]Receipt, error) {
	out := []Receipt{}
	for _, x := range j.live {
		out = append(out, x.rx)
	}
	if wanted != nil {
		for id := range wanted {
			if j.live[id] != nil {
				continue
			}
			if r, ok := j.ended[id]; ok {
				out = append(out, r)
			} else if !j.terminal(id) && wanted[id].Ack == 0 {
				// The host retains every accepted OPEN in the replay window.
				out = append(out, Receipt{Stream: id})
			} else {
				return nil, Invalid
			}
		}
	} else {
		ids := make([]uint32, 0, len(j.ended))
		for id := range j.ended {
			ids = append(ids, id)
		}
		slices.Sort(ids)
		for i := len(ids) - 1; i >= 0 && len(out) < 64; i-- {
			out = append(out, j.ended[ids[i]])
		}
	}
	if len(out) > 64 {
		return nil, Invalid
	}
	return out, nil
}
func (j *journal) validate(remote map[uint32]Receipt) error {
	for id, x := range j.live {
		r, ok := remote[id]
		if !ok || !x.valid(r) || r.Ack == 0 && x.tx != 0 && (len(x.frames) == 0 || x.frames[0].frame.Seq != 1) {
			return Invalid
		}
	}
	return nil
}
