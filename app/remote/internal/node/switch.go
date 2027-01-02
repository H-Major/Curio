package node

import (
	. "curio/remote/internal/wire"
	"github.com/google/uuid"
	"time"
)

// ipc.path is a pipe barrier. Frames written by Python before prepare's
// response have entered the link journal before we take the snapshot.
func (p *path) localPath(phase string) error {
	l, s := p.l, p.l.s
	d := p.registerData()
	d["phase"] = phase
	d["from_epoch"] = p.epoch - 1
	s.mu.Unlock()
	reply, e := s.a.call("ipc.path", d)
	s.mu.Lock()
	if e != nil || l.ctx.Err() != nil {
		return Invalid
	}
	expected := l.pathEpoch
	if phase == "commit" || phase == "activate" {
		expected = p.epoch
	}
	if N(reply, "path_epoch") != int(expected) {
		return Invalid
	}
	return nil
}
func (p *path) begin() {
	l, s := p.l, p.l.s
	s.mu.Lock()
	defer s.mu.Unlock()
	if !p.valid() || l.pending != p {
		return
	}
	if p.localPath("prepare") != nil || l.pending != p || !p.valid() {
		p.stop(true)
		return
	}
	p.phase = "prepared"
	receipts, e := l.log.snapshot(nil)
	if e != nil || p.control("resume", M{"machine_id": s.cfg["machine_id"], "target_machine_id": l.machine, "version": s.cfg["version"], "projection_id": Local.ID}) != nil || p.control("switch.prepare", M{"receipts": receipts}) != nil {
		p.stop(true)
	}
}
func (p *path) onControl(f Frame) error {
	l := p.l
	msg := Parse(f.Body)
	d := Map(msg["data"])
	t := S(msg, "type")
	if d == nil {
		return Invalid
	}
	if t == "flow.wait" || t == "flow.resume" {
		if p.mode != "relay" || f.Epoch != p.epoch {
			return Invalid
		}
		if l.current != p || l.pending != nil {
			return nil
		}
		d["link_id"] = l.id
		d["path_epoch"] = p.epoch
		return l.s.a.control(Event(t, d))
	}
	if t == "direct.stats" && !l.registered {
		return nil
	}
	if !p.resume || !l.resumable || !l.registered || S(d, "link_id") != l.id || S(d, "host_epoch") != l.epoch || S(d, "attempt_id") != p.attempt || N(d, "path_epoch") != int(f.Epoch) {
		return Invalid
	}
	if t == "resume" && l.incoming {
		if l.pending != nil || f.Epoch != l.pathEpoch+1 || f.Epoch == 0 || p == l.current || S(d, "projection_id") != Local.ID || S(d, "machine_id") != l.peerMachine || S(d, "target_machine_id") != l.machine || !Supports(Map(d["version"]), ResumeFeature) {
			return Invalid
		}
		p.epoch = f.Epoch
		l.pending = p
		p.phase = "preparing"
		p.check = time.Now()
		if p.localPath("prepare") != nil || l.pending != p || !p.valid() {
			return Invalid
		}
		p.phase = "prepared"
		return nil
	}
	if f.Epoch != p.epoch {
		return Invalid
	}
	if t == "direct.stats" {
		if l.current != p || p.mode == "relay" {
			return Invalid
		}
		total := N(d, "tx_bytes")
		if total >= 0 && uint64(total) >= l.peerSaved {
			l.peerSaved = uint64(total)
			l.statsAt = time.Now()
			l.notify()
		}
		return nil
	}
	if l.incoming && t == "switch.status" {
		return p.control(t, M{"committed_epoch": l.pathEpoch, "committed_attempt_id": l.committed, "preparing": l.pending == p})
	}
	if l.current == p && l.committed == p.attempt {
		if l.incoming && (t == "switch.commit" || t == "switch.abort") {
			return p.control("switch.committed", nil)
		}
		if !l.incoming && (t == "switch.committed" || t == "switch.status") {
			return nil
		}
		return Invalid
	}
	if l.pending != p {
		return Invalid
	}
	switch t {
	case "switch.prepare", "switch.ready":
		if l.incoming != (t == "switch.prepare") || p.phase != "prepared" {
			return Invalid
		}
		remote, e := Receipts(d)
		if e != nil || l.log.validate(remote) != nil {
			return Invalid
		}
		p.remote = remote
		p.phase = "ready"
		if l.incoming {
			receipts, e := l.log.snapshot(remote)
			if e != nil {
				return e
			}
			return p.control("switch.ready", M{"receipts": receipts})
		}
		if p.mode == "relay" {
			count := 0
			for id, x := range l.log.live {
				r := remote[id]
				if r.Ack == 0 || r.Reset || x.rx.Reset || r.Fin && x.rx.Fin {
					continue
				}
				if p.control("resume.stream", M{"stream_id": id, "open": Parse(x.open)}) != nil {
					return Invalid
				}
				count++
			}
			return p.control("resume.end", M{"count": count})
		}
		return p.commitRequest()
	case "resume.bound":
		if l.incoming || p.mode != "relay" || p.phase != "ready" {
			return Invalid
		}
		return p.commitRequest()
	case "switch.commit":
		if !l.incoming || p.phase != "ready" {
			return Invalid
		}
		return p.commit()
	case "switch.committed":
		if l.incoming || p.phase != "committing" {
			return Invalid
		}
		return p.commit()
	case "switch.status":
		if l.incoming || p.phase != "committing" {
			return Invalid
		}
		if N(d, "committed_epoch") == int(p.epoch) && S(d, "committed_attempt_id") == p.attempt {
			return p.commit()
		}
		if N(d, "committed_epoch") == int(l.pathEpoch) && d["preparing"] == true {
			return p.commitRequest()
		}
		return Invalid
	case "switch.abort":
		if !l.incoming || p.phase == "committing" {
			return Invalid
		}
		p.stop(true)
		return nil
	}
	return Invalid
}
func (p *path) commitRequest() error {
	p.phase = "committing"
	p.check = time.Now()
	return p.control("switch.commit", nil)
}
func (p *path) commit() error {
	l := p.l
	if !p.valid() || p.epoch != l.pathEpoch+1 || p.remote == nil {
		return Invalid
	}
	p.phase = "applying"
	if p.localPath("commit") != nil || !p.valid() || l.pending != p {
		l.offline()
		return Invalid
	}
	if l.mux != nil && !l.mux.Advance(p.epoch) {
		l.offline()
		return Invalid
	}
	old := l.current
	l.pending = nil
	l.bind(p)
	p.phase = "committed"
	if old != nil {
		old.stop(true)
	}
	if l.incoming && p.control("switch.committed", nil) != nil {
		return Invalid
	}
	if err := p.replay(); err != nil {
		l.offline()
		return err
	}
	p.held, p.queued, p.remote = nil, nil, nil
	if p.localPath("activate") != nil {
		l.offline()
		return Invalid
	}
	l.notify()
	return nil
}
func (p *path) replay() error {
	l := p.l
	p.bound = map[uint32]bool{}
	linkID := uuid.MustParse(l.id)
	for id, x := range l.log.live {
		r := p.remote[id]
		l.log.confirm(x, r)
		if err := l.deliver(r.Frame(linkID, p.epoch)); err != nil {
			return err
		}
		if l.log.finish(x) {
			continue
		}
		if p.mode != "relay" {
			if l.incoming {
				p.bound[id] = true
			} else if r.Ack > 0 {
				if err := p.control("stream.bind", M{"stream_id": id}); err != nil {
					return err
				}
			}
		}
		for i := range x.frames {
			item := &x.frames[i]
			if p.mode == "relay" {
				item.relayed = true
			}
			if err := p.enqueue(item.frame); err != nil {
				return err
			}
		}
	}
	return nil
}
func (l *link) lostCandidate(p *path) {
	// A lost commit may already have taken effect. Never guess the old
	// epoch or replay an operation after losing its authenticated channel.
	if p.phase == "committing" || p.phase == "applying" {
		if l.disconnected.IsZero() {
			l.disconnected = time.Now()
		}
		p.askHost()
		return
	}
	p.phase = "aborting"
	go func() {
		l.s.mu.Lock()
		defer l.s.mu.Unlock()
		if l.ctx.Err() != nil || l.pending != p {
			return
		}
		if p.localPath("abort") != nil {
			l.offline()
			return
		}
		l.pending = nil
		if l.current != nil {
			l.disconnected = time.Time{}
			old := l.current
			for _, f := range p.held {
				if old.receive(f) != nil {
					old.stop(true)
					break
				}
			}
			for _, f := range p.queued {
				if old.mode == "relay" && f.Type == Data {
					if x := l.log.live[f.Stream]; x != nil {
						for i := range x.frames {
							if x.frames[i].frame.Seq == f.Seq {
								x.frames[i].relayed = true
								break
							}
						}
					}
				}
				if old.enqueue(f) != nil {
					old.stop(true)
					break
				}
			}
		}
		l.exhausted()
	}()
}
func (p *path) checkSwitch(now time.Time) {
	if p.ctx.Err() != nil {
		if now.Sub(p.check) > 2*time.Second {
			p.askHost()
		}
		return
	}
	if p.phase == "committing" && now.Sub(p.check) > 2*time.Second {
		_ = p.control("switch.status", nil)
		p.check = now
	}
	if p.phase != "committing" && p.phase != "applying" && now.Sub(p.check) > 8*time.Second {
		if !p.l.incoming {
			_ = p.control("switch.abort", nil)
		}
		p.stop(true)
	}
	if now.Sub(p.started) > 30*time.Second && p.phase == "committing" {
		p.stop(true)
	}
}

// If the data socket is gone, ask the same logged-in host over the
// authenticated control channel. A reply alone never enables data transfer.
func (p *path) askHost() {
	l := p.l
	if !l.s.synced || l.incoming || p.phase != "committing" {
		return
	}
	d := p.signal()
	d["target_machine_id"] = l.machine
	d["peer_login_id"] = l.peer
	d["peer_machine_id"] = l.peerMachine
	p.check = time.Now()
	go l.s.signal("switch.status", d)
}

func (l *link) status(d M) {
	if !l.registered || !l.resumable || S(d, "host_epoch") != l.epoch || S(d, "target_machine_id") != l.machine || S(d, "peer_login_id") != l.peer || S(d, "peer_machine_id") != l.peerMachine || l.s.revoked[l.peer] != nil {
		return
	}
	if l.incoming {
		if d["reply"] == true {
			return
		}
		reply := Copy(d)
		reply["reply"] = true
		reply["committed_epoch"] = l.pathEpoch
		reply["committed_attempt_id"] = l.committed
		reply["preparing"] = l.pending != nil
		go l.s.signal("switch.status", reply)
		return
	}
	p := l.pending
	if p == nil || p.ctx.Err() == nil || p.phase != "committing" || d["reply"] != true || S(d, "attempt_id") != p.attempt || N(d, "path_epoch") != int(p.epoch) || d["preparing"] != false {
		return
	}
	epoch, id := N(d, "committed_epoch"), S(d, "committed_attempt_id")
	if epoch == int(l.pathEpoch) && id == l.committed {
		p.phase = "aborting"
		l.lostCandidate(p)
		return
	}
	if epoch != int(p.epoch) || id != p.attempt {
		return
	}
	// The host advanced; synchronize the local grant but leave all business
	// frames in the journal until a fresh transport authenticates and resumes.
	p.phase = "applying"
	go func() {
		l.s.mu.Lock()
		defer l.s.mu.Unlock()
		if l.pending != p || l.ctx.Err() != nil {
			return
		}
		if p.localPath("commit") != nil || l.mux == nil || !l.mux.Advance(p.epoch) {
			l.offline()
			return
		}
		old := l.current
		l.current = nil
		l.committed, l.pathEpoch, l.mode = p.attempt, p.epoch, p.mode
		if old != nil {
			old.stop(true)
		}
		if p.localPath("activate") != nil {
			l.offline()
			return
		}
		l.pending = nil
		l.connect(nil, true)
	}()
}
