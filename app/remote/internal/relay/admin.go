package relay

import (
	"curio/remote/internal/site"
	"errors"
	"time"
)

func (h *Hub) onlineItems() []site.OnlineItem {
	h.mu.Lock()
	defer h.mu.Unlock()
	out := []site.OnlineItem{}
	now := time.Now()
	for _, n := range h.nodes {
		item := n.management
		item.Username = n.session.Username
		out = append(out, item)
		out = h.directItems(out, n, now)
	}
	for _, v := range h.views {
		item := v.management
		item.Username = v.session.Username
		out = append(out, item)
	}
	for _, l := range h.links {
		item := l.management
		item.Username = l.source.Username
		item.Target = l.host.management.ID
		if l.client != nil {
			item.Source = l.client.management.ID
		} else if v := h.views[l.source.LoginID+l.view]; v != nil {
			item.Source = v.management.ID
		}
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
