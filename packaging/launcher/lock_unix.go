//go:build linux || darwin

package main

import (
	"errors"
	"io/fs"
	"os"
	"os/exec"
	"syscall"

	"golang.org/x/sys/unix"
)

func preparePlatform() { unix.Umask(0077) }

func validVolume(string) bool { return true }
func isLink(info fs.FileInfo) bool {
	return info.Mode()&os.ModeSymlink != 0
}

func privateDir(info fs.FileInfo) bool {
	return info.Sys().(*syscall.Stat_t).Uid == uint32(os.Geteuid()) &&
		info.Mode()&(os.ModePerm|os.ModeSetuid|os.ModeSetgid|os.ModeSticky) == 0700
}

func makePrivateDir(path string) error { return os.MkdirAll(path, 0700) }

func openRegular(path string, flags int) (*os.File, error) {
	fd, err := unix.Open(path, flags|unix.O_NOFOLLOW|unix.O_NONBLOCK|unix.O_CLOEXEC, 0600)
	if err != nil {
		return nil, err
	}
	file := os.NewFile(uintptr(fd), path)
	info, err := file.Stat()
	if err == nil && info.Mode().IsRegular() && info.Sys().(*syscall.Stat_t).Nlink == 1 {
		return file, nil
	}
	file.Close()
	return nil, errors.Join(fs.ErrInvalid, err)
}

func tryLock(file *os.File) (bool, error) {
	err := unix.Flock(int(file.Fd()), unix.LOCK_EX|unix.LOCK_NB)
	if errors.Is(err, unix.EWOULDBLOCK) {
		return false, nil
	}
	return err == nil, err
}

func replaceFile(source, target string) error { return os.Rename(source, target) }

func configureChild(cmd *exec.Cmd) {
	// The launcher relays signals itself; the terminal must not send them twice.
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
}

func terminateChild(process *os.Process) { _ = process.Signal(syscall.SIGTERM) }
