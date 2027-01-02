package relay

import (
	. "curio/remote/internal/wire"
	"github.com/google/uuid"
	"time"
)

// An exchange is scoped to these exact control sockets. There is no relay
// route, ticket, projection, quota check or data connection in this table.
type exchange struct {
	id, attempt, epoch string
	client, host       *node
	lan, accepted      bool
	timer              *time.Timer
	candidates         [2]Trickle
}

func (x *exchange) binding() M {
	return M{"link_id": x.id, "attempt_id": x.attempt, "host_epoch": x.epoch}
}

func (h *Hub) endExchange(x *exchange, reason string) {
	if h.exchanges[x.attempt] != x {
		return
	}
	delete(h.exchanges, x.attempt)
	x.timer.Stop()
	msg := x.binding()
	msg["reason"] = reason
	x.client.emit("p2p.close", msg)
	x.host.emit("p2p.close", msg)
}
func (h *Hub) cancelExchanges(n *node) {
	for _, x := range h.exchanges {
		if x.client == n || x.host == n {
			h.endExchange(x, "cancelled")
		}
	}
}
func (x *exchange) peer(n *node, v M) M {
	d := x.binding()
	d["machine_id"] = n.id
	d["target_machine_id"] = x.host.id
	d["login_id"] = n.session.LoginID
	d["peer_expires_at"] = n.session.ExpiresAt
	d["lan"] = x.lan
	d["version"] = v
	return d
}

func relayMode(d M) bool {
	modes, _ := d["modes"].([]any)
	return len(modes) == 1 && modes[0] == "relay"
}

func (h *Hub) coordinate(n *node, t string, d M) {
	id, attempt, epoch := S(d, "link_id"), S(d, "attempt_id"), S(d, "host_epoch")
	v := Map(d["version"])
	x := h.exchanges[attempt]
	if t == "p2p.prepare" {
		reject := func() {
			n.emit("p2p.close", M{"link_id": id, "attempt_id": attempt, "host_epoch": epoch, "reason": "rejected"})
		}
		if x != nil || uuid.Validate(attempt) != nil || uuid.Validate(id) != nil || uuid.Validate(epoch) != nil || !Installed(v) || !Supports(n.version, ICEFeature) || len(JSON(v)) > 1024 {
			reject()
			return
		}
		var target *node
		for _, p := range h.nodes {
			if p != n && p.session.AccountID == n.session.AccountID && p.id == S(d, "target_machine_id") && S(p.host, "host_epoch") == epoch && Map(p.host["policy"])["p2p"] == true && Supports(p.version, ICEFeature) && Supports(Map(p.host["version"]), ICEFeature) && N(Map(p.host["version"]), "api_protocol_major") == N(v, "api_protocol_major") {
				target = p
				break
			}
		}
		active := 0
		for _, other := range h.exchanges {
			if other.client == n || other.host == target {
				active++
				if other.id == id {
					reject()
					return
				}
			}
		}
		if target == nil || active >= 32 || !time.Now().Before(target.session.ExpiresAt) || !time.Now().Before(n.session.ExpiresAt) {
			reject()
			return
		}
		x = &exchange{id: id, attempt: attempt, epoch: epoch, host: target, client: n, lan: d["lan"] == true && Map(target.host["policy"])["lan"] == true}
		h.exchanges[attempt] = x
		x.timer = time.AfterFunc(30*time.Second, func() { h.mu.Lock(); defer h.mu.Unlock(); h.endExchange(x, "expired") })
		target.emit("p2p.offer", x.peer(n, v))
		return
	}
	if x == nil || x.id != id || x.epoch != epoch || n != x.client && n != x.host {
		return
	}
	if !time.Now().Before(x.client.session.ExpiresAt) || !time.Now().Before(x.host.session.ExpiresAt) {
		h.endExchange(x, "expired")
		return
	}
	switch t {
	case "p2p.accept":
		if n != x.host || x.accepted || !Installed(v) || len(JSON(v)) > 1024 {
			h.endExchange(x, "rejected")
			return
		}
		x.lan = x.lan && d["lan"] == true
		x.accepted = true
		x.client.emit(t, x.peer(n, v))
	case "candidate":
		if !x.accepted {
			h.endExchange(x, "rejected")
			return
		}
		side, dst := 0, x.host
		if n == x.host {
			side, dst = 1, x.client
		}
		b, err := x.candidates[side].Receive(d, x.lan)
		if err != nil {
			h.endExchange(x, "rejected")
			return
		}
		if b != nil {
			dst.emit(t, d)
		}
	case "p2p.close":
		reason := S(d, "reason")
		switch reason {
		case "selected", "cancelled", "expired", "exhausted", "rejected":
		default:
			reason = "cancelled"
		}
		h.endExchange(x, reason)
	}
}
