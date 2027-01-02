// Package direct keeps mapping discovery and ICE independent of relay quotas.
package direct

import (
	"context"
	"net"
	"strconv"
	"strings"
	"time"

	"github.com/pion/stun/v4"
)

func Server(raw string) *stun.URI {
	if len(raw) > 270 || strings.ContainsAny(raw, "@/?#% \\") {
		return nil
	}
	raw = strings.TrimPrefix(raw, "stun:")
	u, err := stun.ParseURI("stun:" + raw)
	if err != nil || u.Host == "" || u.Port < 1 || u.Port > 65535 || strings.Contains(u.Host, ":") && net.ParseIP(u.Host) == nil {
		return nil
	}
	return u
}

func Servers(raw any) []*stun.URI {
	var out []*stun.URI
	list, _ := raw.([]any)
	for _, v := range list {
		s, _ := v.(string)
		if u := Server(s); u != nil {
			out = append(out, u)
		}
		if len(out) == 4 {
			break
		}
	}
	return out
}

func Probe(parent context.Context, servers []*stun.URI) string {
	if len(servers) == 0 {
		return "not_advertised"
	}
	ctx, cancel := context.WithTimeout(parent, 1500*time.Millisecond)
	defer cancel()
	results := make(chan bool, len(servers))
	for _, u := range servers {
		go func() { results <- binding(ctx, u) }()
	}
	for range servers {
		select {
		case ok := <-results:
			if ok {
				return "available"
			}
		case <-ctx.Done():
			return "unreachable"
		}
	}
	return "unreachable"
}

func binding(ctx context.Context, u *stun.URI) bool {
	c, err := (&net.Dialer{}).DialContext(ctx, "udp", net.JoinHostPort(u.Host, strconv.Itoa(u.Port)))
	if err != nil {
		return false
	}
	defer c.Close()
	deadline, _ := ctx.Deadline()
	_ = c.SetDeadline(deadline)
	req, err := stun.Build(stun.TransactionID, stun.BindingRequest)
	if err != nil {
		return false
	}
	if _, err = c.Write(req.Raw); err != nil {
		return false
	}
	buf := make([]byte, 1024)
	n, err := c.Read(buf)
	var reply stun.Message
	var mapped stun.XORMappedAddress
	return err == nil && stun.Decode(buf[:n], &reply) == nil && reply.Type == stun.BindingSuccess && reply.TransactionID == req.TransactionID && mapped.GetFrom(&reply) == nil && mapped.Port > 0
}

// ServeBinding implements only RFC 8489 Binding. No allocation, credentials,
// arbitrary attributes, alternate destinations or relayed data.
func ServeBinding(c net.PacketConn, allow func(string) bool) {
	buf := make([]byte, 513)
	for {
		n, addr, err := c.ReadFrom(buf)
		if err != nil {
			return
		}
		remote, ok := addr.(*net.UDPAddr)
		var msg stun.Message
		if !ok || n > 512 || !stun.IsMessage(buf[:n]) || stun.Decode(buf[:n], &msg) != nil || msg.Type != stun.BindingRequest || !allow(remote.IP.String()) {
			continue
		}
		res, err := stun.Build(&msg, stun.BindingSuccess, stun.XORMappedAddress{IP: remote.IP, Port: remote.Port}, stun.Fingerprint)
		if err == nil {
			_, _ = c.WriteTo(res.Raw, addr)
		}
	}
}
