//go:build linux || darwin

package main

import (
	"context"
	"errors"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"
)

func wakeDesktop(id string) bool {
	if runtime.GOOS != "darwin" {
		return false
	}
	folder := filepath.Join("/tmp", fmt.Sprintf("curio-%d", os.Getuid()))
	info, err := os.Lstat(folder)
	if err != nil || !info.IsDir() || !privateDir(info) {
		return false
	}
	conn, err := net.DialTimeout("unix", filepath.Join(folder, "curio-"+id), 100*time.Millisecond)
	if err != nil {
		return false
	}
	conn.Close()
	return true
}

func openBrowser(ctx context.Context, url string) error {
	choices := []string{"wslview", "xdg-open"}
	if runtime.GOOS == "darwin" {
		choices = []string{"open"}
	}
	for _, program := range choices {
		if ctx.Err() != nil {
			break
		}
		cmd := exec.Command(program, url)
		configureChild(cmd)
		if cmd.Start() != nil {
			continue
		}
		done := make(chan error, 1)
		go func() { done <- cmd.Wait() }()
		// Some xdg-open handlers stay attached to the browser for its entire
		// lifetime. Only retry immediate failure, and let the browser continue.
		select {
		case err := <-done:
			if err == nil {
				return nil
			}
		case <-time.After(pollInterval):
			return nil
		case <-ctx.Done():
			return ctx.Err()
		}
	}
	return errors.New("无法打开默认浏览器。")
}

func copyAddress(ctx context.Context, text string) error {
	if runtime.GOOS == "darwin" {
		return runDesktopTool(ctx, text, []string{"pbcopy"})
	}
	return runDesktopTool(ctx, text, []string{"wl-copy"}, []string{"xclip", "-selection", "clipboard"}, []string{"xsel", "--clipboard", "--input"})
}

func runDesktopTool(ctx context.Context, input string, choices ...[]string) error {
	for _, args := range choices {
		path, err := exec.LookPath(args[0])
		if err != nil {
			continue
		}
		limit, cancel := context.WithTimeout(ctx, 3*time.Second)
		cmd := exec.CommandContext(limit, path, args[1:]...)
		if input != "" {
			cmd.Stdin = strings.NewReader(input)
		}
		cmd.WaitDelay = time.Second
		err = cmd.Run()
		cancel()
		if err == nil {
			return nil
		}
		if ctx.Err() != nil {
			break
		}
	}
	return errors.New("无法使用系统桌面工具。")
}
