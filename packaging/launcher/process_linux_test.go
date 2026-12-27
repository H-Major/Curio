package main

import (
	"context"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestManagedStartupCrashReleasesOuterLock(t *testing.T) {
	root, data := canonicalTemp(t), canonicalTemp(t)
	if err := os.Chmod(data, 0700); err != nil {
		t.Fatal(err)
	}
	python := filepath.Join(root, "python", "bin", "python3")
	entry := filepath.Join(root, "app", "backend", "src", "main.py")
	for _, path := range []string{python, entry} {
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			t.Fatal(err)
		}
	}
	put(t, entry, nil)
	put(t, python, []byte("#!/bin/sh\nprintf '启动失败：token=private\\n' >&2\nexit 1\n"))
	if err := os.Chmod(python, 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("CURIO_NO_DIALOG", "1")
	t.Setenv("DBUS_SESSION_BUS_ADDRESS", "")
	meta := packageMeta{1, "1.2.3", "linux-x64", "archive", "2026-12-27T00:00:00Z", "3.12.16", strings.Repeat("a", 64)}
	raw, _ := json.Marshal(meta)
	put(t, filepath.Join(root, markerName), raw)
	t.Setenv("CURIO_APP_ROOT", root)
	if got := run([]string{"--data", data, "--open", "none"}); got != 1 {
		t.Fatalf("startup crash exited with %d", got)
	}
	control := instance{run: filepath.Join(data, ".launcher")}
	if busy, err := control.locked("launcher.lock"); busy || err != nil {
		t.Fatalf("crash left launcher lock held: %v %v", busy, err)
	}
	log, err := os.ReadFile(filepath.Join(control.run, "launcher.log"))
	if err != nil || !strings.Contains(string(log), "token=private") {
		t.Fatalf("fixture child did not actually run: %s %v", log, err)
	}
}

func TestManagedStopReapsOwnedProcessAfterGrace(t *testing.T) {
	if testing.Short() {
		t.Skip("uses the production 20-second shutdown deadline")
	}
	folder := canonicalTemp(t)
	log, err := newLauncherLog(folder)
	if err != nil {
		t.Fatal(err)
	}
	defer log.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/bin/sleep", "60") // Does not observe stop.json.
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	id := strings.Repeat("c", 32)
	put(t, filepath.Join(folder, "runtime.json"),
		[]byte(`{"id":"`+id+`","mode":"production","port":8000,"tunnel_port":null}`))
	b := backend{instance: instance{run: folder}}
	started := time.Now()
	b.endChild(cmd.Process, done, id, log)
	if time.Since(started) < 20*time.Second || ctx.Err() != nil || cmd.ProcessState.ExitCode() != -1 || !b.stopping(id) {
		t.Fatal("managed shutdown did not request graceful stop before reaping the owned child")
	}
}
