package site

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"path/filepath"
	"strings"
	"testing"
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
	check(200, releaseFixture(t, "1.0.1", 6), "1.0.1")
	next := releaseFixture(t, "1.0.2", 6)
	check(200, releaseFixture(t, "1.0.2", 5), "1.0.1")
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
