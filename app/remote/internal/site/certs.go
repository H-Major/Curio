package site

import (
	"crypto"
	"crypto/ecdsa"
	"crypto/ed25519"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"encoding/hex"
	"encoding/pem"
	"errors"
	"math/big"
	"net"
	"net/url"
	"path/filepath"
	"time"

	"golang.org/x/crypto/acme/autocert"
)

func serial() *big.Int {
	var b [16]byte
	rand.Read(b[:])
	b[0] |= 1
	return new(big.Int).SetBytes(b[:])
}

// Never reuse the public HTTPS certificate to authorize a direct peer.
func createPair(certPath, keyPath, name string, authority bool) error {
	var key crypto.Signer
	var err error
	if authority {
		_, key, err = ed25519.GenerateKey(rand.Reader)
	} else {
		// Chromium's TLS stack requires a browser-compatible server key.
		key, err = ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	}
	if err != nil {
		return err
	}
	now := time.Now().UTC()
	leaf := &x509.Certificate{SerialNumber: serial(), Subject: pkix.Name{CommonName: name},
		NotBefore: now.Add(-5 * time.Minute), NotAfter: now.AddDate(1, 0, 0), KeyUsage: x509.KeyUsageDigitalSignature,
		BasicConstraintsValid: true}
	if authority {
		leaf.IsCA = true
		leaf.MaxPathLenZero = true
		leaf.KeyUsage = x509.KeyUsageCertSign | x509.KeyUsageCRLSign
		leaf.NotAfter = now.AddDate(10, 0, 0)
	} else {
		leaf.ExtKeyUsage = []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}
		if ip := net.ParseIP(name); ip != nil {
			leaf.IPAddresses = []net.IP{ip}
		} else {
			leaf.DNSNames = []string{name}
		}
	}
	der, err := x509.CreateCertificate(rand.Reader, leaf, leaf, key.Public(), key)
	if err != nil {
		return err
	}
	pk, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		return err
	}
	if err = writeNew(keyPath, pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: pk})); err != nil {
		return err
	}
	return writeNew(certPath, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}))
}

func loadPair(cert, key string) (tls.Certificate, error) {
	if err := privateFile(key); err != nil {
		return tls.Certificate{}, err
	}
	pair, err := tls.LoadX509KeyPair(cert, key)
	if err != nil {
		return tls.Certificate{}, err
	}
	pair.Leaf, err = x509.ParseCertificate(pair.Certificate[0])
	if err != nil {
		return tls.Certificate{}, err
	}
	now := time.Now()
	if now.Before(pair.Leaf.NotBefore) || !now.Before(pair.Leaf.NotAfter) {
		return tls.Certificate{}, errors.New("certificate expired or not yet valid")
	}
	return pair, nil
}

func (s *Site) loadCA(dir string) error {
	pair, err := loadPair(filepath.Join(dir, "direct-ca.pem"), filepath.Join(dir, "direct-ca.key"))
	if err != nil {
		return err
	}
	if !pair.Leaf.IsCA || pair.Leaf.Subject.CommonName != s.SiteID || pair.Leaf.CheckSignatureFrom(pair.Leaf) != nil {
		return errors.New("direct CA and site identity do not match")
	}
	s.ca = pair
	return nil
}

func (s *Site) signDirect(u Session, machine, csr string) (map[string]any, error) {
	raw, err := base64.RawURLEncoding.Strict().DecodeString(csr)
	if err != nil || len(raw) > 4096 || !validID(machine) {
		return nil, errInvalid
	}
	request, err := x509.ParseCertificateRequest(raw)
	if err != nil || request.PublicKeyAlgorithm != x509.Ed25519 || request.CheckSignature() != nil {
		return nil, errInvalid
	}
	var tag string
	now := s.now().UTC()
	err = s.db.QueryRow(`SELECT discovery_tag FROM accounts a JOIN logins l ON a.id=l.account_id
        WHERE l.id=? AND a.id=? AND l.client='node' AND a.status<>'banned' AND l.revoked_at IS NULL AND l.expires_at>?`, u.LoginID, u.AccountID, now.Unix()).Scan(&tag)
	if err != nil {
		return nil, errLogin
	}
	expiry := u.ExpiresAt
	if expiry.After(s.ca.Leaf.NotAfter) {
		expiry = s.ca.Leaf.NotAfter
	}
	if !now.Before(expiry) {
		return nil, errBusy
	}
	identity := url.URL{Scheme: "curio", Host: s.SiteID, Path: "/" + u.AccountID + "/" + u.LoginID + "/" + machine}
	peer := &x509.Certificate{SerialNumber: serial(), DNSNames: []string{"peer.curio.invalid"},
		URIs: []*url.URL{&identity}, NotBefore: now.Add(-time.Minute), NotAfter: expiry,
		KeyUsage: x509.KeyUsageDigitalSignature, BasicConstraintsValid: true,
		ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth, x509.ExtKeyUsageServerAuth}}
	der, err := x509.CreateCertificate(rand.Reader, peer, s.ca.Leaf, request.PublicKey, s.ca.PrivateKey)
	if err != nil {
		return nil, err
	}
	encode := base64.RawURLEncoding.EncodeToString
	return map[string]any{"chain_der": []string{encode(der)}, "roots_der": []string{encode(s.ca.Leaf.Raw)}, "discovery_tag": tag, "expires_at": expiry}, nil
}

func publicTLS(c Config, host string) (*tls.Config, error) {
	switch c.TLSMode {
	case "proxy":
		return nil, nil
	case "acme":
		if net.ParseIP(host) != nil {
			return nil, errInvalid
		}
		manager := autocert.Manager{Prompt: autocert.AcceptTOS, HostPolicy: autocert.HostWhitelist(host), Cache: autocert.DirCache(filepath.Join(c.DataDir, "acme"))}
		cfg := manager.TLSConfig()
		cfg.MinVersion = tls.VersionTLS12
		return cfg, nil
	case "files", "self_signed":
		pair, err := loadPair(c.CertFile, c.KeyFile)
		if err != nil {
			return nil, err
		}
		if err := pair.Leaf.VerifyHostname(host); err != nil {
			return nil, err
		}
		return &tls.Config{MinVersion: tls.VersionTLS12, Certificates: []tls.Certificate{pair}}, nil
	}
	return nil, errInvalid
}

func (e *environment) fingerprint() string {
	if e.tls == nil || len(e.tls.Certificates) == 0 {
		return ""
	}
	sum := sha256.Sum256(e.tls.Certificates[0].Certificate[0])
	return hex.EncodeToString(sum[:])
}
