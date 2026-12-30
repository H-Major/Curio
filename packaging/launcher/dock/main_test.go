//go:build darwin || linux

package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

func TestDockReplacement(t *testing.T) {
	root := t.TempDir()
	app := filepath.Join(root, "Curio 安装.app")
	window := filepath.Join(app, "Contents/Helpers/Curio.app/Contents/MacOS")
	dock := filepath.Join(window, "Curio")
	write := func(path, content string) {
		t.Helper()
		if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(content), 0755); err != nil {
			t.Fatal(err)
		}
	}
	check := func(want string, args ...string) {
		t.Helper()
		out, err := exec.Command(dock, args...).CombinedOutput()
		if err != nil || string(out) != want {
			t.Fatalf("%q: got %q, %v, want %q", args, out, err, want)
		}
	}
	binary := filepath.Join(root, "dock")
	if out, err := exec.Command("go", "build", "-o", binary, ".").CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	for _, version := range []string{"old", "new"} {
		write(filepath.Join(app, "Contents/MacOS/Curio"), "#!/bin/sh\nprintf '"+version+":%s' \"$#\"")
		write(filepath.Join(window, "CurioWindow"), "#!/bin/sh\nprintf '<%s>' \"$@\"")
		if err := os.Link(binary, dock); err != nil {
			t.Fatal(err)
		}
		check(version + ":0")
		check(version+":0", "-psn_0_123")
		check("<-I><-B></path with spaces/start.py><--attach>", "-I", "-B", "/path with spaces/start.py", "--attach")
		if err := os.Rename(app, filepath.Join(root, version)); err != nil {
			t.Fatal(err)
		}
	}
}
