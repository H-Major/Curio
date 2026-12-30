package relay

import (
	. "curio/remote/internal/wire"
	"time"
)

// usageLocked is called only with Hub.mu held. Site.Usage reads the same
// counters as the CLI. Calling the HTTP summary here would re-enter OnUsage.
func (h *Hub) usageLocked(id string) M {
	p, e := h.s.Plan(id)
	if e != nil {
		return nil
	}
	month, up, down, e := h.s.Usage(id)
	if e != nil {
		return nil
	}
	active, waiting := h.count(id)
	return M{"month": month, "used_bytes": up + down, "monthly_bytes": p.MonthlyBytes, "active": active, "waiting": waiting, "slots": p.Slots, "overage": up+down >= p.MonthlyBytes, "revision": time.Now().UnixMilli()}
}
func (h *Hub) notifyUsage(id string) {
	u := h.usageLocked(id)
	if u == nil {
		return
	}
	for _, v := range h.views {
		if v.session.AccountID == id {
			v.emit("usage.changed", u)
		}
	}
	for _, n := range h.nodes {
		if n.session.AccountID == id {
			n.emit("usage.changed", M{"usage": u})
		}
	}
}
func (h *Hub) record(id, month string, up, down int64) {
	if h.s.Charge(id, month, up, down) != nil {
		return
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	a := h.accounts[id]
	if a == nil {
		return
	}
	p, e := h.s.Plan(id)
	if e != nil {
		return
	}
	m, x, y, e := h.s.Usage(id)
	if e != nil {
		return
	}
	threshold := 0
	if x+y >= p.MonthlyBytes {
		threshold = 100
	} else if x+y >= p.MonthlyBytes-p.MonthlyBytes/5 {
		threshold = 80
	}
	if a.month != m || threshold != a.threshold {
		a.month = m
		a.threshold = threshold
		if a.flush != nil {
			a.flush.Stop()
			a.flush = nil
		}
		h.notifyUsage(id)
	} else if a.flush == nil {
		a.flush = time.AfterFunc(5*time.Second, func() {
			h.mu.Lock()
			defer h.mu.Unlock()
			if h.accounts[id] == a {
				a.flush = nil
				h.notifyUsage(id)
			}
		})
	}
}
