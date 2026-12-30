//go:build !windows

package site

import (
	"errors"
	"net"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

func lock(dir string) (*os.File, error) {
	f, err := os.OpenFile(filepath.Join(dir, "serve.lock"), os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0600)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		return nil, errors.New("station already locked")
	}
	return f, nil
}

func listenControl(dir string) (net.Listener, error) {
	path := filepath.Join(dir, "admin.sock")
	// With the instance lock held, a remaining socket belongs to a dead writer.
	if stat, err := os.Lstat(path); err == nil && stat.Mode()&os.ModeSocket != 0 {
		if err := os.Remove(path); err != nil {
			return nil, err
		}
	}
	listener, err := net.Listen("unix", path)
	if err != nil {
		return nil, err
	}
	if err := os.Chmod(path, 0600); err != nil {
		listener.Close()
		return nil, err
	}
	return listener, nil
}

func dialControl(dir string) (net.Conn, error) {
	return net.DialTimeout("unix", filepath.Join(dir, "admin.sock"), 3*time.Second)
}
