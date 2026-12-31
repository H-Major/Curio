package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func canonicalTemp(t *testing.T) string {
	t.Helper()
	path, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	return path
}

func put(t *testing.T, path string, data []byte) {
	t.Helper()
	if err := os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
}

func TestCLIAndPackage(t *testing.T) {
	for _, args := range [][]string{
		{"--op", "auto"}, {"--open=auto"}, {"--open"}, {"--open", "other"},
		{"--open", "auto", "--open", "none"}, {"--data", "one", "--data", "two"},
		{"--version", "--data", "a"}, {"--stop", "--open", "none"}, {"--stop", "--stop"},
	} {
		if _, err := parseCLI(args); err == nil {
			t.Errorf("accepted %q", args)
		}
	}
	opts, err := parseCLI([]string{"--data", "Curio 数据", "--open", "browser"})
	if err != nil || opts.data != "Curio 数据" || opts.opening != "browser" {
		t.Fatalf("valid command: %+v %v", opts, err)
	}
	root := filepath.Join(canonicalTemp(t), "Curio 安装 %")
	if err := os.Mkdir(root, 0700); err != nil {
		t.Fatal(err)
	}
	exe := filepath.Join(root, "Curio")
	put(t, exe, []byte("launcher"))
	marker := filepath.Join(root, markerName)
	meta := packageMeta{"github-release", 1, "1.2.3", "linux-x64", "archive", "2026-12-27T00:00:00Z", "3.12.16", strings.Repeat("a", 64)}
	raw, _ := json.Marshal(meta)
	put(t, marker, raw)
	got, packageInfo, err := packageRoot(exe, "", false)
	if err != nil || got != root || packageInfo.Version != "1.2.3" {
		t.Fatalf("package: %q %+v %v", got, packageInfo, err)
	}
	if _, _, err := packageRoot(exe, "", true); err == nil {
		t.Fatal("explicit invalid override fell back to executable")
	}
	link := filepath.Join(filepath.Dir(root), "curio-link")
	if err := os.Symlink(exe, link); err == nil {
		if got, _, err := packageRoot(link, "", false); err != nil || got != root {
			t.Fatalf("symlink entry: %q %v", got, err)
		}
		if _, err := instancePath(root, link); err == nil {
			t.Fatal("accepted linked data directory")
		}
		if err := os.Symlink(root, link+"-root"); err == nil {
			if _, _, err := packageRoot(exe, link+"-root", true); err == nil {
				t.Fatal("accepted linked installation override")
			}
		}
	} else if runtime.GOOS != "windows" {
		t.Fatal(err)
	}
	for _, data := range []string{filepath.Join(root, "instance"), root + string(os.PathSeparator) + ".." + string(os.PathSeparator) + "instance", "relative"} {
		if _, err := instancePath(root, data); err == nil {
			t.Errorf("accepted invalid data directory: %q", data)
		}
	}
	data := filepath.Join(filepath.Dir(root), "未创建")
	if folder, err := controlDir(data, false); folder != "" || err != nil {
		t.Fatalf("stop preflight: %q, %v", folder, err)
	}
	if _, err := os.Stat(data); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("stop created the instance directory")
	}
	for _, value := range []string{`"schema_version":true`, `"version":"1.2"`, `"built_at":"2026-12-27 00:00:00Z"`} {
		key := strings.SplitN(value, ":", 2)[0]
		var corrupt map[string]json.RawMessage
		_ = json.Unmarshal(raw, &corrupt)
		corrupt[strings.Trim(key, `"`)] = json.RawMessage(strings.SplitN(value, ":", 2)[1])
		content, _ := json.Marshal(corrupt)
		put(t, marker, content)
		if _, _, err := packageRoot(exe, root, true); err == nil {
			t.Errorf("accepted %s", value)
		}
	}
}

func TestDefaultData(t *testing.T) {
	home := canonicalTemp(t)
	local := filepath.Join(home, "Local Storage")
	xdg := filepath.Join(home, "XDG")
	for _, tc := range []struct{ platform, local, xdg, want string }{
		{"windows", local, "", filepath.Join(local, "Curio", "instance")},
		{"windows", "relative", "", filepath.Join(home, "AppData", "Local", "Curio", "instance")},
		{"linux", "", xdg, filepath.Join(xdg, "curio", "instance")},
		{"linux", "", "relative", filepath.Join(home, ".local", "share", "curio", "instance")},
		{"darwin", "", "", filepath.Join(home, "Library", "Application Support", "Curio", "instance")},
	} {
		if data := defaultData(tc.platform, home, tc.local, tc.xdg); data != tc.want {
			t.Errorf("%s: %q, want %q", tc.platform, data, tc.want)
		}
	}
}

func TestStopProtocol(t *testing.T) {
	folder := canonicalTemp(t)
	i := instance{run: folder}
	runtimePath := filepath.Join(folder, "runtime.json")
	stopPath := filepath.Join(folder, "stop.json")
	first := strings.Repeat("a", 32)
	second := strings.Repeat("b", 32)
	state := func(id, extra string) []byte {
		return []byte(`{"id":"` + id + `","port":443,"tunnel_port":null` + extra + `}`)
	}
	lock, err := i.lock("lock", true)
	if err != nil || lock == nil {
		t.Fatalf("lock: %v", err)
	}
	defer lock.Close()
	put(t, runtimePath, state(first, ""))
	got, err := i.ready()
	if err != nil || got.ID != first || got.origin() != "https://localhost" {
		t.Fatalf("legacy state: %+v %v", got, err)
	}
	for _, extra := range []string{`,"ready":true`, `,"mode":null`, `,"mode":"production","https":null`,
		`,"mode":"production","ready":1`, `,"mode":"production","port":0`, `,"mode":"production","tunnel_port":443`} {
		put(t, runtimePath, state(first, extra))
		if _, err := i.state(); err == nil {
			t.Errorf("accepted invalid state: %s", extra)
		}
	}
	put(t, runtimePath, state(first, `,"mode":"development"`))
	if _, err := i.stop(context.Background()); !errors.Is(err, errMode) {
		t.Fatalf("development conflict: %v", err)
	}
	if _, err := os.Stat(stopPath); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("wrote stop for development")
	}
	put(t, runtimePath, state(first, `,"mode":"production"`))
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	if _, err := i.stop(ctx); !errors.Is(err, errTimeout) {
		t.Fatalf("uncooperative service: %v", err)
	}
	raw, _ := os.ReadFile(stopPath)
	if string(raw) != `"`+first+`"` {
		t.Fatalf("incorrect stop protocol: %q", raw)
	}
	if busy, _ := i.locked("lock"); !busy {
		t.Fatal("stop wait disturbed the service lock")
	}
	put(t, runtimePath, state(second, `,"mode":"production"`))
	if err := i.awaitStop(context.Background(), first); !errors.Is(err, errChanged) {
		t.Fatalf("stop wait accepted another generation: %v", err)
	}
	if err := i.requestStop(got); !errors.Is(err, errChanged) {
		t.Fatalf("stop write accepted another generation: %v", err)
	}
}

func TestLogRotationAndCrashDiagnostic(t *testing.T) {
	folder := canonicalTemp(t)
	log, err := newLauncherLog(folder)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := log.Write(bytes.Repeat([]byte{'x'}, maxLogSize*2+13)); err != nil {
		t.Fatal(err)
	}
	log.Close()
	for suffix, size := range map[string]int64{"": 13, ".1": maxLogSize} {
		info, err := os.Stat(filepath.Join(folder, "launcher.log"+suffix))
		if err != nil || info.Size() != size || (runtime.GOOS != "windows" && info.Mode().Perm() != 0600) {
			t.Fatalf("launcher.log%s: %v %v", suffix, info, err)
		}
	}
	for line, want := range map[string]string{
		"\x1b[31m配置无效\x1b[0m\n":        "配置无效",
		"Traceback: /home/user/f\n":    fallbackError,
		"token=\x1b[31mprivate\n":      fallbackError,
		`could not read C:\Users\file`: fallbackError,
		strings.Repeat("x", 513):       fallbackError,
	} {
		var tail stderrTail
		tail.capture([]byte(" \n"))
		for i := range len(line) {
			tail.capture([]byte{line[i]})
		}
		if got := tail.diagnostic(); got != want {
			t.Errorf("diagnostic %q, want %q", got, want)
		}
	}
}

func TestMacUpdateLaunch(t *testing.T) {
	if runtime.GOOS != "darwin" {
		t.Skip("DMG only")
	}
	t.Setenv("CURIO_UPDATE_RESUME", "")
	i := instance{run: canonicalTemp(t)}
	guard, err := i.lock("update.lock", true)
	if err != nil || guard == nil {
		t.Fatal(err)
	}
	defer guard.Close()
	if err := i.launch("", options{opening: "none"}); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(i.run, "launcher.lock")); !os.IsNotExist(err) {
		t.Fatal("ordinary launch entered during update")
	}
	t.Setenv("CURIO_UPDATE_RESUME", "operation")
	// A malformed launcher lock must be inspected by the updater's own child.
	if err := os.Mkdir(filepath.Join(i.run, "launcher.lock"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := i.launch("", options{opening: "none"}); !errors.Is(err, errControl) {
		t.Fatalf("resume did not reach launcher lock: %v", err)
	}
}
