package node

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	. "curio/remote/internal/wire"
	"encoding/base64"
	"github.com/google/uuid"
	"github.com/grandcat/zeroconf"
	"github.com/quic-go/quic-go"
	"net"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

const service = "_curio._udp"

var raw = base64.RawURLEncoding

type candidate struct {
	addr, login string
	host        M
	seen        time.Time
}
type localNetwork struct {
	s     *session
	cert  tls.Certificate
	roots *x509.CertPool
	tag   string
	peers map[string]candidate
}

func (s *session) list() []M {
	m := map[string]M{}
	for id, v := range s.machines {
		m[id] = v
	}
	if s.lan != nil && Map(s.profile["policy"])["lan"] == true {
		for id, p := range s.lan.peers {
			if time.Since(p.seen) < 45*time.Second && s.revoked[p.login] == nil {
				if _, ok := m[id]; !ok {
					m[id] = p.host
				}
			}
		}
	}
	out := []M{}
	for _, v := range m {
		out = append(out, v)
	}
	return out
}
func (s *session) identity(cert *x509.Certificate) (login, machine string, err error) {
	if len(cert.URIs) != 1 || time.Now().After(cert.NotAfter) {
		return "", "", Invalid
	}
	u := cert.URIs[0]
	acct := Map(s.cfg["account"])
	parts := strings.Split(u.Path, "/")
	if u.Scheme != "curio" || u.Host != S(acct, "site_id") || u.RawQuery != "" || u.Fragment != "" || u.User != nil || len(parts) != 4 || parts[1] != S(acct, "relay_account_id") || uuid.Validate(parts[2]) != nil || uuid.Validate(parts[3]) != nil {
		return "", "", Invalid
	}
	return parts[2], parts[3], nil
}
func (s *session) certificate(m M) *localNetwork {
	k, e := raw.DecodeString(S(m, "direct_key"))
	if e != nil || len(k) != ed25519.SeedSize {
		return nil
	}
	private := ed25519.NewKeyFromSeed(k)
	der, e := raw.DecodeString(S(m, "direct_leaf"))
	if e != nil {
		return nil
	}
	root, e := raw.DecodeString(S(m, "direct_root"))
	if e != nil {
		return nil
	}
	leaf, e := x509.ParseCertificate(der)
	if e != nil || !private.Public().(ed25519.PublicKey).Equal(leaf.PublicKey) {
		return nil
	}
	ca, e := x509.ParseCertificate(root)
	if e != nil {
		return nil
	}
	pool := x509.NewCertPool()
	pool.AddCert(ca)
	if _, e := leaf.Verify(x509.VerifyOptions{DNSName: "peer.curio.invalid", Roots: pool}); e != nil {
		return nil
	}
	login, id, e := s.identity(leaf)
	if e != nil || login != S(Map(s.cfg["account"]), "login_id") || id != S(s.cfg, "machine_id") || S(m, "discovery_tag") == "" {
		return nil
	}
	return &localNetwork{s: s, cert: tls.Certificate{Certificate: [][]byte{der}, PrivateKey: private, Leaf: leaf}, roots: pool, tag: S(m, "discovery_tag"), peers: map[string]candidate{}}
}
func (s *session) directMaterial() M {
	_, key, e := ed25519.GenerateKey(rand.Reader)
	if e != nil {
		return nil
	}
	csr, e := x509.CreateCertificateRequest(rand.Reader, &x509.CertificateRequest{}, key)
	if e != nil {
		return nil
	}
	code, res := api(s.ctx, s.cfg, "POST", "/direct-certificates", M{"machine_id": s.cfg["machine_id"], "csr_der": raw.EncodeToString(csr)}, true)
	chain, _ := res["chain_der"].([]any)
	roots, _ := res["roots_der"].([]any)
	if code != 201 || len(chain) != 1 || len(roots) != 1 {
		return nil
	}
	m := M{"direct_key": raw.EncodeToString(key.Seed()), "direct_leaf": chain[0], "direct_root": roots[0], "discovery_tag": res["discovery_tag"]}
	return m
}
func (s *session) issue() *localNetwork {
	m := s.directMaterial()
	n := s.certificate(m)
	if n == nil || s.ctx.Err() != nil || s.a.persist("certificate", m, nil) != nil {
		return nil
	}
	return n
}
func (s *session) startLAN() {
	n := s.certificate(Map(s.cfg["material"]))
	for s.ctx.Err() == nil {
		s.mu.Lock()
		want := Map(s.profile["policy"])["lan"] == true
		s.mu.Unlock()
		if want && (n == nil || time.Until(n.cert.Leaf.NotAfter) < 7*24*time.Hour) {
			if next := s.issue(); next != nil {
				n = next
			}
		}
		s.mu.Lock()
		s.lan = n
		enabled := n != nil && time.Now().Before(n.cert.Leaf.NotAfter) && Map(s.profile["policy"])["lan"] == true
		inbound := s.profile["allow_inbound"] == true
		s.mu.Unlock()
		ctx, cancel := context.WithCancel(s.ctx)
		if enabled {
			go n.browse(ctx)
			if inbound {
				go n.serve(ctx)
			}
		}
		delay := time.Hour * 6
		if !enabled {
			delay = time.Minute
		} else if time.Until(n.cert.Leaf.NotAfter) < delay {
			delay = time.Until(n.cert.Leaf.NotAfter)
		}
		select {
		case <-s.ctx.Done():
			cancel()
			return
		case <-s.lanChange:
		case <-time.After(delay):
		}
		cancel()
	}
}
func (n *localNetwork) tls(server bool) *tls.Config {
	cfg := &tls.Config{Certificates: []tls.Certificate{n.cert}, MinVersion: tls.VersionTLS13, NextProtos: []string{"curio-link/1"}, SessionTicketsDisabled: true, RootCAs: n.roots, ServerName: "peer.curio.invalid"}
	if server {
		cfg.ClientAuth = tls.RequireAndVerifyClientCert
		cfg.ClientCAs = n.roots
	}
	cfg.VerifyConnection = func(cs tls.ConnectionState) error {
		if len(cs.PeerCertificates) != 1 || len(cs.VerifiedChains) == 0 {
			return Invalid
		}
		peer, id, e := n.s.identity(cs.PeerCertificates[0])
		if e != nil || id == S(n.s.cfg, "machine_id") || time.Now().After(n.cert.Leaf.NotAfter) {
			return Invalid
		}
		n.s.mu.Lock()
		defer n.s.mu.Unlock()
		if n.s.revoked[peer] != nil || n.s.lan != n {
			return Invalid
		}
		return nil
	}
	return cfg
}
func localIPs() ([]net.Interface, []string) {
	var list []net.Interface
	var addrs []string
	ints, _ := net.Interfaces()
	for _, i := range ints {
		if i.Flags&net.FlagUp == 0 || i.Flags&net.FlagMulticast == 0 {
			continue
		}
		add, _ := i.Addrs()
		for _, a := range add {
			ip, ok := a.(*net.IPNet)
			if ok && ip.IP.To4() != nil && ip.IP.IsPrivate() {
				list = append(list, i)
				addrs = append(addrs, ip.IP.String())
				break
			}
		}
	}
	return list, addrs
}
func onLAN(ip net.IP) bool {
	if !ip.IsPrivate() {
		return false
	}
	nets, _ := net.InterfaceAddrs()
	for _, v := range nets {
		if addr, ok := v.(*net.IPNet); ok && addr.Contains(ip) {
			return true
		}
	}
	return false
}
func (n *localNetwork) browse(ctx context.Context) {
	interfaces, _ := localIPs()
	if len(interfaces) == 0 {
		return
	}
	resolver, e := zeroconf.NewResolver(zeroconf.SelectIfaces(interfaces), zeroconf.SelectIPTraffic(zeroconf.IPv4))
	if e != nil {
		return
	}
	hits := make(chan *zeroconf.ServiceEntry, 32)
	if resolver.Browse(ctx, service, "local.", hits) != nil {
		return
	}
	tick := time.NewTicker(12 * time.Second)
	defer tick.Stop()
	pending := map[string]time.Time{}
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
			n.s.mu.Lock()
			for id, p := range n.peers {
				if time.Since(p.seen) > 45*time.Second {
					delete(n.peers, id)
					if n.s.machines[id] == nil {
						n.s.broadcast("machine.remove", M{"machine_id": id, "host_epoch": p.host["host_epoch"]})
					}
				} else {
					go n.discover(ctx, p.addr)
				}
			}
			n.s.mu.Unlock()
			clear(pending)
		case h, ok := <-hits:
			if !ok {
				return
			}
			if !slices.Contains(h.Text, "tag="+n.tag) || h.Port <= 0 || h.Port > 65535 {
				continue
			}
			for _, addr := range h.AddrIPv4 {
				if !onLAN(addr) {
					continue
				}
				a := net.JoinHostPort(addr.String(), strconv.Itoa(h.Port))
				if len(pending) < 64 && time.Since(pending[a]) > time.Second {
					pending[a] = time.Now()
					go n.discover(ctx, a)
				}
			}
		}
	}
}

var quicConfig = &quic.Config{MaxIncomingStreams: 65, MaxIncomingUniStreams: -1, HandshakeIdleTimeout: 2 * time.Second, MaxIdleTimeout: 6 * time.Second, KeepAlivePeriod: 2 * time.Second}

func (n *localNetwork) dial(ctx context.Context, addr string, msg M) (*quic.Conn, M, error) {
	c, e := quic.DialAddr(ctx, addr, n.tls(false), quicConfig)
	if e != nil {
		return nil, nil, e
	}
	ok := false
	defer func() {
		if !ok {
			c.CloseWithError(1, "")
		}
	}()
	stream, e := c.OpenStreamSync(ctx)
	if e != nil {
		return nil, nil, e
	}
	if until, has := ctx.Deadline(); has {
		_ = stream.SetDeadline(until)
	}
	if _, e = stream.Write((Frame{Type: Control, Body: JSON(msg)}).Encode()); e != nil {
		return nil, nil, e
	}
	f, e := Read(stream)
	if e != nil || f.Type != Control {
		return nil, nil, Invalid
	}
	_ = stream.Close()
	ok = true
	return c, Parse(f.Body), nil
}
func (n *localNetwork) discover(parent context.Context, addr string) {
	ctx, cancel := context.WithTimeout(parent, 2*time.Second)
	defer cancel()
	c, evt, e := n.dial(ctx, addr, Event("discover", M{}))
	if e != nil {
		return
	}
	defer c.CloseWithError(0, "")
	login, id, e := n.s.identity(c.ConnectionState().TLS.PeerCertificates[0])
	m := Map(evt["data"])
	if e != nil || S(m, "machine_id") != id || !Compatible(Map(m["version"])) || uuid.Validate(S(m, "host_epoch")) != nil {
		return
	}
	n.s.mu.Lock()
	defer n.s.mu.Unlock()
	if n.s.revoked[login] != nil || n.s.lan != n {
		return
	}
	prev := n.peers[id]
	if prev.login != "" && prev.login != login && time.Since(prev.seen) < 45*time.Second {
		return
	}
	n.peers[id] = candidate{addr, login, m, time.Now()}
	if prev.login == "" || S(prev.host, "host_epoch") != S(m, "host_epoch") {
		n.s.broadcast("machine.upsert", m)
	}
}
func (n *localNetwork) serve(ctx context.Context) {
	interfaces, ips := localIPs()
	if len(ips) == 0 {
		return
	}
	ln, e := quic.ListenAddr("0.0.0.0:0", n.tls(true), quicConfig)
	if e != nil {
		return
	}
	defer ln.Close()
	ad, e := zeroconf.RegisterProxy(ID(), service, "local.", ln.Addr().(*net.UDPAddr).Port, ID(), ips, []string{"v=1", "tag=" + n.tag}, interfaces)
	if e != nil {
		return
	}
	defer ad.Shutdown()
	for {
		c, e := ln.Accept(ctx)
		if e != nil {
			return
		}
		if !onLAN(c.RemoteAddr().(*net.UDPAddr).IP) {
			c.CloseWithError(1, "")
			continue
		}
		go n.accept(ctx, c)
	}
}
func (n *localNetwork) accept(parent context.Context, c *quic.Conn) {
	defer c.CloseWithError(0, "")
	ctx, cancel := context.WithTimeout(parent, 5*time.Second)
	defer cancel()
	st, e := c.AcceptStream(ctx)
	if e != nil {
		return
	}
	_ = st.SetDeadline(time.Now().Add(5 * time.Second))
	f, e := Read(st)
	if e != nil || f.Type != Control {
		return
	}
	event := Parse(f.Body)
	d := Map(event["data"])
	cert := c.ConnectionState().TLS.PeerCertificates[0]
	peer, machine, e := n.s.identity(cert)
	if e != nil {
		return
	}
	s := n.s
	s.mu.Lock()
	host := s.host()
	if s.lan != n || s.revoked[peer] != nil || s.profile["allow_inbound"] != true || Map(s.profile["policy"])["lan"] != true {
		s.mu.Unlock()
		return
	}
	if S(event, "type") == "discover" {
		s.mu.Unlock()
		_, _ = st.Write((Frame{Type: Control, Body: JSON(Event("discovered", host))}).Encode())
		_ = st.Close()
		select {
		case <-ctx.Done():
		case <-c.Context().Done():
		}
		return
	}
	id := S(d, "link_id")
	if S(event, "type") != "hello" || uuid.Validate(id) != nil || s.links[id] != nil || S(d, "machine_id") != machine || S(d, "target_machine_id") != S(host, "machine_id") || S(d, "host_epoch") != S(host, "host_epoch") || !Compatible(Map(d["version"])) || N(Map(d["version"]), "api_protocol_major") != Local.Major {
		s.mu.Unlock()
		return
	}
	l := s.newLink(id, S(d, "attempt_id"), "", S(host, "machine_id"), S(host, "host_epoch"), true)
	l.mode = "lan"
	l.peer = peer
	l.expires = cert.NotAfter.UTC().Format(time.RFC3339)
	s.mu.Unlock()
	defer s.drop(id, false)
	if l.register() != nil {
		return
	}
	reply := l.signal()
	reply["version"] = host["version"]
	reply["projection_id"] = Local.ID
	reply["modes"] = []string{"lan"}
	if _, e = st.Write((Frame{Type: Control, Body: JSON(Event("accept", reply))}).Encode()); e != nil {
		return
	}
	_ = st.Close()
	n.transfer(l, c)
}
func (l *link) tryLAN() bool {
	s := l.s
	s.mu.Lock()
	n := s.lan
	if n == nil || Map(s.profile["policy"])["lan"] != true {
		s.mu.Unlock()
		return false
	}
	p := n.peers[l.machine]
	s.mu.Unlock()
	if p.addr == "" || time.Since(p.seen) > 45*time.Second {
		return false
	}
	ctx, cancel := context.WithTimeout(l.ctx, 400*time.Millisecond)
	defer cancel()
	hello := l.signal()
	hello["machine_id"] = s.cfg["machine_id"]
	hello["target_machine_id"] = l.machine
	hello["version"] = s.cfg["version"]
	c, event, e := n.dial(ctx, p.addr, Event("hello", hello))
	if e != nil {
		return false
	}
	cert := c.ConnectionState().TLS.PeerCertificates[0]
	login, id, e := s.identity(cert)
	if e != nil || id != l.machine || login != p.login || S(event, "type") != "accept" || S(Map(event["data"]), "link_id") != l.id {
		c.CloseWithError(1, "")
		return false
	}
	s.mu.Lock()
	l.mode = "lan"
	l.peer = login
	l.expires = cert.NotAfter.UTC().Format(time.RFC3339)
	s.mu.Unlock()
	if l.register() != nil {
		c.CloseWithError(1, "")
		s.drop(l.id, false)
		return true
	}
	defer func() { s.mu.Lock(); defer s.mu.Unlock(); l.offline() }()
	defer c.CloseWithError(0, "")
	n.transfer(l, c)
	return true
}

// One bidirectional QUIC stream per logical exchange. Closing the QUIC
// connection drops all outstanding reads, including terminal long polls.
func (n *localNetwork) transfer(l *link, c *quic.Conn) {
	ctx, cancel := context.WithCancel(l.ctx)
	defer cancel()
	expire := time.Until(n.cert.Leaf.NotAfter)
	expire = min(expire, time.Until(c.ConnectionState().TLS.PeerCertificates[0].NotAfter))
	timer := time.AfterFunc(expire, cancel)
	defer timer.Stop()
	type entry struct {
		stream         *quic.Stream
		sent, received bool
	}
	streams := map[uint32]*entry{}
	var mu sync.Mutex
	var mux *Mux
	read := func(st *quic.Stream, index uint32) {
		defer func() { mu.Lock(); delete(streams, index); mu.Unlock(); _ = st.Close() }()
		for {
			f, e := Read(st)
			if e != nil {
				return
			}
			if f.Link.String() != l.id || f.Epoch != 1 || f.Stream%2 != 1 || f.Type == Control {
				return
			}
			mu.Lock()
			if index == 0 {
				if f.Type != Open || streams[f.Stream] != nil || len(streams) >= 64 {
					mu.Unlock()
					return
				}
				index = f.Stream
				streams[index] = &entry{stream: st}
			}
			slot := streams[index]
			if slot == nil || f.Stream != index {
				mu.Unlock()
				return
			}
			if f.Type == Fin {
				slot.received = true
			}
			done := f.Type == Reset || slot.received && slot.sent
			mu.Unlock()
			if l.deliver(mux, f) != nil || done {
				return
			}
		}
	}
	sender := func(f Frame) error {
		mu.Lock()
		slot := streams[f.Stream]
		if slot == nil && f.Type == Open && !l.incoming {
			st, e := c.OpenStream()
			if e != nil {
				mu.Unlock()
				cancel()
				return e
			}
			slot = &entry{stream: st}
			streams[f.Stream] = slot
			go read(st, f.Stream)
		}
		if slot == nil {
			mu.Unlock()
			return nil
		}
		if f.Type == Fin {
			slot.sent = true
		}
		done := f.Type == Reset || slot.sent && slot.received
		mu.Unlock()
		_, e := slot.stream.Write(f.Encode())
		if done {
			_ = slot.stream.Close()
		}
		return e
	}
	mux = l.attach(ctx, sender)
	if l.incoming {
		go func() {
			for {
				st, e := c.AcceptStream(ctx)
				if e != nil {
					return
				}
				go read(st, 0)
			}
		}()
	} else {
		go l.open(mux)
	}
	select {
	case <-ctx.Done():
	case <-c.Context().Done():
	}
}
