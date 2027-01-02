package site

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/cookiejar"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/google/uuid"
	"golang.org/x/crypto/bcrypt"
)

func require(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}
func fixture(t *testing.T, mode string) (*Site, string) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "site.toml")
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	require(t, err)
	addr := ln.Addr().String()
	ln.Close()
	args := []string{"init", "--config", path, "--origin", "https://" + addr, "--auth-mode", mode, "--listen", addr}
	require(t, run(args, nil, io.Discard))
	if run(args, nil, io.Discard) == nil {
		t.Fatal("overwrote site")
	}
	require(t, run([]string{"check", "--config", path}, nil, io.Discard))
	c, err := readConfig(path)
	require(t, err)
	s, err := open(c)
	require(t, err)
	require(t, s.startManagement(path, io.Discard, false))
	t.Cleanup(func() {
		if s != nil {
			require(t, s.Close())
		}
	})
	return s, path
}

func randomEnrollment(invite string) enrollment {
	id := uuid.New()
	name := []byte("user_")
	for _, b := range id {
		name = append(name, 'a'+b%26)
	}
	return enrollment{ID: id.String(), Invite: invite, Username: string(name), Password: secret(32)}
}

func TestEnrollmentRecoveryAndRevocation(t *testing.T) {
	s, _ := fixture(t, "invite_code")
	list, err := s.issue(command{Plan: "default", Count: 1, MaxUses: 2, Batch: "test"})
	require(t, err)
	code := list[0]["code"]
	results := make(chan enrollment, 3)
	var wg sync.WaitGroup
	for range 3 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			req := randomEnrollment(code)
			_, created, err := s.enroll(req, "same")
			if err == nil && created {
				results <- req
			} else if !errors.Is(err, errDenied) {
				t.Errorf("unexpected result %v", err)
			}
		}()
	}
	wg.Wait()
	close(results)
	if len(results) != 2 {
		t.Fatal("wrong redemption count")
	}
	a, b := <-results, <-results
	id, created, err := s.enroll(a, "same")
	require(t, err)
	if created {
		t.Fatal("duplicate enrollment")
	}
	id2, _, err := s.enroll(b, "same")
	require(t, err)
	if id == id2 {
		t.Fatal("shared account")
	}
	altered := a
	altered.Password = secret(32)
	if _, _, err := s.enroll(altered, "same"); err != errConflict {
		t.Fatal("accepted mismatch")
	}
	for range 8 {
		_, _, err = s.enroll(randomEnrollment(code), "same")
	}
	if err != errLimited {
		t.Fatal("missing rate limit")
	}
	_, _, err = s.enroll(a, "same")
	require(t, err)
	listed, err := s.list(command{Batch: "test"})
	require(t, err)
	if len(listed) != 1 || listed[0]["used"] != 2 || listed[0]["code"] != nil {
		t.Fatal("invitation accounting")
	}
	node, _, _, err := s.signIn(loginRequest{Username: a.Username, Password: a.Password, Client: "node"}, Session{}, "127.0.0.1")
	require(t, err)
	other, _, _, err := s.signIn(loginRequest{Username: b.Username, Password: b.Password, Client: "node"}, Session{}, "127.0.0.1")
	require(t, err)
	var revoked []string
	s.OnRevoke(func(id string) { revoked = append(revoked, id) })
	require(t, s.ban(id, true))
	if len(revoked) != 1 || revoked[0] != node.LoginID {
		t.Fatal("wrong revoked login")
	}
	if _, err := s.Login(node.LoginID); err != errLogin {
		t.Fatal("stale login")
	}
	if _, _, _, err := s.signIn(loginRequest{Username: a.Username, Password: a.Password, Client: "node"}, Session{}, "127.0.0.1"); err != errLogin {
		t.Fatal("banned account signed in")
	}
	require(t, s.ban(id, false))
	if _, err := s.Login(node.LoginID); err != errLogin {
		t.Fatal("unban restored revoked login")
	}
	rev, items, err := s.Revocations(id)
	require(t, err)
	if rev != 1 || len(items) != 1 || items[0]["login_id"] != node.LoginID {
		t.Fatal("bad snapshot")
	}
	s2, err := s.Login(other.LoginID)
	require(t, err)
	if s2.AccountID != id2 {
		t.Fatal("unrelated login affected")
	}
	require(t, s.revokeInvite(command{Batch: "test"}))
	plan, err := s.Plan(id2)
	require(t, err)
	if plan.Paused {
		t.Fatal("revoking code suspended existing account")
	}
	require(t, s.revokeInvite(command{Batch: "test", Suspend: true}))
	plan, err = s.Plan(id2)
	require(t, err)
	if !plan.Paused {
		t.Fatal("no suspension")
	}
	_, err = s.Login(other.LoginID)
	require(t, err)
}

func TestUsageBatch(t *testing.T) {
	s, _ := fixture(t, "none")
	id, _, err := s.enroll(randomEnrollment(""), "a")
	require(t, err)
	require(t, s.changePlan(command{ID: id, Slots: 4, Monthly: 200, Rate: 1000}))
	plan, err := s.Plan(id)
	require(t, err)
	if plan.Slots != 4 || plan.MonthlyBytes != 200 || plan.OverageBytesPerSecond != 1000 {
		t.Fatal(plan)
	}
	usage, err := s.Usage(id)
	require(t, err)
	require(t, s.Charge(id, usage.Day, 60, 30))
	month := usage.Day[:7]
	v, err := s.ledger.total(usageKey{id, month})
	require(t, err)
	if v != (amount{60, 30}) {
		t.Fatal("pending bytes missing")
	}
	require(t, s.ledger.flush())
	batch := map[usageKey]amount{{id, month}: {60, 30}}
	require(t, s.ledger.commit(1, batch))
	if s.ledger.commit(3, batch) != errConflict {
		t.Fatal("accepted batch gap")
	}
	require(t, s.Charge(id, usage.Day, 13, 25))
	v, err = s.ledger.total(usageKey{id, month})
	require(t, err)
	if v != (amount{73, 55}) {
		t.Fatal("double charge")
	}
}

type client struct {
	*testing.T
	base             string
	http             *http.Client
	bearer, csrf, id string
}

func (c client) call(path, method string, payload any, want int) map[string]any {
	c.Helper()
	out, _ := c.callWithCookies(path, method, payload, want)
	return out
}

func (c client) callWithCookies(path, method string, payload any, want int) (map[string]any, []*http.Cookie) {
	c.Helper()
	b, err := json.Marshal(payload)
	require(c.T, err)
	req, err := http.NewRequest(method, c.base+prefix+path, bytes.NewReader(b))
	require(c.T, err)
	req.Header.Set("Content-Type", "application/json")
	if c.bearer != "" {
		req.Header.Set("Authorization", "Bearer "+c.bearer)
	}
	if c.http.Jar != nil {
		req.Header.Set("Origin", c.base)
		if c.id != "" {
			req.Header.Set("X-CSRF-Token", c.csrf)
			req.Header.Set("X-Session-Id", c.id)
		}
	}
	res, err := c.http.Do(req)
	require(c.T, err)
	defer res.Body.Close()
	if res.StatusCode != want {
		c.Fatalf("%s expected %d got %d", path, want, res.StatusCode)
	}
	if want == 204 {
		return nil, res.Cookies()
	}
	var out map[string]any
	require(c.T, json.NewDecoder(res.Body).Decode(&out))
	return out, res.Cookies()
}

func TestHTTPSLifecycle(t *testing.T) {
	s, path := fixture(t, "invite_code")
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() {
		done <- s.serve(ctx, path, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			u, ok := SessionOf(r)
			if !ok || r.Header.Get("Authorization") != "" || r.Header.Get("Cookie") != "" {
				http.Error(w, "bad scope", 400)
				return
			}
			jsonResponse(w, 200, map[string]any{"account": u.AccountID, "path": r.URL.Path})
		}))
	}()
	defer func() { cancel(); require(t, <-done) }()
	roots := x509.NewCertPool()
	roots.AddCert(s.current.Load().tls.Certificates[0].Leaf)
	tr := &http.Transport{TLSClientConfig: &tls.Config{RootCAs: roots}}
	defer tr.CloseIdleConnections()
	node := client{T: t, base: s.Config().Origin, http: &http.Client{Transport: tr, Timeout: 3 * time.Second}}
	for i := 0; i < 200; i++ {
		resp, err := node.http.Get(node.base + prefix + "/meta")
		if err == nil {
			resp.Body.Close()
			break
		}
		time.Sleep(5 * time.Millisecond)
	}
	meta := node.call("/meta", "GET", nil, 200)
	if meta["health"] != "ready" || meta["password_login"] != true {
		t.Fatal(meta)
	}
	var cli bytes.Buffer
	require(t, run([]string{"invite", "issue", "--config", path, "--ttl", "7d", "--max-uses", "2"}, nil, &cli))
	var codes []map[string]string
	require(t, json.Unmarshal(cli.Bytes(), &codes))
	ea, eb := randomEnrollment(codes[0]["code"]), randomEnrollment(codes[0]["code"])
	jar, _ := cookiejar.New(nil)
	web := client{T: t, base: node.base, http: &http.Client{Transport: tr, Jar: jar, Timeout: 3 * time.Second}}
	eb.Username = "Test_User"
	eb.Password = strings.Repeat("中", 128)
	node.call("/accounts", "POST", map[string]string{"enrollment_id": uuid.NewString(), "invite_code": ea.Invite}, 422)
	uid := node.call("/accounts", "POST", ea, 201)["relay_account_id"]
	node.call("/accounts", "POST", ea, 200)
	dup := randomEnrollment(ea.Invite)
	dup.Username = strings.ToUpper(ea.Username)
	if node.call("/accounts", "POST", dup, 409)["code"] != "USERNAME_TAKEN" {
		t.Fatal("duplicate name accepted")
	}
	web.call("/accounts", "POST", eb, 403)
	uid2 := node.call("/accounts", "POST", eb, 201)["relay_account_id"]
	web.call("/session", "GET", nil, 401)
	web.call("/sessions", "POST", loginRequest{Client: "web", Username: eb.Username, Password: strings.Repeat("中", 127) + "a"}, 401)
	web.call("/sessions", "POST", loginRequest{Client: "web", Kind: "pass", Credential: secret(32)}, 422)
	if uid == uid2 {
		t.Fatal("duplicate account")
	}
	a := node.call("/sessions", "POST", loginRequest{Username: ea.Username, Password: ea.Password, Client: "node"}, 201)
	node.bearer = a["token"].(string)
	machine := uuid.NewString()
	_, key, err := ed25519.GenerateKey(rand.Reader)
	require(t, err)
	raw, err := x509.CreateCertificateRequest(rand.Reader, &x509.CertificateRequest{DNSNames: []string{"untrusted.invalid"}}, key)
	require(t, err)
	cert := node.call("/direct-certificates", "POST", map[string]string{"csr_der": base64.RawURLEncoding.EncodeToString(raw), "machine_id": machine}, 201)
	parse := func(k string) *x509.Certificate {
		b, err := base64.RawURLEncoding.DecodeString(cert[k].([]any)[0].(string))
		require(t, err)
		v, err := x509.ParseCertificate(b)
		require(t, err)
		return v
	}
	pool := x509.NewCertPool()
	pool.AddCert(parse("roots_der"))
	leaf := parse("chain_der")
	for _, k := range []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth, x509.ExtKeyUsageClientAuth} {
		_, err = leaf.Verify(x509.VerifyOptions{Roots: pool, DNSName: "peer.curio.invalid", KeyUsages: []x509.ExtKeyUsage{k}})
		require(t, err)
	}
	want := fmt.Sprintf("curio://%s/%s/%s/%s", s.SiteID, uid, a["login_id"], machine)
	if len(leaf.URIs) != 1 || leaf.URIs[0].String() != want || len(leaf.DNSNames) != 1 {
		t.Fatal("bad identity")
	}
	node.call("/browser-codes", "POST", struct{}{}, 422)
	code := node.call("/browser-codes", "POST", map[string]string{"target_machine_id": machine}, 201)
	b, cookies := web.callWithCookies("/sessions", "POST", loginRequest{Username: strings.ToLower(eb.Username), Password: eb.Password, Client: "web"}, 201)
	if len(cookies) != 1 || cookies[0].Expires.IsZero() {
		t.Fatal("default login should persist")
	}
	if b["token"] != nil {
		t.Fatal("token exposed")
	}
	web.call("/session/renew", "POST", struct{}{}, 403)
	web.id = b["login_id"].(string)
	web.csrf = b["csrf_token"].(string)
	if web.call("/session/renew", "POST", struct{}{}, 200)["username"] != eb.Username || web.call("/session", "GET", nil, 200)["username"] != eb.Username || a["username"] != ea.Username || b["username"] != eb.Username {
		t.Fatal("missing original username")
	}
	web.call("/bundles/build/assets/entry.js?retry=1", "GET", nil, 200)
	web.call("/bundles/build/assets/entry.js?retry=2", "GET", nil, 422)
	useCode := loginRequest{Kind: "browser_code", Credential: code["code"].(string), Client: "web"}
	handoff := web.call("/sessions", "POST", useCode, 201)
	web.call("/sessions", "POST", useCode, 410)
	if handoff["target_machine_id"] != machine || handoff["relay_account_id"] != uid {
		t.Fatal("lost target")
	}
	other := web
	other.id = handoff["login_id"].(string)
	other.csrf = handoff["csrf_token"].(string)
	ctxPath := "/contexts/" + handoff["context_id"].(string)
	if got := other.call(ctxPath+"/machines", "GET", nil, 200); got["account"] != uid || got["path"] != prefix+"/machines" {
		t.Fatal("broken handoff")
	}
	other.call(ctxPath+"/session", "DELETE", nil, 204)
	other.call(ctxPath+"/machines", "GET", nil, 401)
	if web.call("/machines", "GET", nil, 200)["account"] != uid2 {
		t.Fatal("replaced default session")
	}
	require(t, run([]string{"account", "ban", "--id", uid.(string), "--config", path}, nil, io.Discard))
	node.call("/session", "GET", nil, 401)
	web.call("/session", "GET", nil, 200)
	web.call("/session", "DELETE", nil, 204)
	web.id, web.csrf = "", ""
	login, issued := web.callWithCookies("/sessions", "POST", loginRequest{
		Username: eb.Username, Password: eb.Password, Client: "web", CookieLifetime: "session",
	}, 201)
	web.id, web.csrf = login["login_id"].(string), login["csrf_token"].(string)
	_, renewed := web.callWithCookies("/session/renew", "POST", struct{}{}, 200)
	for _, set := range [][]*http.Cookie{issued, renewed} {
		if len(set) != 1 || !set[0].Expires.IsZero() || set[0].MaxAge != 0 {
			t.Fatal("session-only login should stay temporary through renewal")
		}
	}
	web.call("/session", "DELETE", nil, 204)
	web.call("/session", "GET", nil, 401)
}

func TestSeparateStations(t *testing.T) {
	a, _ := fixture(t, "none")
	b, _ := fixture(t, "static_token")
	e := randomEnrollment("")
	if _, _, err := b.enroll(e, "test"); err != errDenied {
		t.Fatal("token not required")
	}
	_, _, err := a.enroll(e, "test")
	require(t, err)
	_, token, _, err := a.signIn(loginRequest{Username: e.Username, Password: e.Password, Client: "node"}, Session{}, "127.0.0.1")
	require(t, err)
	r := httptest.NewRequest("GET", b.Config().Origin+prefix+"/session", nil)
	r.Header.Set("Authorization", "Bearer "+token)
	if _, err := b.Authenticate(r); err != errLogin {
		t.Fatal("cross-station login")
	}
	req := httptest.NewRequest("POST", a.Config().Origin+prefix+"/sessions", strings.NewReader("{}"))
	req.Header.Set("Origin", b.Config().Origin)
	out := httptest.NewRecorder()
	a.Handler(http.NotFoundHandler()).ServeHTTP(out, req)
	if out.Code != 403 {
		t.Fatal("wrong origin accepted")
	}
}

func TestStrictAdmissionBody(t *testing.T) {
	for _, bad := range []string{`null`, `{}{}`, `{"kind":"pass","kind":"recovery"}`, `{"Kind":"pass"}`, `{"kind":"pass","token":"x"}`} {
		r := httptest.NewRequest("POST", "/", strings.NewReader(bad))
		r.Header.Set("Content-Type", "application/json")
		if decode(r, &loginRequest{}) == nil {
			t.Fatal("accepted invalid input")
		}
	}
}

func TestReloadAndRestart(t *testing.T) {
	path := filepath.Join(t.TempDir(), "site.toml")
	_, err := initialize(path, Config{TLSMode: "proxy", Origin: "https://relay.example.org", AuthMode: "static_token"})
	require(t, err)
	cfg, err := readConfig(path)
	require(t, err)
	invalid := cfg
	invalid.Listen = ":8080"
	if validConfig(invalid) == nil {
		t.Fatal("public cleartext proxy")
	}
	token, err := os.ReadFile(cfg.TokenFile)
	require(t, err)
	s, err := open(cfg)
	require(t, err)
	require(t, s.startManagement(path, io.Discard, false))
	t.Cleanup(func() {
		if s != nil {
			require(t, s.Close())
		}
	})
	e := randomEnrollment("")
	e.SiteToken = strings.TrimSpace(string(token))
	id, _, err := s.enroll(e, "a")
	require(t, err)
	_, _, _, err = s.signIn(loginRequest{Username: e.Username, Password: e.Password, Client: "node"}, Session{}, "127.0.0.1")
	if err != errDenied {
		t.Fatal("missing site token accepted")
	}
	login, _, _, err := s.signIn(loginRequest{Username: e.Username, Password: e.Password, Client: "node", SiteToken: e.SiteToken}, Session{}, "127.0.0.1")
	require(t, err)
	plan, err := s.Plan(id)
	require(t, err)
	if plan.Slots != 3 {
		t.Fatal("unexpected default")
	}
	original, err := os.ReadFile(path)
	require(t, err)
	change := func(from, to string) error {
		t.Helper()
		require(t, os.WriteFile(path, []byte(strings.ReplaceAll(string(original), from, to)), 0600))
		_, err := s.admin(command{Op: "reload"}, path)
		return err
	}
	require(t, change("relay_slots = 3", "relay_slots = 5"))
	if err = change("relay_slots = 3", "relay_slots = 0"); err == nil {
		t.Fatal("invalid reload")
	}
	plan, err = s.Plan(id)
	require(t, err)
	if plan.Slots != 5 {
		t.Fatal("reload not atomic")
	}
	require(t, os.WriteFile(path, original, 0600))
	require(t, s.setPlan(command{ID: "trial", Slots: 1, Monthly: 42, Rate: 100}))
	_, err = s.issue(command{Plan: "trial", MaxUses: 1, Count: 1})
	if err != errConflict {
		t.Fatal("issued an invitation in token mode")
	}
	require(t, s.logout(login, login.LoginID))
	usage, err := s.Usage(id)
	require(t, err)
	require(t, s.Charge(id, usage.Day, 9, 7))
	originalSite := s.SiteID
	require(t, s.Close())
	s, err = open(cfg)
	require(t, err)
	if s.SiteID != originalSite {
		t.Fatal("site identity changed")
	}
	rev, items, err := s.Revocations(id)
	require(t, err)
	if rev != 1 || len(items) != 1 || items[0]["login_id"] != login.LoginID {
		t.Fatal("missing revocation")
	}
	a, err := s.ledger.total(usageKey{id, usage.Day[:7]})
	require(t, err)
	if a != (amount{9, 7}) {
		t.Fatal("accounting not durable")
	}
	day, err := s.ledger.total(usageKey{id, usage.Day})
	require(t, err)
	if day != a {
		t.Fatal("day not durable")
	}
}

func TestNamedAccountRules(t *testing.T) {
	for _, name := range []string{"ab", "___", "a_1", "a-b", "a b", " abc", "中文名", strings.Repeat("a", 33)} {
		if validUsername(name) {
			t.Errorf("accepted %q", name)
		}
	}
	if !validUsername("_A_") || !validUsername(strings.Repeat("a", 32)) || validPassword("1234567") || !validPassword("12345678") || validPassword(strings.Repeat("界", 129)) {
		t.Fatal("username or password bounds")
	}
}

func TestAnonymousAccountUpgrade(t *testing.T) {
	path := filepath.Join(t.TempDir(), "site.toml")
	env, err := initialize(path, Config{TLSMode: "proxy", Origin: "https://relay.example.org", AuthMode: "invite_code"})
	require(t, err)
	s, err := open(env.Config)
	require(t, err)
	defer s.Close()
	siteID := s.SiteID
	_, err = s.db.Exec(adminSchema)
	require(t, err)
	hash, err := bcrypt.GenerateFromPassword([]byte(secret(20)), bcrypt.DefaultCost)
	require(t, err)
	_, err = s.db.Exec("INSERT INTO administrator VALUES(1,'owner',?,NULL,0,1)", hash)
	require(t, err)
	_, err = s.db.Exec(`
        INSERT INTO schema_migrations VALUES(2,1234);
        UPDATE site SET schema_version=2;
        INSERT INTO accounts(id,discovery_tag,plan_id,status,created_at) VALUES('old','tag','default','active',0);
        INSERT INTO invites(id,digest,batch,plan_id,max_uses,used,created_at) VALUES('invite',x'01','','default',2,1,0);
        INSERT INTO enrollments VALUES('old','invite','old',x'01',0);
        INSERT INTO credentials VALUES('pass','old','pass',x'02',0,NULL);
        INSERT INTO logins VALUES('old','old',x'03','node',NULL,'pass',0,1,NULL);
        INSERT INTO browser_codes VALUES(x'01','old',NULL,1,NULL);
        INSERT INTO usage_month VALUES('old','2026-12',1,1,1,1);`)
	require(t, err)
	require(t, s.restore(env.Origin))
	require(t, s.startManagement(path, io.Discard, false))
	require(t, s.restore(env.Origin))
	owner, err := s.owner()
	require(t, err)
	var used, rows int
	require(t, s.db.QueryRow(`SELECT used,(SELECT count(*) FROM accounts) FROM invites WHERE id='invite'`).Scan(&used, &rows))
	if s.SiteID != siteID || owner.Name != "owner" || rows != 0 || used != 1 {
		t.Fatal("upgrade must clear only anonymous user records")
	}
	list, err := s.issue(command{Plan: "default", Count: 1, MaxUses: 1})
	require(t, err)
	name := randomEnrollment(list[0]["code"])
	_, _, err = s.enroll(name, "local")
	require(t, err)
	require(t, s.startManagement(path, io.Discard, false))
	result, err := s.snapshot(adminInput{Section: "users", Q: strings.ToUpper(name.Username)})
	require(t, err)
	users := result["users"].([]map[string]any)
	if len(users) != 1 || users[0]["username"] != name.Username || users[0]["password_hash"] != nil {
		t.Fatal("admin account lookup")
	}
}

func TestDailyQuota(t *testing.T) {
	s, path := fixture(t, "none")
	id, _, err := s.enroll(randomEnrollment(""), "synthetic")
	require(t, err)
	now := time.Date(2027, 1, 30, 23, 59, 59, 0, time.UTC)
	s.now = func() time.Time { return now }
	require(t, s.Charge(id, "2027-01-30", 10, 20))
	require(t, s.ledger.flush())
	removeQuotaSchema(t, s)
	require(t, s.startManagement(path, io.Discard, false))
	require(t, s.restore(s.Config().Origin))
	check := func(today, month, left int64) {
		t.Helper()
		u, err := s.Usage(id)
		require(t, err)
		if u.Today != today || u.Used != month || u.Remaining() != left || u.Summary(0, 0, 0)["overage"] != (left == 0) {
			t.Fatal(u, left)
		}
	}
	check(0, 30, 10000000000-30)
	daily, normal := int64(50), int64(2000)
	require(t, s.setPlan(command{ID: "basic", Slots: 2, Daily: &daily, NormalRate: &normal, Monthly: 100, Rate: 500}))
	_, err = s.mutate("Web", command{Op: "account assign", ID: id, Plan: "basic"}, s.management.revision)
	require(t, err)
	check(0, 30, 50)
	require(t, s.Charge(id, "2027-01-30", 30, 21))
	check(51, 81, 0)
	now = now.Add(time.Second)
	require(t, s.Charge(id, "2027-01-30", 1, 0)) // Previous dispatch finished after midnight.
	check(0, 82, 18)
	require(t, s.Charge(id, "2027-01-31", 10, 8))
	check(18, 100, 0)
	require(t, s.changePlan(command{ID: id, Monthly: 200}))
	check(18, 100, 32)
	zero := int64(0)
	require(t, s.changePlan(command{ID: id, Daily: &zero, NormalRate: &zero}))
	check(18, 100, 100)
	now = now.Add(24 * time.Hour)
	check(0, 0, 200)
}
