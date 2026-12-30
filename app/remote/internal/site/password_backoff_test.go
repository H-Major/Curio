package site

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"
	"time"
)

func TestPasswordBackoffSessions(t *testing.T) {
	s, _ := fixture(t, "none")
	now := time.Now()
	s.now = func() time.Time { return now }
	account := randomEnrollment("")
	account.Username = "Backoff_User"
	_, _, err := s.enroll(account, "192.0.2.1")
	require(t, err)
	handler := s.Handler(http.NotFoundHandler())
	call := func(input loginRequest, peer string, status, wait int) map[string]any {
		t.Helper()
		raw, err := json.Marshal(input)
		require(t, err)
		r := httptest.NewRequest(http.MethodPost, s.Config().Origin+prefix+"/sessions", bytes.NewReader(raw))
		r.RemoteAddr = peer
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("X-Real-IP", "198.51.100.99")
		if input.Client == "web" {
			r.Header.Set("Origin", s.Config().Origin)
		}
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		if w.Code != status {
			t.Fatalf("status = %d, want %d", w.Code, status)
		}
		var result map[string]any
		require(t, json.Unmarshal(w.Body.Bytes(), &result))
		if wait > 0 && (w.Header().Get("Retry-After") != strconv.Itoa(wait) || result["retry_after_ms"] != float64(wait*1000) || result["code"] != "RATE_LIMITED") {
			t.Fatalf("expected %ds retry, got %q and %v", wait, w.Header().Get("Retry-After"), result)
		}
		return result
	}
	valid := loginRequest{Client: "node", Username: account.Username, Password: account.Password}
	signIn := call(valid, "192.0.2.1:1000", 201, 0)
	session, err := s.Login(signIn["login_id"].(string))
	require(t, err)
	code, err := s.browserCode(session, session.LoginID)
	require(t, err)
	wrong := loginRequest{Client: "web", Username: strings.ToLower(account.Username), Password: "wrong password"}
	for i := range 5 {
		call(wrong, fmt.Sprintf("192.0.2.%d:1000", i+10), 401, 0)
	}
	call(valid, "192.0.2.31:1000", 429, 5)
	call(loginRequest{Client: "web", Kind: "browser_code", Credential: code["code"].(string)}, "192.0.2.31:1000", 201, 0)
	now = now.Add(5 * time.Second)
	call(wrong, "192.0.2.31:1000", 401, 0)
	now = now.Add(7500 * time.Millisecond)
	call(valid, "192.0.2.31:1000", 429, 3)
	now = now.Add(2500 * time.Millisecond)
	call(valid, "192.0.2.31:1000", 201, 0)
	call(wrong, "192.0.2.31:1000", 401, 0)
	call(valid, "192.0.2.31:1000", 201, 0)

	// Failures from one IP survive a successful login to a different account
	// and are shared across connection ports and submitted usernames.
	for i, name := range []string{"Unknown_A", "Unknown_B", "Unknown_C", "Unknown_D", "Unknown_E", "Unknown_F", "Unknown_G", "Unknown_H", "Unknown_I", "!"} {
		if i == 7 {
			call(valid, "192.0.2.40:1500", 201, 0)
		}
		wrong.Username = name
		call(wrong, fmt.Sprintf("192.0.2.40:%d", 2000+i), 401, 0)
	}
	call(valid, "192.0.2.40:3000", 429, 5)
	call(valid, "192.0.2.41:3000", 201, 0)
	now = now.Add(15 * time.Minute)
	call(valid, "192.0.2.40:3000", 201, 0)
}

func TestPasswordBackoffConcurrentAttempts(t *testing.T) {
	var backoff passwordBackoff
	now := time.Now()
	checkWait := func(err error, want time.Duration) {
		t.Helper()
		var retry passwordRetryAfter
		if !errors.Is(err, errLimited) || !errors.As(err, &retry) || time.Duration(retry) != want {
			t.Fatalf("wait = %v (%v), want %v", time.Duration(retry), err, want)
		}
	}
	for range 4 {
		finish, err := backoff.begin("account", "192.0.2.10", now)
		require(t, err)
		finish(now, errLogin)
	}
	type attempt struct {
		finish func(time.Time, error)
		err    error
	}
	results := make(chan attempt, 8)
	for i := range cap(results) {
		go func() {
			finish, err := backoff.begin("account", fmt.Sprintf("192.0.2.%d", i+20), now)
			results <- attempt{finish, err}
		}()
	}
	var admitted []func(time.Time, error)
	for range cap(results) {
		result := <-results
		if result.err == nil {
			admitted = append(admitted, result.finish)
			continue
		}
		checkWait(result.err, time.Second)
	}
	if len(admitted) != 1 {
		t.Fatalf("admitted %d concurrent attempts, want 1", len(admitted))
	}
	admitted[0](now, errLogin)
	for _, seconds := range []int{5, 10, 20, 40, 60, 60} {
		wait := time.Duration(seconds) * time.Second
		_, err := backoff.begin("account", "192.0.2.10", now)
		checkWait(err, wait)
		now = now.Add(wait)
		finish, err := backoff.begin("account", "192.0.2.10", now)
		require(t, err)
		finish(now, errBusy)
		finish, err = backoff.begin("account", "192.0.2.10", now)
		require(t, err)
		finish(now, errLogin)
	}
}
