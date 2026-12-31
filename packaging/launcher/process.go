package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"os/signal"
	"runtime"
	"syscall"
	"time"
)

type backend struct {
	instance
	python, script string
}

// Release the Finder launch so another double-click can reopen a closed window.
func detachMacOSHost(executable string, args []string) error {
	cmd := exec.Command(executable, args...)
	cmd.Env = append(os.Environ(), macOSHostEnv+"=1")
	configureChild(cmd)
	if err := cmd.Start(); err != nil {
		return errors.New(fallbackError)
	}
	return cmd.Process.Release()
}

func (i instance) backend() (backend, error) {
	python, script, err := bundledFiles(i.root)
	return backend{i, python, script}, err
}

func (b backend) command(ctx context.Context, args ...string) *exec.Cmd {
	cmd := exec.CommandContext(ctx, b.python, append([]string{"-B", "-X", "utf8", b.script}, args...)...)
	cmd.Dir = b.root
	cmd.Env = append(os.Environ(), "CURIO_APP_ROOT="+b.root, "CURIO_PACKAGED=1", "CURIO_DATA="+b.data)
	cmd.WaitDelay = 2 * time.Second
	configureChild(cmd)
	return cmd
}

func (i instance) launch(executable string, opts options) error {
	// Never take launcher.lock while the updater is verifying shutdown.
	// A pending Finder request may only wake the restarted service.
	if runtime.GOOS == "darwin" && os.Getenv("CURIO_UPDATE_RESUME") == "" {
		updating, err := i.locked("update.lock")
		if err != nil {
			return errControl
		}
		if updating {
			if opts.opening == "none" || os.Getenv("CURIO_NO_OPEN") == "1" {
				return nil
			}
			ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
			defer cancel()
			for updating {
				select {
				case <-ctx.Done():
					return errState
				case <-time.After(pollInterval):
				}
				updating, err = i.locked("update.lock")
				if err != nil {
					return errControl
				}
			}
			state, err := i.ready()
			if err != nil {
				return publicStateError(err)
			}
			return i.wake(ctx, state, opts.opening, false, nil)
		}
	}
	outer, err := i.lock("launcher.lock", true)
	if err != nil {
		return errControl
	}
	noOpen := opts.opening == "none" || os.Getenv("CURIO_NO_OPEN") == "1"
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM, syscall.SIGHUP)
	defer cancel()
	if outer == nil {
		if noOpen {
			return nil
		}
		wait, cancel := context.WithTimeout(ctx, 30*time.Second)
		defer cancel()
		state, err := i.awaitReady(wait)
		if err != nil {
			return publicStateError(err)
		}
		return i.wake(ctx, state, opts.opening, false, nil)
	}
	defer outer.Close()
	busy, err := i.locked("lock")
	if err != nil {
		return errControl
	}
	if busy {
		state, err := i.ready()
		if err != nil {
			return publicStateError(err)
		}
		if noOpen {
			return nil
		}
		return i.wake(ctx, state, opts.opening, false, nil)
	}

	var id [16]byte
	if _, err := rand.Read(id[:]); err != nil {
		return errors.New(fallbackError)
	}
	return i.host(ctx, executable, opts, hex.EncodeToString(id[:]))
}

func publicStateError(err error) error {
	if errors.Is(err, errMode) {
		return errMode
	}
	return errState
}

func (i instance) host(ctx context.Context, executable string, opts options, id string) error {
	log, err := newLauncherLog(i.run)
	if err != nil {
		return errors.New("无法写入 Curio 启动日志，请检查实例目录与磁盘空间。")
	}
	defer log.Close()
	b, err := i.backend()
	if err != nil {
		log.event("安装包缺少内置 Python 或服务入口。")
		return err
	}
	autostart := startupSetting(b.root, executable)
	menu := newTray(autostart.available, autostart.enabled())
	closeTray := startTray(b.root, menu, log)
	defer closeTray()

	tail := &stderrTail{}
	args := []string{"--managed-generation", id}
	if opts.data != "" {
		args = append(args, "--data", b.data)
	}
	if opts.opening != "" {
		args = append(args, "--open", opts.opening)
	}
	cmd := b.command(context.Background(), args...)
	if _, meta, err := packageRoot(executable, "", false); err == nil && meta.Distribution == "github-release" {
		cmd.Env = append(cmd.Env, "CURIO_RELEASE_GENERATION="+id)
	}
	cmd.Stdout = childOutput{log: log}
	cmd.Stderr = childOutput{log: log, tail: tail}
	log.event("正在启动本机服务。")
	if err := cmd.Start(); err != nil {
		log.event("内置 Python 启动失败。")
		return errors.New(fallbackError)
	}
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()

	actions, cancelActions := context.WithCancel(context.Background())
	actionsDone := make(chan struct{})
	go func() {
		defer close(actionsDone)
		b.trayActions(actions, menu, autostart, log)
	}()
	defer func() {
		cancelActions()
		<-actionsDone
	}()

	ticker := time.NewTicker(pollInterval)
	defer ticker.Stop()
	ready := false
	for {
		select {
		case err := <-done:
			code := -1
			if cmd.ProcessState != nil {
				code = cmd.ProcessState.ExitCode()
			}
			log.event(fmt.Sprintf("本机服务已退出（%d）。", code))
			if err == nil {
				return nil
			}
			if !ready {
				return errors.New(tail.diagnostic())
			}
			return errServiceExit
		case <-ctx.Done():
		case <-menu.stop:
		case <-ticker.C:
			state, err := b.state()
			if err == nil && state.ID == id {
				if b.stopping(id) {
					menu.update(trayStopping, "")
				} else if !ready && state.Ready {
					if busy, _ := b.locked("lock"); busy {
						ready = true
						menu.update(trayRunning, state.origin())
						log.event("本机服务已就绪。")
					}
				}
			}
			continue
		}
		menu.update(trayStopping, "")
		cancelActions()
		log.event("正在停止本机服务。")
		b.endChild(cmd.Process, done, id, log)
		return nil
	}
}

// Only the process returned by Cmd.Start is eligible for forced termination.
func (b backend) endChild(process *os.Process, done <-chan error, id string, log *launcherLog) {
	timeout := 20 * time.Second
	state, err := b.state()
	if err != nil || state.ID != id || b.requestStop(state) != nil {
		terminateChild(process)
		timeout = 5 * time.Second
	}
	timer := time.NewTimer(timeout)
	defer timer.Stop()
	select {
	case <-done:
	case <-timer.C:
		log.event("停服超时，正在回收本次启动的服务进程。")
		_ = process.Kill()
		<-done
	}
	log.event("本机服务已停止。")
}

var errServiceExit = errors.New("本机服务异常退出。")

func (i instance) wake(ctx context.Context, expected serviceState, opening string, fromTray bool, log *launcherLog) error {
	state, err := i.ready()
	if err != nil || state.ID != expected.ID {
		return publicStateError(err)
	}
	if opening == "browser" || runtime.GOOS == "linux" {
		return openBrowser(ctx, state.origin()+"/")
	}
	if wakeDesktop(state.ID) {
		return nil
	}
	b, err := i.backend()
	if err != nil {
		return err
	}
	// Coordinate short desktop commands across tray clicks and separate Curio invocations.
	wakeLock, err := i.lock("wake.lock", true)
	if err != nil {
		return errControl
	}
	if wakeLock == nil {
		return nil
	}
	defer wakeLock.Close()
	if opening == "" {
		opening = "auto"
	}
	timeout, cancel := context.WithTimeout(ctx, 35*time.Second)
	defer cancel()
	cmd := b.command(timeout, "--open", opening, "--attach-generation", state.ID)
	if fromTray {
		cmd.Env = append(cmd.Env, "CURIO_NO_OPEN=0")
	}
	if log != nil {
		cmd.Stdout, cmd.Stderr = childOutput{log: log}, childOutput{log: log}
	}
	if cmd.Run() != nil {
		return errors.New("无法打开 Curio 窗口，请尝试在浏览器中打开。")
	}
	return nil
}
