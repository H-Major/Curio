package site

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestAdminLifecycle(t *testing.T) {
	s, path := fixture(t, "none")
	account, _, err := s.enroll(randomEnrollment(""), "local")
	require(t, err)
	var log bytes.Buffer
	start := func() { t.Helper(); require(t, s.startManagement(path, &log, false)) }
	start()
	file, err := os.ReadFile(s.keyFile())
	require(t, err)
	start()
	claim := func(action string) string {
		t.Helper()
		v, err := s.localOperation(command{Op: "admin " + action}, path)
		require(t, err)
		return v.(map[string]string)["key"]
	}
	key := claim("claim")
	if key != string(file) || strings.Contains(log.String(), key) {
		t.Fatal("noninteractive key delivery")
	}
	start()
	if _, err := s.localOperation(command{Op: "admin claim"}, path); err == nil {
		t.Fatal("duplicate claim")
	}
	if _, err := os.Stat(s.keyFile()); !os.IsNotExist(err) {
		t.Fatal("pending material not removed")
	}
	handler := s.Handler(http.NotFoundHandler())
	post := func(op, token string, input adminInput) (int, string) {
		body, _ := json.Marshal(input)
		r := httptest.NewRequest("POST", s.Config().Origin+"/admin/api/"+op, bytes.NewReader(body))
		r.Header.Set("Origin", s.Config().Origin)
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("X-Curio-Admin", token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		var response struct{ Token string }
		json.Unmarshal(w.Body.Bytes(), &response)
		return w.Code, response.Token
	}
	in := adminInput{Name: "owner", Password: secret(20), Key: key}
	clock := time.Now().Add(25 * time.Hour)
	s.now = func() time.Time { return clock }
	if status, _ := post("register", "", in); status != 403 {
		t.Fatal("expired key")
	}
	next := claim("reissue")
	if status, _ := post("register", "", in); status != 403 {
		t.Fatal("old key")
	}
	in.Key = next
	_, err = s.db.Exec("CREATE TRIGGER fail_admin BEFORE UPDATE ON administrator BEGIN SELECT RAISE(ABORT,'stop'); END;")
	require(t, err)
	if status, _ := post("register", "", in); status != 503 {
		t.Fatal("registration did not fail")
	}
	_, err = s.db.Exec("DROP TRIGGER fail_admin")
	require(t, err)
	results := make(chan string, 2)
	for range 2 {
		go func() { _, token := post("register", "", in); results <- token }()
	}
	a, b := <-results, <-results
	if (a == "") == (b == "") {
		t.Fatal("expected exactly one registration")
	}
	token := a + b
	if _, err = s.localOperation(command{Op: "admin reissue"}, path); err == nil {
		t.Fatal("registration reopened")
	}
	if _, err = s.Plan(account); err != nil {
		t.Fatal("old account missing")
	}
	snapshot := adminInput{Section: "overview"}
	if code, _ := post("snapshot", key, snapshot); code != 401 {
		t.Fatal("ordinary identity admitted")
	}
	if code, _ := post("snapshot", token, snapshot); code != 200 {
		t.Fatal(code)
	}
	clock = clock.Add(29 * time.Minute)
	if code, _ := post("snapshot", token, snapshot); code != 200 {
		t.Fatal(code)
	}
	clock = clock.Add(time.Minute)
	if code, _ := post("snapshot", token, snapshot); code != 401 {
		t.Fatal("background read renewed session")
	}
	_, token = post("login", "", in)
	if token == "" {
		t.Fatal("login failed")
	}
	if code, _ := post("password", token, adminInput{Password: in.Password, NewPassword: secret(20)}); code != 200 {
		t.Fatal(code)
	}
	if code, _ := post("snapshot", token, snapshot); code != 401 {
		t.Fatal("password change kept session")
	}
	_, err = s.localOperation(command{Op: "admin reset", Password: in.Password}, path)
	require(t, err)
	start()
	if code, _ := post("login", "", in); code != 200 {
		t.Fatal("recovery failed")
	}
	if _, err = s.db.Exec("DELETE FROM administrator"); err != nil {
		t.Fatal(err)
	}
	if s.restore(s.Config().Origin) == nil {
		t.Fatal("missing admin accepted")
	}
}

func TestAdminSharedOperations(t *testing.T) {
	s, path := fixture(t, "invite_code")
	require(t, s.startManagement(path, io.Discard, false))
	revision := int64(0)
	apply := func(c command) any {
		t.Helper()
		value, err := s.apply(adminInput{Command: c, Revision: &revision})
		require(t, err)
		revision++
		return value
	}
	issue := command{Op: "invite issue", Plan: "default", Count: 1, MaxUses: 1, Note: "private note"}
	code := apply(issue).([]map[string]string)[0]
	id, _, err := s.enroll(randomEnrollment(code["code"]), "local")
	require(t, err)
	if _, err = s.apply(adminInput{Command: issue, Revision: &revision}); !errors.Is(err, errConflict) {
		t.Fatal("did not notice enrollment")
	}
	revision++
	apply(command{Op: "invite revoke", ID: code["id"], Suspend: true})
	if p, err := s.Plan(id); err != nil || !p.Paused {
		t.Fatal("account not paused")
	}
	apply(command{Op: "account restore", ID: id})
	apply(command{Op: "account plan", ID: id, Slots: 5})
	apply(command{Op: "account assign", ID: id, Plan: "default"})
	_, err = s.localOperation(command{Op: "account ban", ID: id}, path)
	require(t, err)
	if _, err = s.apply(adminInput{Command: issue, Revision: &revision}); !errors.Is(err, errConflict) {
		t.Fatal("missed CLI revision")
	}
	revision++
	apply(command{Op: "account unban", ID: id})
	invalid := command{Op: "configure", Plan: "static_token", Slots: 9, Monthly: 1000, Rate: 500}
	if _, err = s.apply(adminInput{Command: invalid, Revision: &revision}); err == nil {
		t.Fatal("missing token accepted")
	}
	invalid.Plan = "invite_code"
	apply(invalid)
	cfg, err := readConfig(path)
	require(t, err)
	if p, err := s.Plan(id); err != nil || p.Slots != 9 || cfg.Plan != p {
		t.Fatal("configuration diverged")
	}
	require(t, s.Charge(id, s.now().UTC().Format("2006-01"), 20, 50))
	for _, section := range []string{"overview", "invites", "users", "settings", "audit", "plans", "live"} {
		snap, err := s.snapshot(adminInput{Section: section})
		require(t, err)
		data, err := json.Marshal(snap)
		require(t, err)
		if bytes.Contains(data, []byte(code["code"])) || section == "audit" && bytes.Contains(data, []byte(issue.Note)) {
			t.Fatal("unexpected audit or snapshot content")
		}
		if section == "overview" && snap["monthly"] != int64(70) {
			t.Fatal("monthly total")
		}
	}
}

func TestLimitedRegistration(t *testing.T) {
	path := filepath.Join(t.TempDir(), "site.toml")
	env, err := initialize(path, Config{TLSMode: "proxy", Origin: "https://relay.example.org", AuthMode: "invite_code"})
	require(t, err)
	s, err := open(env.Config)
	require(t, err)
	defer func() {
		if s != nil {
			require(t, s.Close())
		}
	}()
	require(t, s.startManagement(path, io.Discard, false))
	apply := func(op string, count int) error {
		r := s.management.revision
		_, err := s.apply(adminInput{Revision: &r, Command: command{Op: op, Count: count}})
		return err
	}
	check := func(total, left int, mode string) {
		t.Helper()
		d, err := s.snapshot(adminInput{Section: "invites"})
		require(t, err)
		meta, err := s.meta()
		require(t, err)
		if d["registrationTotal"] != total || d["registrationLeft"] != left || meta["auth_mode"] != mode {
			t.Fatalf("got %v/%v, mode %v", d["registrationLeft"], d["registrationTotal"], meta["auth_mode"])
		}
	}
	check(0, 0, "invite_code")
	for _, n := range []int{-1, 0} {
		if apply("registration open", n) != errInvalid {
			t.Fatal("missing or negative count accepted")
		}
	}
	require(t, s.setPlan(command{ID: "custom", Slots: 1, Monthly: 100, Rate: 10}))
	codes, err := s.issue(command{Count: 1, MaxUses: 1, Plan: "custom"})
	require(t, err)
	code := codes[0]["code"]
	require(t, apply("registration open", 3))
	opened := s.management.revision
	if apply("registration open", 99) != errConflict {
		t.Fatal("changed an active round")
	}
	old := randomEnrollment(code)
	id, _, err := s.enroll(old, "legacy")
	require(t, err)
	old.Invite = ""
	replay, created, err := s.enroll(old, "legacy")
	require(t, err)
	if replay != id || created {
		t.Fatal("retry created another account")
	}
	var defaults int
	require(t, s.db.QueryRow(`SELECT count(*) FROM accounts a JOIN enrollments e ON e.account_id=a.id
		WHERE a.id=? AND plan_id='default' AND invite_id IS NULL`, id).Scan(&defaults))
	if defaults != 1 {
		t.Fatal("old form applied invitation")
	}
	dup := randomEnrollment("invalid")
	dup.Username = old.Username
	if _, _, err := s.enroll(dup, "legacy"); err != errUsernameTaken {
		t.Fatal(err)
	}
	check(3, 2, "none")
	_, _, err = s.enroll(randomEnrollment("invalid"), "legacy")
	require(t, err)
	check(3, 1, "none")
	closeRound := adminInput{Revision: &opened, Command: command{Op: "registration close"}}
	_, err = s.apply(closeRound)
	require(t, err)
	check(3, 0, "invite_code")
	require(t, apply("registration open", 1))
	if _, err := s.apply(closeRound); err != errConflict {
		t.Fatal("stale close affected the new round")
	}
	results := make(chan error, 2)
	for range 2 {
		go func() {
			_, _, err := s.enroll(randomEnrollment(""), "concurrent")
			results <- err
		}()
	}
	a, b := <-results, <-results
	if !(a == nil && b == errDenied || b == nil && a == errDenied) {
		t.Fatalf("last place: %v, %v", a, b)
	}
	check(1, 0, "invite_code")
	_, _, err = s.enroll(randomEnrollment(code), "after")
	require(t, err)
	require(t, apply("registration open", 2))
	_, _, err = s.enroll(randomEnrollment(""), "beforeRestart")
	require(t, err)
	require(t, s.Close())
	s, err = open(env.Config)
	require(t, err)
	require(t, s.startManagement(path, io.Discard, false))
	check(2, 1, "none")
	cfg := s.Config()
	cfg.AuthMode = "none"
	require(t, s.configure(cfg))
	if apply("registration open", 1) != errConflict {
		t.Fatal("allowed a round outside invitation mode")
	}
	cfg.AuthMode = "invite_code"
	require(t, s.configure(cfg))
	check(2, 0, "invite_code")
}
