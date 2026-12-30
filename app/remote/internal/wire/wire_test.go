package wire

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"github.com/google/uuid"
	"os"
	"testing"
)

func TestShared(t *testing.T) {
	var cases []struct {
		Valid bool
		Value M
	}
	b, e := os.ReadFile("../../protocol/versions.json")
	if e != nil || json.Unmarshal(b, &cases) != nil {
		t.Fatal("versions")
	}
	for _, c := range cases {
		if Compatible(c.Value) != c.Valid {
			t.Error(c)
		}
	}
	var frames []struct {
		Type, Flags  byte
		Link         string `json:"link_id"`
		Epoch        uint32 `json:"path_epoch"`
		Stream       uint32 `json:"stream_id"`
		Seq          uint64
		Payload, Hex string
	}
	b, e = os.ReadFile("../../protocol/frames.json")
	if e != nil || json.Unmarshal(b, &frames) != nil {
		t.Fatal("frames")
	}
	for _, c := range frames {
		body, _ := hex.DecodeString(c.Payload)
		f := Frame{c.Type, c.Flags, uuid.MustParse(c.Link), c.Epoch, c.Stream, c.Seq, body}
		raw := f.Encode()
		if hex.EncodeToString(raw) != c.Hex {
			t.Fatal(c.Hex)
		}
		g, e := Read(bytes.NewReader(raw))
		if e != nil || !bytes.Equal(raw, g.Encode()) {
			t.Fatal(e)
		}
		for _, idx := range []int{0, 4, 6} {
			bad := bytes.Clone(raw)
			bad[idx] = 0xff
			if _, e := Decode(bad); e == nil {
				t.Fatal("invalid accepted")
			}
		}
	}
}
func TestProjection(t *testing.T) {
	b := []byte(`{"format":1,"api_protocol_major":2,"operations":[{"method":"GET","template":"/branches/{id}/outline","params":{"id":{"type":"uuid"}}}]}`)
	p, e := Load(b, Fingerprint(b), 2)
	if e != nil {
		t.Fatal(e)
	}
	path := "/api/v1/branches/" + ID() + "/outline"
	if p.Match("GET", path) == nil || Local.Match("GET", path) != nil || Local.Match("GET", "/api/v1/projects") == nil || Local.Match("WS", "/api/v1/ws") == nil {
		t.Fatal("binding")
	}
	if _, e := Load(b, Local.ID, 2); e == nil {
		t.Fatal("fingerprint")
	}
	b = bytes.Replace(b, []byte("/branches/{id}/outline"), []byte("/admin/client-update"), 1)
	if _, e := Load(b, Fingerprint(b), 2); e == nil {
		t.Fatal("local")
	}
}
