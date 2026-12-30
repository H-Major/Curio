package relay

import (
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestIntroSwitch(t *testing.T) {
	data := t.TempDir()
	get := func(path string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		static(w, httptest.NewRequest("GET", path, nil), data)
		return w
	}
	embedded := get("/connect")
	dir := filepath.Join(data, "intro")
	const asset = "/intro/1234567890abcdef/assets/main.js"
	if err := os.MkdirAll(filepath.Dir(filepath.Join(data, asset)), 0700); err != nil {
		t.Fatal(err)
	}
	for path, content := range map[string]string{filepath.Join(dir, "index.html"): "intro", filepath.Join(data, asset): "script"} {
		if err := os.WriteFile(path, []byte(content), 0600); err != nil {
			t.Fatal(err)
		}
	}
	if get("/").Body.String() != "intro" || get(asset).Body.String() != "script" || get("/connect").Body.String() != embedded.Body.String() || get("/intro/../index.html").Code != 404 || get(asset+".map").Code != 404 {
		t.Fatal("unexpected intro routing")
	}
	if err := os.Remove(filepath.Join(dir, "index.html")); err != nil {
		t.Fatal(err)
	}
	if get("/").Body.String() != embedded.Body.String() || get(asset).Code != 200 {
		t.Fatal("rollback lost embedded portal or old assets")
	}
}
