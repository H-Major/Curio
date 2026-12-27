package main

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/godbus/dbus/v5"
)

type testWatcher struct{ registered chan dbus.Sender }

func (watch testWatcher) RegisterStatusNotifierItem(sender dbus.Sender, path string) *dbus.Error {
	if path != string(itemPath) {
		return dbus.NewError("test.InvalidPath", nil)
	}
	watch.registered <- sender
	return nil
}

func TestTrayOnPrivateSessionBus(t *testing.T) {
	if os.Getenv("CURIO_TEST_PRIVATE_DBUS") != "1" {
		t.Skip("run with dbus-run-session and CURIO_TEST_PRIVATE_DBUS=1")
	}
	t.Setenv("DISPLAY", ":test")
	root := canonicalTemp(t)
	log, err := newLauncherLog(root)
	if err != nil {
		t.Fatal(err)
	}
	defer log.Close()
	model := newTray(true, false)
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	conn, err := dbus.ConnectSessionBus(dbus.WithContext(ctx))
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	deadline := time.Now().Add(3 * time.Second)
	closeTray := startTray(root, model, log)
	defer closeTray()
	for {
		raw, _ := os.ReadFile(filepath.Join(root, "launcher.log"))
		if strings.Contains(string(raw), "托盘不可用") {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("missing no-host degradation")
		}
		time.Sleep(20 * time.Millisecond)
	}
	watch := testWatcher{make(chan dbus.Sender, 4)}
	if err := conn.Export(watch, watcherPath, watcher); err != nil {
		t.Fatal(err)
	}
	register := func() string {
		t.Helper()
		reply, err := conn.RequestName(watcher, dbus.NameFlagDoNotQueue)
		if err != nil || reply != dbus.RequestNameReplyPrimaryOwner {
			t.Fatalf("request watcher name: %v %v", reply, err)
		}
		select {
		case name := <-watch.registered:
			return string(name)
		case <-ctx.Done():
			t.Fatal("launcher did not register when the watcher appeared")
			return ""
		}
	}
	service := register()
	if _, err := conn.ReleaseName(watcher); err != nil {
		t.Fatal(err)
	}
	if service != register() {
		t.Fatal("watcher restart created a second tray service")
	}
	item := conn.Object(service, itemPath)
	menu := conn.Object(service, menuPath)
	var tooltip notifierTooltip
	var tip dbus.Variant
	getTip := func() {
		t.Helper()
		err := item.CallWithContext(ctx, "org.freedesktop.DBus.Properties.Get", 0, itemInterface, "ToolTip").Store(&tip)
		if err != nil || dbus.Store([]any{tip.Value()}, &tooltip) != nil || len(tooltip.Pixmap) != 1 {
			t.Fatalf("tooltip: %+v %v", tooltip, err)
		}
	}
	getTip()
	if !strings.Contains(tooltip.Title, "正在启动") {
		t.Fatal(tooltip.Title)
	}
	signals := make(chan *dbus.Signal, 8)
	conn.Signal(signals)
	defer conn.RemoveSignal(signals)
	if err := conn.AddMatchSignalContext(ctx, dbus.WithMatchInterface(menuInterface),
		dbus.WithMatchMember("LayoutUpdated")); err != nil {
		t.Fatal(err)
	}
	model.update(trayRunning, "http://localhost:8900")
	select {
	case <-signals:
	case <-ctx.Done():
		t.Fatal("D-Bus menu did not publish a running-state update")
	}
	getTip()
	if !strings.Contains(tooltip.Title, "http://localhost:8900") {
		t.Fatal(tooltip.Title)
	}
	var revision uint32
	var layout menuLayout
	if err := menu.CallWithContext(ctx, menuInterface+".GetLayout", 0, int32(0), int32(-1), []string{}).
		Store(&revision, &layout); err != nil || len(layout.Children) != 5 || revision < 2 {
		t.Fatalf("layout: %+v %d %v", layout, revision, err)
	}
	for action := trayOpen; action < trayStop; action++ {
		var err error
		if action == trayOpen {
			err = item.CallWithContext(ctx, itemInterface+".Activate", 0, int32(0), int32(0)).Err
		} else {
			err = menu.CallWithContext(ctx, menuInterface+".Event", 0,
				int32(action), "clicked", dbus.MakeVariant(""), uint32(0)).Err
		}
		if err != nil {
			t.Fatal(err)
		}
		select {
		case got := <-model.actions:
			if got != action {
				t.Fatalf("menu action %d, want %d", got, action)
			}
		case <-ctx.Done():
			t.Fatal("tray action not delivered")
		}
	}
	if err := menu.CallWithContext(ctx, menuInterface+".Event", 0,
		int32(trayStop), "clicked", dbus.MakeVariant(""), uint32(0)).Err; err != nil {
		t.Fatal(err)
	}
	select {
	case <-model.stop:
	case <-ctx.Done():
		t.Fatal("tray stop not delivered")
	}
}

func TestLinuxAutostartUsesPersistentAppImage(t *testing.T) {
	root := canonicalTemp(t)
	config := filepath.Join(root, "config")
	t.Setenv("XDG_CONFIG_HOME", config)
	image := filepath.Join(root, ` Curio % $ " 便携.AppImage`)
	put(t, image, nil)
	if err := os.Chmod(image, 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("APPIMAGE", image)
	setting := startupSetting("/tmp/.mount_curio", "/tmp/.mount_curio/Curio")
	if !setting.available || setting.enabled() {
		t.Fatal("persistent image should be eligible and off initially")
	}
	if err := setting.set(true); err != nil || !setting.enabled() {
		t.Fatalf("enable autostart: %v", err)
	}
	path := filepath.Join(config, "autostart", "curio.desktop")
	raw, err := os.ReadFile(path)
	if err != nil || !strings.Contains(string(raw), `Curio %% \\$ \\" 便携.AppImage" --open none`) {
		t.Fatalf("autostart entry: %q %v", raw, err)
	}
	if info, err := os.Stat(path); err != nil || info.Mode().Perm() != 0600 {
		t.Fatalf("autostart permissions: %v %v", info, err)
	}
	if err := setting.set(false); err != nil || setting.enabled() {
		t.Fatalf("disable autostart: %v", err)
	}
	t.Setenv("APPIMAGE", "/tmp/.mount_curio/Curio.AppImage")
	if startupSetting(root, "").available {
		t.Fatal("ephemeral mount is not eligible for autostart")
	}
}
