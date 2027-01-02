package site

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

type releaseTransport struct {
	body string
	code int
}

func (f *releaseTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	if f.code == 0 {
		return nil, io.ErrUnexpectedEOF
	}
	return &http.Response{StatusCode: f.code, Body: io.NopCloser(strings.NewReader(f.body))}, nil
}

func releaseFixture(t *testing.T, version string, count int) string {
	t.Helper()
	var assets []map[string]any
	for _, suffix := range introPackages[:count] {
		name := "Curio-" + version + "-" + suffix
		assets = append(assets, map[string]any{
			"name": name, "state": "uploaded", "size": 100,
			"browser_download_url": "https://github.com/H-Major/Curio/releases/download/v" + version + "/" + name,
		})
	}
	data, err := json.Marshal(map[string]any{
		"tag_name": "v" + version, "draft": false, "prerelease": false,
		"published_at": "2026-12-30T12:00:00Z", "assets": assets,
	})
	require(t, err)
	return string(data)
}

func TestIntroReleaseCache(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "intro-release")
	s := new(Site)
	transport := &releaseTransport{}
	client := &http.Client{Transport: transport}
	check := func(status int, body, want string) {
		t.Helper()
		transport.code, transport.body = status, body
		s.refreshIntro(t.Context(), client, path)
		if got := s.IntroVersion(); got != want {
			t.Fatalf("got release %s, want %s", got, want)
		}
	}
	check(200, releaseFixture(t, "0.5.13", 6), "0.5.13")
	check(200, releaseFixture(t, "0.5.14", 7), "0.5.13")
	check(200, releaseFixture(t, "1.0.1", 11), "1.0.1")
	next := releaseFixture(t, "1.0.2", 11)
	check(200, releaseFixture(t, "1.0.2", 10), "1.0.1")
	check(200, strings.Replace(next, `"prerelease":false`, `"prerelease":true`, 1), "1.0.1")
	check(200, strings.Replace(next, `"draft":false`, `"draft":true`, 1), "1.0.1")
	check(200, strings.Replace(next, "uploaded", "starter", 1), "1.0.1")
	check(200, strings.Replace(next, "github.com", "invalid.example", 1), "1.0.1")
	check(429, next, "1.0.1")
	check(0, "", "1.0.1")

	// Restart offline. A cancelled context prevents a real request.
	s = new(Site)
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	stop := s.startIntroReleases(ctx, dir)
	stop()
	if s.IntroVersion() != "1.0.1" {
		t.Fatal("last complete release lost after restart")
	}
	check(200, next, "1.0.2")
}

func TestIntroPush(t *testing.T) {
	dir := t.TempDir()
	now := time.Now()
	s := &Site{now: func() time.Time { return now }}
	handler := s.Handler(http.NotFoundHandler())
	key := []byte(strings.Repeat("x", 32))
	keyPath := filepath.Join(dir, "intro-push.key")
	post := func(origin, release string, signedBy []byte, age time.Duration, want int) {
		t.Helper()
		s.current.Store(&environment{Config: Config{Origin: origin, DataDir: dir}})
		body := fmt.Sprintf(`{"sent_at":%d,"release":%s}`, now.Add(-age).Unix(), release)
		r := httptest.NewRequest(http.MethodPost, origin+"/api/release/update", strings.NewReader(body))
		r.Header.Set("Content-Type", "application/json")
		mac := hmac.New(sha256.New, signedBy)
		mac.Write([]byte(body))
		r.Header.Set("X-Curio-Release-Signature", hex.EncodeToString(mac.Sum(nil)))
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		if w.Code != want {
			t.Fatalf("got HTTP %d, want %d", w.Code, want)
		}
	}
	release := releaseFixture(t, "1.0.10", 11)
	initial := s.IntroVersion()
	var hints []string
	s.OnRelease(func(v string) { hints = append(hints, v) })
	post(defaultRelayOrigin, release, key, 0, 404)
	require(t, os.WriteFile(keyPath, []byte(hex.EncodeToString(key)+"\n"), 0600))
	post("https://other.example", release, key, 0, 404)
	post(defaultRelayOrigin, release, []byte("wrong"), 0, 403)
	post(defaultRelayOrigin, release, key, 6*time.Minute, 400)
	post(defaultRelayOrigin, releaseFixture(t, "1.0.10", 10), key, 0, 422)
	if s.IntroVersion() != initial {
		t.Fatal("rejected push changed release")
	}
	post(defaultRelayOrigin, release, key, 0, 204)
	post(defaultRelayOrigin, release, key, 0, 204)
	post(defaultRelayOrigin, releaseFixture(t, "1.0.9", 11), key, 0, 204)

	path := filepath.Join(dir, "intro-release")
	client := &http.Client{Transport: &releaseTransport{body: releaseFixture(t, "1.0.9", 11), code: 200}}
	s.refreshIntro(t.Context(), client, path)
	data, err := os.ReadFile(path)
	require(t, err)
	if len(hints) != 1 || hints[0] != "1.0.10" {
		t.Fatalf("unexpected notifications: %v", hints)
	}
	if string(data) != "1.0.10" || s.IntroVersion() != "1.0.10" {
		t.Fatal("late poll or push overwrote the new release")
	}
}
