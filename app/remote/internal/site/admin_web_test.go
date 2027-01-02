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
	invalid := command{Op: "token enable"}
	if _, err = s.apply(adminInput{Command: invalid, Revision: &revision}); err == nil {
		t.Fatal("missing token accepted")
	}
	daily, normal := int64(60), int64(1500)
	apply(command{Op: "default plan", Daily: &daily, NormalRate: &normal, Slots: 9, Monthly: 1000, Rate: 500})
	cfg, err := readConfig(path)
	require(t, err)
	if p, err := s.Plan(id); err != nil || p.Slots != 9 || p.DailyBytes != daily || p.NormalBytesPerSecond != normal || cfg.Plan != p {
		t.Fatal("configuration diverged")
	}
	require(t, s.Charge(id, s.now().UTC().Format(time.DateOnly), 20, 50))
	for _, section := range []string{"overview", "invites", "users", "settings", "audit", "plans", "live"} {
		snap, err := s.snapshot(adminInput{Section: section})
		require(t, err)
		data, err := json.Marshal(snap)
		require(t, err)
		if bytes.Contains(data, []byte(code["code"])) || section == "audit" && bytes.Contains(data, []byte(issue.Note)) {
			t.Fatal("unexpected audit or snapshot content")
		}
		if section == "users" {
			user := snap["users"].([]map[string]any)[0]
			if user["daily"] != daily || user["normalRate"] != normal || user["today"] != int64(70) {
				t.Fatal("daily snapshot")
			}
		}
		if section == "overview" && snap["monthly"] != int64(70) {
			t.Fatal("monthly total")
		}
	}
}

func TestLimitedRegistration(t *testing.T) {
	path := filepath.Join(t.TempDir(), "site.toml")
	_, err := initialize(path, Config{TLSMode: "proxy", Origin: "https://relay.example.org", AuthMode: "invite_code"})
	require(t, err)
	initial, err := readConfig(path)
	require(t, err)
	s, err := open(initial)
	require(t, err)
	defer func() {
		if s != nil {
			require(t, s.Close())
		}
	}()
	require(t, s.startManagement(path, io.Discard, false))
	change := func(c command) error {
		r := s.management.revision
		_, err := s.apply(adminInput{Revision: &r, Command: c})
		return err
	}
	openRound := func(count int) error {
		return change(command{Op: "registration open", Count: count, Plan: "custom"})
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
		if openRound(n) != errInvalid {
			t.Fatal("missing or negative count accepted")
		}
	}
	require(t, s.setPlan(command{ID: "custom", Slots: 1, Monthly: 100, Rate: 10}))
	codes, err := s.issue(command{Count: 1, MaxUses: 2, Plan: "default"})
	require(t, err)
	code := codes[0]["code"]
	require(t, openRound(3))
	opened := s.management.revision
	if openRound(99) != errConflict {
		t.Fatal("changed an active round")
	}
	assertPlan := func(id, plan, invite string) {
		t.Helper()
		var gotPlan, gotInvite string
		require(t, s.db.QueryRow(`SELECT plan_id,coalesce(invite_id,'') FROM accounts a JOIN enrollments e ON e.account_id=a.id WHERE a.id=?`, id).Scan(&gotPlan, &gotInvite))
		if gotPlan != plan || gotInvite != invite {
			t.Fatalf("got %s / %s", gotPlan, gotInvite)
		}
	}
	require(t, change(command{Op: "default plan", Slots: 4, Monthly: 1234, Rate: 123}))
	if change(command{Op: "token enable"}) != errConflict || change(command{Op: "registration update", Plan: "missing"}) != errInvalid {
		t.Fatal("invalid registration change")
	}
	invited := randomEnrollment(code)
	id, _, err := s.enroll(invited, "invite")
	require(t, err)
	assertPlan(id, "default", codes[0]["id"])
	if _, _, err := s.enroll(randomEnrollment("invalid"), "invalid"); err != errDenied {
		t.Fatal(err)
	}
	check(3, 3, "none")
	first := randomEnrollment("")
	free, _, err := s.enroll(first, "free")
	require(t, err)
	replay, created, err := s.enroll(first, "retry")
	require(t, err)
	if replay != free || created {
		t.Fatal("duplicate registration")
	}
	first.Invite = code
	if _, _, err := s.enroll(first, "changed"); err != errConflict {
		t.Fatal("changed retry accepted")
	}
	dup := randomEnrollment("")
	dup.Username = invited.Username
	if _, _, err := s.enroll(dup, "dup"); err != errUsernameTaken {
		t.Fatal(err)
	}
	require(t, change(command{Op: "registration update", Plan: "default"}))
	check(3, 2, "none")
	next, _, err := s.enroll(randomEnrollment(""), "new")
	require(t, err)
	assertPlan(next, "default", "")
	assertPlan(free, "custom", "")
	check(3, 1, "none")
	closeRound := adminInput{Revision: &opened, Command: command{Op: "registration close"}}
	_, err = s.apply(closeRound)
	require(t, err)
	check(0, 0, "invite_code")
	require(t, openRound(1))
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
	require(t, openRound(2))
	_, _, err = s.enroll(randomEnrollment(""), "beforeRestart")
	require(t, err)
	require(t, s.Close())
	cfg, err := readConfig(path)
	require(t, err)
	s, err = open(cfg)
	require(t, err)
	require(t, s.startManagement(path, io.Discard, false))
	check(2, 1, "none")
	d, err := s.snapshot(adminInput{Section: "plans"})
	require(t, err)
	if d["registrationPlan"] != "custom" || cfg.Plan.Slots != 4 {
		t.Fatal("lost registration or quota")
	}
	cfg = s.Config()
	cfg.AuthMode = "none"
	require(t, s.configure(cfg))
	if openRound(1) != errConflict {
		t.Fatal("allowed a round outside invitation mode")
	}
	cfg.AuthMode = "invite_code"
	require(t, s.configure(cfg))
	check(0, 0, "invite_code")
}

func TestRegistrationMigrationAndUnlimited(t *testing.T) {
	s, path := fixture(t, "static_token")
	apply := func(c command) {
		t.Helper()
		r := s.management.revision
		_, err := s.apply(adminInput{Revision: &r, Command: c})
		require(t, err)
	}
	apply(command{Op: "token disable"})
	apply(command{Op: "plan set", ID: "basic", Slots: 1, Monthly: 100, Rate: 10})
	codes, err := s.issue(command{Plan: "default", Count: 1, MaxUses: 2})
	require(t, err)
	first, _, err := s.enroll(randomEnrollment(codes[0]["code"]), "first")
	require(t, err)
	removeQuotaSchema(t, s)
	_, err = s.db.Exec(`ALTER TABLE site DROP COLUMN registration_plan;
 ALTER TABLE enrollments DROP COLUMN legacy_ignore_invite;
 DELETE FROM schema_migrations WHERE version>=5;
 UPDATE site SET schema_version=4,registration_total=100,registration_left=32;`)
	require(t, err)
	require(t, s.restore(s.Config().Origin))
	require(t, s.startManagement(path, io.Discard, false))
	d, err := s.snapshot(adminInput{Section: "overview"})
	require(t, err)
	if d["registrationLeft"] != 32 || d["registrationTotal"] != 100 || d["registrationPlan"] != "default" {
		t.Fatal("migration lost round")
	}
	apply(command{Op: "registration close"})
	apply(command{Op: "registration open", Unlimited: true, Plan: "basic"})
	cfg, err := readConfig(path)
	require(t, err)
	if cfg.AuthMode != "none" || cfg.OpenPlan != "basic" {
		t.Fatal("open plan not persisted")
	}
	if _, _, err := s.enroll(randomEnrollment("invalid"), "bad"); err != errDenied {
		t.Fatal("unexpected fallback")
	}
	free, _, err := s.enroll(randomEnrollment(""), "free")
	require(t, err)
	second, _, err := s.enroll(randomEnrollment(codes[0]["code"]), "second")
	require(t, err)
	apply(command{Op: "registration update", Plan: "default"})
	var n int
	require(t, s.db.QueryRow(`SELECT count(*) FROM accounts WHERE (id IN (?,?) AND plan_id='default') OR (id=? AND plan_id='basic')`, first, second, free).Scan(&n))
	if n != 3 {
		t.Fatal("registration plan mismatch")
	}
	if _, _, err := s.enroll(randomEnrollment(codes[0]["code"]), "used"); err != errDenied {
		t.Fatal("lost use count")
	}
	apply(command{Op: "registration close"})
	apply(command{Op: "token enable"})
	if s.Config().AuthMode != "static_token" {
		t.Fatal("token mode not restored")
	}
}

func TestAdminCustomInvitation(t *testing.T) {
	s, path := fixture(t, "invite_code")
	require(t, s.startManagement(path, io.Discard, false))
	revision := int64(0)
	issue := func(code *string, count int) (any, error) {
		return s.apply(adminInput{Revision: &revision, Command: command{Op: "invite issue", Plan: "default", MaxUses: 1, Count: count, CustomCode: code}})
	}
	for _, v := range []string{"", "  ", "a\nb", strings.Repeat("🎉", 129)} {
		if _, err := issue(&v, 1); !errors.Is(err, errInvalid) {
			t.Fatalf("invalid code: %v", err)
		}
	}
	code := "欢迎 Ab🎉" + strings.Repeat("星", 122)
	padded := "　" + code + " "
	if _, err := issue(&padded, 2); !errors.Is(err, errInvalid) {
		t.Fatalf("custom batch: %v", err)
	}
	result, err := issue(&padded, 1)
	require(t, err)
	issued := result.([]map[string]string)[0]
	if issued["code"] != code {
		t.Fatal("unexpected code")
	}
	_, _, err = s.enroll(randomEnrollment(code), "local")
	require(t, err)
	revision += 2
	_, err = s.apply(adminInput{Revision: &revision, Command: command{Op: "invite revoke", ID: issued["id"]}})
	require(t, err)
	revision++
	if _, err = issue(&code, 1); !errors.Is(err, errInviteTaken) {
		t.Fatalf("duplicate: %v", err)
	}
	batch, err := issue(nil, 2)
	require(t, err)
	random := batch.([]map[string]string)
	if len(random) != 2 || random[0]["code"] == random[1]["code"] {
		t.Fatal("invalid random batch")
	}
}
