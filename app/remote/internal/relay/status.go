package relay

import (
	. "curio/remote/internal/wire"
	"github.com/google/uuid"
	"time"
)

// When a commit and the candidate socket disappear together, either peer
// may have already retired the old transport. Only forward the binding and
// the host's decision, never stream receipts, candidates or business bytes.
func (h *Hub) status(n *node, d M) {
	peer := h.nodes[S(d, "peer_login_id")]
	if peer == nil || peer == n || peer.session.AccountID != n.session.AccountID ||
		peer.id != S(d, "peer_machine_id") || !Supports(n.version, ResumeFeature) || !Supports(peer.version, ResumeFeature) ||
		!time.Now().Before(peer.session.ExpiresAt) || !time.Now().Before(n.session.ExpiresAt) {
		return
	}
	for _, key := range []string{"attempt_id", "link_id", "host_epoch"} {
		if uuid.Validate(S(d, key)) != nil {
			return
		}
	}
	host := peer
	if d["reply"] == true {
		host = n
	}
	if S(host.host, "host_epoch") != S(d, "host_epoch") || host.id != S(d, "target_machine_id") {
		return
	}
	epoch := N(d, "path_epoch")
	if epoch < 2 || uint64(epoch) > 0xffffffff {
		return
	}
	out := M{"attempt_id": d["attempt_id"], "link_id": d["link_id"], "host_epoch": d["host_epoch"], "target_machine_id": host.id, "path_epoch": epoch, "peer_machine_id": n.id, "peer_login_id": n.session.LoginID}
	if host == n {
		if uuid.Validate(S(d, "committed_attempt_id")) != nil {
			return
		}
		out["reply"] = true
		out["committed_epoch"] = N(d, "committed_epoch")
		out["committed_attempt_id"] = d["committed_attempt_id"]
		out["preparing"] = d["preparing"] == true
	}
	peer.emit("switch.status", out)
}
