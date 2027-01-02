package relay

import (
	. "curio/remote/internal/wire"
	"time"
)

// usageLocked is called only with Hub.mu held. Site.Usage reads the same
// counters as the CLI. Calling the HTTP summary here would re-enter OnUsage.
func (h *Hub) usageLocked(id string) M {
	u, e := h.s.Usage(id)
	if e != nil {
		return nil
	}
	active, waiting := h.count(id)
	return u.Summary(active, waiting, time.Now().UnixMilli())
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
func usageThreshold(used, limit int64) int {
	if limit == 0 {
		return 0
	}
	if used >= limit {
		return 100
	}
	if used >= limit-limit/5 {
		return 80
	}
	return 0
}

func (h *Hub) record(id, day string, up, down int64) {
	if h.s.Charge(id, day, up, down) != nil {
		return
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	a := h.accounts[id]
	if a == nil {
		return
	}
	u, e := h.s.Usage(id)
	if e != nil {
		return
	}
	threshold := [2]int{usageThreshold(u.Today, u.DailyBytes), usageThreshold(u.Used, u.MonthlyBytes)}
	if a.day != u.Day || threshold != a.threshold {
		a.day = u.Day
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
