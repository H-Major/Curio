//go:build darwin || linux

// Curio's window bundle can also be launched independently from the Dock.
package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"syscall"
)

func main() {
	if err := launch(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func launch() error {
	executable, err := os.Executable()
	if err != nil {
		return err
	}
	dir := filepath.Dir(executable)
	// Resolve from the installed helper on every launch, including after replacement.
	target := filepath.Join(dir, "../../../../MacOS/Curio")
	args := os.Args[1:]
	if len(args) >= 2 && args[0] == "-I" && args[1] == "-B" {
		// Keep the backend's PID, control pipes and isolated Python arguments.
		target = filepath.Join(dir, "CurioWindow")
	} else if len(args) == 1 && strings.HasPrefix(args[0], "-psn_") {
		args = nil
	}
	return syscall.Exec(target, append([]string{target}, args...), os.Environ())
}
