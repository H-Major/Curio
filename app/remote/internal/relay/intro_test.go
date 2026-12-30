package relay

import (
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestIntroSwitch(t *testing.T) {
	data := t.TempDir()
	version := "1.2.3"
	get := func(path string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		static(w, httptest.NewRequest("GET", path, nil), data, version)
		return w
	}
	embedded := get("/connect")
	original := get("/")
	dir := filepath.Join(data, "intro")
	const asset = "/intro/1234567890abcdef/assets/main.js"
	if err := os.MkdirAll(filepath.Dir(filepath.Join(data, asset)), 0700); err != nil {
		t.Fatal(err)
	}
	for path, content := range map[string]string{filepath.Join(dir, "index.html"): "<title>build</title>", filepath.Join(data, asset): "script"} {
		if err := os.WriteFile(path, []byte(content), 0600); err != nil {
			t.Fatal(err)
		}
	}
	first := get("/")
	if first.Body.String() != `<title data-curio-release="1.2.3">Curio·v1.2.3</title>` {
		t.Fatalf("unexpected release: %s", first.Body)
	}
	version = "1.2.4"
	if get("/index.html").Header().Get("ETag") == first.Header().Get("ETag") {
		t.Fatal("stale release ETag")
	}
	if get(asset).Body.String() != "script" || get("/connect").Body.String() != embedded.Body.String() ||
		get("/intro/../index.html").Code != 404 || get(asset+".map").Code != 404 {
		t.Fatal("unexpected intro routing")
	}
	version = "1.2.3"
	if err := os.Remove(filepath.Join(dir, "index.html")); err != nil {
		t.Fatal(err)
	}
	if get("/").Body.String() != original.Body.String() || get(asset).Code != 200 {
		t.Fatal("rollback lost embedded portal or old assets")
	}
}
