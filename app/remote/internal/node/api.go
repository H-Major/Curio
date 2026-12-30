package node

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	. "curio/remote/internal/wire"
	"github.com/coder/websocket"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"
)

func client(cfg M) (*http.Client, error) {
	raw := S(cfg, "origin")
	u, e := url.Parse(raw)
	if e != nil || u.Scheme != "https" || u.User != nil || u.Host == "" || u.Path != "" || u.RawQuery != "" || u.Fragment != "" {
		return nil, Invalid
	}
	t := http.DefaultTransport.(*http.Transport).Clone()
	if pin := S(cfg, "pin"); pin != "" {
		if net.ParseIP(u.Hostname()) == nil {
			return nil, Invalid
		}
		t.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12, InsecureSkipVerify: true, VerifyConnection: func(state tls.ConnectionState) error {
			if len(state.PeerCertificates) == 0 {
				return Invalid
			}
			leaf := state.PeerCertificates[0]
			if !strings.EqualFold(pin, Fingerprint(leaf.Raw)) {
				return Invalid
			}
			roots := x509.NewCertPool()
			roots.AddCert(leaf)
			_, e := leaf.Verify(x509.VerifyOptions{DNSName: u.Hostname(), Roots: roots})
			return e
		}}
	}
	return &http.Client{Transport: t, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}, nil
}
func api(ctx context.Context, cfg M, method, path string, body M, auth bool) (int, M) {
	c, e := client(cfg)
	if e != nil {
		return 422, Failure("INVALID_ORIGIN")
	}
	defer c.CloseIdleConnections()
	c.Timeout = 12 * time.Second
	var r io.Reader
	if body != nil {
		r = bytes.NewReader(JSON(body))
	}
	req, e := http.NewRequestWithContext(ctx, method, S(cfg, "origin")+"/relay/v1"+path, r)
	if e != nil {
		return 422, Failure("INVALID_REQUEST")
	}
	if auth {
		req.Header.Set("Authorization", "Bearer "+S(Map(cfg["material"]), "token"))
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	res, e := c.Do(req)
	if e != nil {
		return 503, Failure("SIGNAL_UNAVAILABLE")
	}
	defer res.Body.Close()
	b, e := io.ReadAll(io.LimitReader(res.Body, 1<<20))
	if e != nil || res.StatusCode/100 == 3 {
		return 503, Failure("SIGNAL_UNAVAILABLE")
	}
	return res.StatusCode, Parse(b)
}
func dial(ctx context.Context, cfg M, path, ticket string) (*websocket.Conn, error) {
	c, e := client(cfg)
	if e != nil {
		return nil, e
	}
	h := http.Header{}
	h.Set("Authorization", "Bearer "+S(Map(cfg["material"]), "token"))
	if ticket != "" {
		h.Set("X-Relay-Ticket", ticket)
	}
	cc, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	conn, _, e := websocket.Dial(cc, "wss"+strings.TrimPrefix(S(cfg, "origin"), "https")+"/relay/v1/"+path, &websocket.DialOptions{HTTPClient: c, HTTPHeader: h})
	if e == nil {
		conn.SetReadLimit(Max)
	}
	return conn, e
}
