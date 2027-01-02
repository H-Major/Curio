package relay

import (
	"curio/remote/internal/site"
	. "curio/remote/internal/wire"
	"encoding/json"
	"github.com/google/uuid"
	"time"
)

type reportedPath struct {
	DirectState
	item site.OnlineItem
}

// Each report is owned by the authenticated socket, not by an ID in the
// payload. Only matching reports from both ends can appear in the console.
func (n *node) report(d M) {
	var rows []DirectState
	if json.Unmarshal(JSON(d["items"]), &rows) != nil || rows == nil || len(rows) > 128 {
		return
	}
	next := make(map[string]reportedPath, len(rows))
	now := time.Now()
	for _, r := range rows {
		if (r.Mode != "lan" && r.Mode != "p2p") || r.Epoch == 0 || uuid.Validate(r.Link) != nil || uuid.Validate(r.Peer) != nil || uuid.Validate(r.Host) != nil || r.Peer == n.session.LoginID {
			return
		}
		if _, ok := next[r.Link]; ok {
			return
		}
		item := n.paths[r.Link]
		if item.DirectState != r || now.Sub(n.reported) > 45*time.Second {
			item = reportedPath{r, site.OnlineItem{ID: ID(), Account: n.session.AccountID, Username: n.session.Username, Kind: r.Mode, Since: now}}
		}
		next[r.Link] = item
	}
	n.paths = next
	n.reported = now
}

func (h *Hub) directItems(out []site.OnlineItem, client *node, now time.Time) []site.OnlineItem {
	if now.Sub(client.reported) > 45*time.Second {
		return out
	}
	for id, forward := range client.paths {
		if forward.Incoming {
			continue
		}
		host := h.nodes[forward.Peer]
		if host == nil || host.session.AccountID != client.session.AccountID || now.Sub(host.reported) > 45*time.Second || S(host.host, "host_epoch") != forward.Host || Map(host.host["policy"])[forward.Mode] != true {
			continue
		}
		back, ok := host.paths[id]
		if !ok || !back.Incoming || back.Peer != client.session.LoginID || back.Mode != forward.Mode || back.Host != forward.Host || back.Epoch != forward.Epoch {
			continue
		}
		if route := h.links[id]; route != nil && route.client == client && route.admitted {
			continue
		}
		row := forward.item
		row.Source, row.Target = client.management.ID, host.management.ID
		out = append(out, row)
	}
	return out
}
