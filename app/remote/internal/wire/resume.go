package wire

import (
	"encoding/binary"
	"encoding/json"
	"github.com/google/uuid"
)

type Receipt struct {
	Stream uint32 `json:"stream_id"`
	Ack    uint64 `json:"ack_seq"`
	Credit uint64 `json:"credit_end"`
	Fin    bool   `json:"fin,omitempty"`
	Reset  bool   `json:"reset,omitempty"`
}

func (r Receipt) Frame(link uuid.UUID, epoch uint32) Frame {
	b := make([]byte, 16)
	binary.BigEndian.PutUint64(b, r.Ack)
	binary.BigEndian.PutUint64(b[8:], r.Credit)
	return Frame{Type: Ack, Link: link, Epoch: epoch, Stream: r.Stream, Body: b}
}

func Receipts(d M) (map[uint32]Receipt, error) {
	var items []Receipt
	if json.Unmarshal(JSON(d["receipts"]), &items) != nil || items == nil || len(items) > 64 {
		return nil, Invalid
	}
	out := map[uint32]Receipt{}
	for _, r := range items {
		if r.Stream%2 == 0 || out[r.Stream].Stream != 0 || r.Fin && r.Reset || (r.Fin || r.Reset) && r.Ack == 0 {
			return nil, Invalid
		}
		out[r.Stream] = r
	}
	return out, nil
}

// DirectState is an ephemeral status report, never a grant or usage record.
type DirectState struct {
	Link     string `json:"link_id"`
	Peer     string `json:"peer_login_id"`
	Host     string `json:"host_epoch"`
	Epoch    uint32 `json:"path_epoch"`
	Mode     string `json:"mode"`
	Incoming bool   `json:"incoming"`
}
