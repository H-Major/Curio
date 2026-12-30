package relay

import (
	"curio/remote/internal/site"
	"errors"
)

func (h *Hub) onlineItems() []site.OnlineItem {
	h.mu.Lock()
	defer h.mu.Unlock()
	out := []site.OnlineItem{}
	for _, n := range h.nodes {
		out = append(out, n.management)
	}
	for _, v := range h.views {
		out = append(out, v.management)
	}
	for _, l := range h.links {
		item := l.management
		if l.admitted {
			item.Kind = "active"
		} else if l.state == "waiting" {
			item.Kind = "waiting"
		} else {
			continue
		}
		out = append(out, item)
	}
	return out
}
func (h *Hub) disconnect(id string) error {
	h.mu.Lock()
	defer h.mu.Unlock()
	for _, l := range h.links {
		if l.management.ID == id && (l.admitted || l.state == "waiting") {
			l.close("disconnected")
			return nil
		}
	}
	return errors.New("connection ended")
}
