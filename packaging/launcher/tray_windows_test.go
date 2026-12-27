package main

import (
	"bufio"
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

func TestWindowsOneByteLockMatchesPython(t *testing.T) {
	python := os.Getenv("CURIO_TEST_PYTHON")
	if python == "" {
		t.Skip("set CURIO_TEST_PYTHON to native Python for the msvcrt interoperability check")
	}
	i := instance{run: canonicalTemp(t)}
	lock, err := i.lock("lock", true)
	if err != nil || lock == nil {
		t.Fatalf("Go lock: %v", err)
	}
	defer lock.Close()
	const pythonLock = `
import msvcrt, sys
with open(sys.argv[1], "r+b") as f:
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        print("blocked", flush=True)
    else:
        print("acquired", flush=True)
        sys.stdin.buffer.read(1)
`
	path := filepath.Join(i.run, "lock")
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	if result, err := exec.CommandContext(ctx, python, "-c", pythonLock, path).Output(); err != nil ||
		strings.TrimSpace(string(result)) != "blocked" {
		t.Fatalf("Python entered Go's locked byte: %q %v", result, err)
	}
	lock.Close()
	cmd := exec.CommandContext(ctx, python, "-c", pythonLock, path)
	out, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	in, err := cmd.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		in.Close()
		cmd.Wait()
	}()
	result, err := bufio.NewReader(out).ReadString('\n')
	if err != nil || strings.TrimSpace(result) != "acquired" {
		t.Fatalf("Python lock: %q %v", result, err)
	}
	if busy, err := i.locked("lock"); !busy || err != nil {
		t.Fatalf("Go didn't see the Python lock: held=%t %v", busy, err)
	}
}

func TestWindowsWakePipeMatchesGeneration(t *testing.T) {
	id := strings.Repeat("a", 32)
	path, _ := windows.UTF16PtrFromString(`\\.\pipe\curio-` + id)
	pipe, err := windows.CreateNamedPipe(path, windows.PIPE_ACCESS_OUTBOUND|windows.FILE_FLAG_FIRST_PIPE_INSTANCE,
		windows.PIPE_REJECT_REMOTE_CLIENTS, 1, 64, 64, 500, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer windows.CloseHandle(pipe)
	if wakeDesktop(strings.Repeat("b", 32)) || !wakeDesktop(id) {
		t.Fatal("desktop activation didn't target the matching named pipe")
	}
}

func TestWindowsTrayWindowAndFallbackIcon(t *testing.T) {
	find := user32.NewProc("FindWindowW")
	taskbarClass, _ := windows.UTF16PtrFromString("Shell_TrayWnd")
	if hwnd, _, _ := find.Call(uintptr(unsafe.Pointer(taskbarClass)), 0); hwnd == 0 {
		t.Skip("requires an interactive Windows Explorer session")
	}
	root := canonicalTemp(t)
	icon, owned := loadTrayIcon(root)
	if icon == 0 || !owned {
		t.Fatal("embedded Curio icon did not load")
	}
	user32.NewProc("DestroyIcon").Call(icon)
	log, err := newLauncherLog(root)
	if err != nil {
		t.Fatal(err)
	}
	defer log.Close()
	menu := newTray(false, false)
	closeTray := startTray(root, menu, log)
	var closeOnce sync.Once
	defer closeOnce.Do(closeTray)
	name, _ := windows.UTF16PtrFromString("CurioLauncherTray")
	var window uintptr
	for deadline := time.Now().Add(3 * time.Second); time.Now().Before(deadline); {
		window, _, _ = find.Call(uintptr(unsafe.Pointer(name)), 0)
		var pid uint32
		_, _, _ = user32.NewProc("GetWindowThreadProcessId").Call(window, uintptr(unsafe.Pointer(&pid)))
		if pid == windows.GetCurrentProcessId() {
			break
		}
		window = 0
		time.Sleep(20 * time.Millisecond)
	}
	if window == 0 {
		t.Fatal("native tray window not created")
	}
	taskbar, _ := windows.UTF16PtrFromString("TaskbarCreated")
	message, _, _ := user32.NewProc("RegisterWindowMessageW").Call(uintptr(unsafe.Pointer(taskbar)))
	postMessage.Call(window, message, 0, 0)
	menu.update(trayRunning, "http://localhost:8900")
	postMessage.Call(window, wmTrayClick, 1, wmLeftUp)
	select {
	case action := <-menu.actions:
		if action != trayOpen {
			t.Fatalf("tray activation: %d", action)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("native tray click didn't reach the launcher")
	}
	postMessage.Call(window, wmQueryEndSession, 0, 0)
	select {
	case <-menu.stop:
	case <-time.After(3 * time.Second):
		t.Fatal("Windows session shutdown didn't request a stop")
	}
	closeOnce.Do(closeTray)
	if data, err := os.ReadFile(filepath.Join(root, "launcher.log")); err != nil ||
		strings.Contains(string(data), "不可用") {
		t.Fatalf("Explorer didn't accept the tray icon: %s %v", data, err)
	}
}

func TestWindowsAutostartRegistry(t *testing.T) {
	path := `Software\Curio-Launcher-Test-` + filepath.Base(filepath.Dir(canonicalTemp(t)))
	defer registry.DeleteKey(registry.CURRENT_USER, path)
	command := `"` + filepath.Join(canonicalTemp(t), "Curio 安装", "Curio.exe") + `" --open none`
	setting := registryStartup(registry.CURRENT_USER, path, command)
	if err := setting.set(true); err != nil || !setting.enabled() {
		t.Fatalf("enable HKCU autostart: %v", err)
	}
	other := registryStartup(registry.CURRENT_USER, path, command+" --other")
	if err := other.set(false); err != nil || !setting.enabled() || other.enabled() {
		t.Fatalf("different install must not claim or clear this setting: %v", err)
	}
	if err := setting.set(false); err != nil || setting.enabled() {
		t.Fatalf("disable HKCU autostart: %v", err)
	}
}
