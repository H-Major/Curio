package direct

import (
	"context"
	"io"
	"net"
	"net/netip"
	"time"

	"curio/remote/internal/wire"
	"github.com/pion/ice/v4"
	"github.com/pion/logging"
	"github.com/pion/stun/v4"
)

// PacketConn retains the nominated sockets. ICE is the sole reader of UDP.
type PacketConn struct {
	net.Conn
	local, remote net.Addr
}

func (p *PacketConn) matches() bool {
	l, r := p.Conn.LocalAddr(), p.Conn.RemoteAddr()
	return l != nil && r != nil && l.String() == p.local.String() && r.String() == p.remote.String()
}
func (p *PacketConn) ReadFrom(b []byte) (int, net.Addr, error) {
	n, err := p.Read(b)
	if err == nil && !p.matches() {
		return 0, nil, net.ErrClosed
	}
	return n, p.remote, err
}
func (p *PacketConn) WriteTo(b []byte, addr net.Addr) (int, error) {
	if addr == nil || addr.String() != p.remote.String() || !p.matches() {
		return 0, wire.Invalid
	}
	return p.Write(b)
}
func (p *PacketConn) LocalAddr() net.Addr  { return p.local }
func (p *PacketConn) RemoteAddr() net.Addr { return p.remote }

type Config struct {
	Client, LAN bool
	Servers     []*stun.URI
	OnLAN       func(net.IP) bool
	Send        func(wire.Batch) error
	Receive     <-chan wire.M
}

func (cfg Config) allowed(ip net.IP) bool {
	addr, ok := netip.AddrFromSlice(ip)
	return ok && wire.UsableIP(addr.Unmap(), cfg.LAN && ip.IsPrivate() && cfg.OnLAN(ip))
}

func (cfg Config) Connect(ctx context.Context, opts ...ice.AgentOption) (*PacketConn, error) {
	logger := logging.NewDefaultLoggerFactory()
	logger.Writer = io.Discard
	options := []ice.AgentOption{
		ice.WithUrls(cfg.Servers), ice.WithCandidateTypes([]ice.CandidateType{ice.CandidateTypeHost, ice.CandidateTypeServerReflexive}),
		ice.WithNetworkTypes([]ice.NetworkType{ice.NetworkTypeUDP6, ice.NetworkTypeUDP4}),
		ice.WithMulticastDNSMode(ice.MulticastDNSModeDisabled), ice.WithLoggerFactory(logger), ice.WithRemoteIPFilter(cfg.allowed),
		ice.WithSTUNGatherTimeout(2 * time.Second), ice.WithMaxBindingRequests(72), ice.WithCheckInterval(200 * time.Millisecond), ice.WithKeepaliveInterval(2 * time.Second),
	}
	a, err := ice.NewAgentWithOptions(append(options, opts...)...)
	if err != nil {
		return nil, err
	}
	success := false
	defer func() {
		if !success {
			_ = a.Close()
		}
	}()
	frag, pwd, err := a.GetLocalUserCredentials()
	if err != nil {
		return nil, err
	}
	if err = cfg.Send(wire.Batch{Kind: "ice", Candidates: []wire.Candidate{}, Ufrag: frag, Password: pwd}); err != nil {
		return nil, err
	}
	local := make(chan ice.Candidate, 40)
	done := make(chan struct{})
	defer close(done)
	if err = a.OnCandidate(func(c ice.Candidate) {
		select {
		case local <- c:
		case <-done:
		}
	}); err != nil {
		return nil, err
	}
	if err = a.GatherCandidates(); err != nil {
		return nil, err
	}
	var remote wire.Trickle
	var conn *ice.Conn
	ready := make(chan error, 1)
	seen := map[netip.AddrPort]bool{}
	var perFamily [2]int
	part := 1
	remoteCount := 0
	localDone, remoteDone := false, false
	for {
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case c := <-local:
			b := wire.Batch{Kind: "ice", Part: part, Candidates: []wire.Candidate{}, End: c == nil}
			if c != nil {
				ip, err := netip.ParseAddr(c.Address())
				if err != nil || !wire.UsableIP(ip, cfg.LAN && c.Type() == ice.CandidateTypeHost) || c.Port() <= 0 || c.Port() > 65535 {
					continue
				}
				key := netip.AddrPortFrom(ip, uint16(c.Port()))
				family := 0
				if ip.Is6() {
					family = 1
				}
				if seen[key] || perFamily[family] >= 16 {
					continue
				}
				perFamily[family]++
				seen[key] = true
				b.Candidates = append(b.Candidates, wire.Candidate{Foundation: c.Foundation(), Component: 1, Transport: "udp", Priority: c.Priority(), Address: ip.String(), Port: key.Port(), Type: c.Type().String()})
			}
			if err = cfg.Send(b); err != nil {
				return nil, err
			}
			part++
			localDone = b.End
		case m := <-cfg.Receive:
			b, err := remote.Receive(m, cfg.LAN)
			if err != nil {
				return nil, err
			}
			if b == nil {
				continue
			}
			if b.Part == 0 {
				if cfg.Client {
					conn, err = a.StartDial(b.Ufrag, b.Password)
				} else {
					conn, err = a.StartAccept(b.Ufrag, b.Password)
				}
				if err != nil {
					return nil, err
				}
				go func() { ready <- a.AwaitConnect(ctx) }()
			}
			for _, item := range b.Candidates {
				if !cfg.allowed(net.ParseIP(item.Address)) {
					continue
				}
				var c ice.Candidate
				if item.Type == "host" {
					c, err = ice.NewCandidateHost(&ice.CandidateHostConfig{Network: "udp", Address: item.Address, Port: int(item.Port), Component: 1, Priority: item.Priority, Foundation: item.Foundation})
				} else {
					c, err = ice.NewCandidateServerReflexive(&ice.CandidateServerReflexiveConfig{Network: "udp", Address: item.Address, Port: int(item.Port), Component: 1, Priority: item.Priority, Foundation: item.Foundation})
				}
				if err != nil || a.AddRemoteCandidate(c) != nil {
					return nil, wire.Invalid
				}
				remoteCount++
			}
			// A peer without a published candidate may still initiate checks toward us.
			remoteDone = b.End
		case err := <-ready:
			if err != nil {
				return nil, err
			}
			addr, ok := conn.RemoteAddr().(*net.UDPAddr)
			if !ok || !cfg.allowed(addr.IP) || conn.LocalAddr() == nil {
				return nil, wire.Invalid
			}
			success = true
			return &PacketConn{conn, conn.LocalAddr(), addr}, nil
		}
		if localDone && remoteDone && remoteCount == 0 && len(seen) == 0 {
			return nil, wire.Invalid
		}
	}
}
