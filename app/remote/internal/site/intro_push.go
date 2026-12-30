package site

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const defaultRelayOrigin = "https://relay.curio.net.cn"

// The dedicated key never grants access to site management or user sessions.
// Read it on demand so rotation and removal don't require restarting the relay.
func (s *Site) pushIntro(w http.ResponseWriter, r *http.Request, env *environment) {
	path := filepath.Join(env.DataDir, "intro-push.key")
	if env.Origin != defaultRelayOrigin || r.Method != http.MethodPost ||
		r.URL.RawQuery != "" || r.URL.RawPath != "" || privateFile(path) != nil {
		http.NotFound(w, r)
		return
	}
	if !s.limits.allow("release", env.peer(r), 10, 10, s.now()) {
		w.WriteHeader(http.StatusTooManyRequests)
		return
	}
	raw, err := os.ReadFile(path)
	key, decodeErr := hex.DecodeString(strings.TrimSpace(string(raw)))
	if err != nil || decodeErr != nil || len(key) != 32 {
		w.WriteHeader(http.StatusServiceUnavailable)
		return
	}
	const header = "X-Curio-Release-Signature"
	signature, err := hex.DecodeString(r.Header.Get(header))
	if len(r.Header.Values(header)) != 1 || err != nil || len(signature) != sha256.Size {
		w.WriteHeader(http.StatusForbidden)
		return
	}
	if r.Header.Get("Content-Type") != "application/json" {
		w.WriteHeader(http.StatusUnsupportedMediaType)
		return
	}
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 64<<10))
	if err != nil {
		w.WriteHeader(http.StatusBadRequest)
		return
	}
	mac := hmac.New(sha256.New, key)
	mac.Write(body)
	if !hmac.Equal(mac.Sum(nil), signature) {
		w.WriteHeader(http.StatusForbidden)
		return
	}
	var push struct {
		SentAt  int64         `json:"sent_at"`
		Release githubRelease `json:"release"`
	}
	if json.Unmarshal(body, &push) != nil || s.now().Sub(time.Unix(push.SentAt, 0)).Abs() > 5*time.Minute {
		w.WriteHeader(http.StatusBadRequest)
		return
	}
	version := push.Release.completeVersion()
	if version == "" {
		w.WriteHeader(http.StatusUnprocessableEntity)
		return
	}
	if s.storeIntro(filepath.Join(env.DataDir, "intro-release"), version) != nil {
		w.WriteHeader(http.StatusServiceUnavailable)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
