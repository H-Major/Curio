package wire

import (
	"bytes"
	"encoding/json"
	"net/netip"
	"regexp"
	"slices"
)

const ICEFeature = "p2p_ice_v1"
const ResumeFeature = "path_resume_v1"

// Installed nodes use a single transport contract. The portal still
// presents a business version without negotiating ICE or stream resumption.
func Installed(v M) bool {
	return Compatible(v) && Supports(v, ICEFeature) && Supports(v, ResumeFeature)
}

func Supports(v M, name string) bool {
	switch f := v["features"].(type) {
	case []string:
		return slices.Contains(f, name)
	case []any:
		return slices.Contains(f, any(name))
	}
	return false
}

var reserved = func() []netip.Prefix {
	var out []netip.Prefix
	for _, p := range []string{"0.0.0.0/8", "100.64.0.0/10", "192.0.0.0/24", "192.0.2.0/24", "192.88.99.0/24", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "240.0.0.0/4", "2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20"} {
		out = append(out, netip.MustParsePrefix(p))
	}
	return out
}()

func UsableIP(ip netip.Addr, lan bool) bool {
	if !ip.IsGlobalUnicast() || ip.Zone() != "" || ip.Is4In6() {
		return false
	}
	if ip.IsPrivate() {
		return lan
	}
	if ip.Is6() && ip.As16()[0]&0xe0 != 0x20 {
		return false
	}
	for _, p := range reserved {
		if p.Contains(ip) {
			return false
		}
	}
	return true
}

type Candidate struct {
	Foundation string `json:"foundation"`
	Component  uint16 `json:"component"`
	Transport  string `json:"transport"`
	Priority   uint32 `json:"priority"`
	Address    string `json:"address"`
	Port       uint16 `json:"port"`
	Type       string `json:"type"`
}

type Batch struct {
	Kind       string      `json:"kind"`
	Part       int         `json:"part"`
	Ufrag      string      `json:"ufrag,omitempty"`
	Password   string      `json:"password,omitempty"`
	Candidates []Candidate `json:"candidates"`
	End        bool        `json:"end"`
}

type Trickle struct {
	parts [][]byte
	count int
	ended bool
}

var token = regexp.MustCompile("^[a-zA-Z0-9+/_-]+$")

// Validate the same closed set of fields at the station and at the endpoint.
// Never forward an untyped candidate or its related (possibly private) address.
func (t *Trickle) Receive(data M, lan bool) (*Batch, error) {
	m := Copy(data)
	for _, k := range []string{"link_id", "attempt_id", "host_epoch"} {
		delete(m, k)
	}
	raw := JSON(m)
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	var b Batch
	if len(raw) > 65536 || m["part"] == nil || m["end"] == nil || dec.Decode(&b) != nil || b.Kind != "ice" || b.Part < 0 || b.Part > len(t.parts) || b.Candidates == nil {
		return nil, Invalid
	}
	if b.Part < len(t.parts) {
		if bytes.Equal(raw, t.parts[b.Part]) {
			return nil, nil
		}
		return nil, Invalid
	}
	if t.ended || t.count+len(b.Candidates) > 32 || len(t.parts) >= 34 {
		return nil, Invalid
	}
	if b.Part == 0 {
		if len(b.Ufrag) < 4 || len(b.Ufrag) > 256 || len(b.Password) < 22 || len(b.Password) > 256 || !token.MatchString(b.Ufrag) || !token.MatchString(b.Password) {
			return nil, Invalid
		}
	} else if b.Ufrag != "" || b.Password != "" || !b.End && len(b.Candidates) == 0 {
		return nil, Invalid
	}
	for _, c := range b.Candidates {
		ip, err := netip.ParseAddr(c.Address)
		if err != nil || !UsableIP(ip, lan && c.Type == "host") || c.Type != "host" && c.Type != "srflx" || c.Component != 1 || c.Transport != "udp" || c.Priority == 0 || c.Priority > 0x7fffffff || c.Port == 0 || len(c.Foundation) > 32 || !token.MatchString(c.Foundation) {
			return nil, Invalid
		}
	}
	t.ended = b.End
	t.count += len(b.Candidates)
	t.parts = append(t.parts, raw)
	return &b, nil
}
