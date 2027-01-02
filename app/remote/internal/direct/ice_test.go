package direct

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"io"
	"math/big"
	"net"
	"testing"
	"time"

	"curio/remote/internal/wire"
	"github.com/pion/ice/v4"
	"github.com/pion/logging"
	"github.com/pion/stun/v4"
	"github.com/pion/transport/v5/vnet"
	"github.com/quic-go/quic-go"
)

func must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}
func tlsPair(t *testing.T) *tls.Config {
	pub, key, err := ed25519.GenerateKey(rand.Reader)
	must(t, err)
	leaf := &x509.Certificate{SerialNumber: big.NewInt(1), DNSNames: []string{"peer.curio.invalid"}, NotBefore: time.Now().Add(-time.Minute), NotAfter: time.Now().Add(time.Hour)}
	der, err := x509.CreateCertificate(rand.Reader, leaf, leaf, pub, key)
	must(t, err)
	crt, err := x509.ParseCertificate(der)
	must(t, err)
	pool := x509.NewCertPool()
	pool.AddCert(crt)
	return &tls.Config{Certificates: []tls.Certificate{{Certificate: [][]byte{der}, PrivateKey: key}}, RootCAs: pool, ClientCAs: pool, ClientAuth: tls.RequireAndVerifyClientCert, ServerName: "peer.curio.invalid", NextProtos: []string{"curio-link/1"}, MinVersion: tls.VersionTLS13}
}

func TestNATQUIC(t *testing.T) {
	log := logging.NewDefaultLoggerFactory()
	wan, err := vnet.NewRouter(&vnet.RouterConfig{CIDR: "0.0.0.0/0", LoggerFactory: log})
	must(t, err)
	host, err := vnet.NewNet(&vnet.NetConfig{StaticIPs: []string{"1.2.3.1"}})
	must(t, err)
	must(t, wan.AddNet(host))
	var nodes [2]*vnet.Net
	for i, addr := range []string{"1.2.3.2", "1.2.3.3"} {
		lan, err := vnet.NewRouter(&vnet.RouterConfig{CIDR: "10.0.0.0/24", StaticIPs: []string{addr}, LoggerFactory: log, NATType: &vnet.NATType{MappingBehavior: vnet.EndpointIndependent, FilteringBehavior: vnet.EndpointAddrPortDependent}})
		must(t, err)
		nodes[i], err = vnet.NewNet(&vnet.NetConfig{StaticIPs: []string{"10.0.0.4"}})
		must(t, err)
		must(t, lan.AddNet(nodes[i]))
		must(t, wan.AddRouter(lan))
	}
	must(t, wan.Start())
	defer wan.Stop()
	srv, err := host.ListenPacket("udp4", "1.2.3.1:3478")
	must(t, err)
	defer srv.Close()
	go ServeBinding(srv, func(string) bool { return true })
	ctx, cancel := context.WithTimeout(t.Context(), 8*time.Second)
	defer cancel()
	signals := [2]chan wire.M{make(chan wire.M, 36), make(chan wire.M, 36)}
	type result struct {
		i   int
		c   *PacketConn
		err error
	}
	results := make(chan result, 2)
	for i := range nodes {
		cfg := Config{Client: i == 0, Servers: []*stun.URI{Server("stun:1.2.3.1:3478")}, Receive: signals[i], Send: func(b wire.Batch) error {
			for _, item := range b.Candidates {
				if item.Type != "srflx" || net.ParseIP(item.Address).IsPrivate() {
					return wire.Invalid
				}
			}
			signals[1-i] <- wire.Parse(wire.JSON(b))
			return nil
		}}
		go func() { c, err := cfg.Connect(ctx, ice.WithNet(nodes[i])); results <- result{i, c, err} }()
	}
	var pair [2]*PacketConn
	for range nodes {
		r := <-results
		must(t, r.err)
		pair[r.i] = r.c
		defer r.c.Close()
	}
	exerciseQUIC(t, ctx, pair)
}

func exerciseQUIC(t *testing.T, ctx context.Context, pair [2]*PacketConn) {
	cert := tlsPair(t)
	cfg := &quic.Config{InitialPacketSize: 1200, DisablePathMTUDiscovery: true}
	server := quic.Transport{Conn: pair[1]}
	defer server.Close()
	listener, err := server.Listen(cert, cfg)
	must(t, err)
	defer listener.Close()
	client := quic.Transport{Conn: pair[0]}
	defer client.Close()
	c, err := client.Dial(ctx, pair[0].RemoteAddr(), cert, cfg)
	must(t, err)
	defer c.CloseWithError(0, "")
	h, err := listener.Accept(ctx)
	must(t, err)
	st, err := c.OpenStreamSync(ctx)
	must(t, err)
	data := bytes.Repeat([]byte("curio"), 65536)
	go func() { _, _ = st.Write(data); _ = st.Close() }()
	stream, err := h.AcceptStream(ctx)
	must(t, err)
	deadline, _ := ctx.Deadline()
	_ = stream.SetDeadline(deadline)
	_ = st.SetReadDeadline(deadline)
	go func() { _, _ = io.Copy(stream, stream); _ = stream.Close() }()
	received, err := io.ReadAll(st)
	must(t, err)
	if !bytes.Equal(data, received) {
		t.Fatalf("received %d", len(received))
	}
}

func TestBindingProbe(t *testing.T) {
	c, err := net.ListenPacket("udp4", "127.0.0.1:0")
	must(t, err)
	defer c.Close()
	go ServeBinding(c, func(string) bool { return true })
	if Probe(t.Context(), []*stun.URI{Server(c.LocalAddr().String())}) != "available" || Probe(t.Context(), nil) != "not_advertised" {
		t.Fatal("binding")
	}
}
