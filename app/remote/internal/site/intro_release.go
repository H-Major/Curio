package site

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

const latestReleaseURL = "https://api.github.com/repos/H-Major/Curio/releases/latest"

var introVersion = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)

var introPackages = [...]string{
	"windows-x64-setup.exe", "windows-x64-portable.zip", "macos-arm64.dmg",
	"linux-amd64.deb", "linux-x86_64.AppImage", "linux-x86_64.tar.gz",
}

type githubRelease struct {
	Tag         string    `json:"tag_name"`
	Draft       *bool     `json:"draft"`
	Prerelease  *bool     `json:"prerelease"`
	PublishedAt time.Time `json:"published_at"`
	Assets      []struct {
		Name  string `json:"name"`
		State string `json:"state"`
		Size  int64  `json:"size"`
		URL   string `json:"browser_download_url"`
	} `json:"assets"`
}

// Never forward arbitrary release metadata or asset URLs to the page.
func (r githubRelease) completeVersion() string {
	version, ok := strings.CutPrefix(r.Tag, "v")
	if !ok || !introVersion.MatchString(version) || r.Draft == nil || *r.Draft ||
		r.Prerelease == nil || *r.Prerelease || r.PublishedAt.IsZero() {
		return ""
	}
	for _, suffix := range introPackages {
		name := "Curio-" + version + "-" + suffix
		url := "https://github.com/H-Major/Curio/releases/download/" + r.Tag + "/" + name
		found := false
		for _, asset := range r.Assets {
			if asset.Name != name {
				continue
			}
			if found || asset.State != "uploaded" || asset.Size <= 0 || asset.URL != url {
				return ""
			}
			found = true
		}
		if !found {
			return ""
		}
	}
	return version
}

func (s *Site) IntroVersion() string {
	if version := s.intro.Load(); version != nil {
		return *version
	}
	// Known complete public release for a first start without GitHub access.
	// A build version can refer to unpublished packages.
	return "0.4.9"
}

func (s *Site) refreshIntro(ctx context.Context, client *http.Client, path string) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, latestReleaseURL, nil)
	if err != nil {
		return
	}
	req.Header.Set("User-Agent", "Curio-Relay")
	resp, err := client.Do(req)
	if err != nil {
		return
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return
	}
	data, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	var release githubRelease
	if err != nil || json.Unmarshal(data, &release) != nil {
		return
	}
	version := release.completeVersion()
	if version == "" || version == s.IntroVersion() {
		return
	}
	if replaceFile(path, []byte(version)) == nil {
		s.intro.Store(&version)
	}
}

func (s *Site) startIntroReleases(parent context.Context, dir string) func() {
	path := filepath.Join(dir, "intro-release")
	if data, err := os.ReadFile(path); err == nil && introVersion.Match(data) {
		version := string(data)
		s.intro.Store(&version)
	}
	ctx, cancel := context.WithCancel(parent)
	done := make(chan struct{})
	go func() {
		defer close(done)
		client := &http.Client{
			Timeout:       20 * time.Second,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		}
		ticker := time.NewTicker(10 * time.Minute)
		defer ticker.Stop()
		for {
			s.refreshIntro(ctx, client, path)
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
			}
		}
	}()
	return func() { cancel(); <-done }
}
