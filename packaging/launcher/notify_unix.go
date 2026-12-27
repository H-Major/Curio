//go:build linux || darwin

package main

import (
	"context"
	"os"
	"runtime"
)

func consoleOutput() {}

func graphicalSession() bool {
	return os.Getenv("DISPLAY") != "" || os.Getenv("WAYLAND_DISPLAY") != ""
}

func notifyFailure(message string) {
	if runtime.GOOS == "linux" && !noDialog() && graphicalSession() {
		_ = runDesktopTool(context.Background(), "", []string{"notify-send", "-u", "critical", "Curio", message})
	}
}
