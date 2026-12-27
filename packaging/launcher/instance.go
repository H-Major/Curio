package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"time"
)

const pollInterval = 200 * time.Millisecond

var generationRE = regexp.MustCompile(`^[a-f0-9]{32}$`)
var (
	errState   = errors.New("无法确认当前实例，服务可能正在启动或停止，请稍后重试。")
	errMode    = errors.New("当前实例正在运行 development，请先停止该模式。")
	errChanged = errors.New("实例已换代，停止指令不会影响新服务。")
	errTimeout = errors.New("服务仍在退出，请检查后台任务。")
	errControl = errors.New("无法访问实例启动控制文件，请检查本机目录权限。")
)

type instance struct {
	root, data, run string
}

type serviceState struct {
	ID    string
	Port  int
	HTTPS bool
	Ready bool
}

func (state serviceState) origin() string {
	if state.HTTPS {
		if state.Port == 443 {
			return "https://localhost"
		}
		return "https://localhost:" + strconv.Itoa(state.Port)
	}
	if state.Port == 80 {
		return "http://localhost"
	}
	return "http://localhost:" + strconv.Itoa(state.Port)
}

func (i instance) state() (serviceState, error) {
	var state serviceState
	raw, err := readSmallFile(filepath.Join(i.run, "runtime.json"))
	if err != nil {
		return state, err
	}
	var fields map[string]json.RawMessage
	if json.Unmarshal(raw, &fields) != nil {
		return state, errState
	}
	if json.Unmarshal(fields["id"], &state.ID) != nil || !generationRE.MatchString(state.ID) ||
		json.Unmarshal(fields["port"], &state.Port) != nil || state.Port < 1 || state.Port > 65535 {
		return state, errState
	}
	var tunnel *int
	if json.Unmarshal(fields["tunnel_port"], &tunnel) != nil ||
		(tunnel != nil && (*tunnel < 1 || *tunnel > 65535 || *tunnel == state.Port)) {
		return state, errState
	}
	mode := "production"
	if value, ok := fields["mode"]; ok {
		if json.Unmarshal(value, &mode) != nil || string(value) == "null" {
			return state, errState
		}
	} else if len(fields) != 3 {
		return state, errState
	}
	state.HTTPS, state.Ready = true, true
	for key, target := range map[string]*bool{"https": &state.HTTPS, "ready": &state.Ready} {
		if value, ok := fields[key]; ok && (string(value) == "null" || json.Unmarshal(value, target) != nil) {
			return state, errState
		}
	}
	if !state.HTTPS && tunnel != nil {
		return state, errState
	}
	switch mode {
	case "production":
		return state, nil
	case "development":
		return state, errMode
	default:
		return state, errState
	}
}

func (i instance) lock(name string, create bool) (*os.File, error) {
	flags := os.O_RDWR
	if create {
		flags |= os.O_CREATE
	}
	file, err := openRegular(filepath.Join(i.run, name), flags)
	if err != nil {
		return nil, err
	}
	acquired, err := tryLock(file)
	if err != nil || !acquired {
		file.Close()
		return nil, err
	}
	return file, nil
}

func (i instance) locked(name string) (bool, error) {
	file, err := i.lock(name, false)
	if errors.Is(err, fs.ErrNotExist) {
		return false, nil
	}
	if file == nil {
		return err == nil, err
	}
	// Probe only: Go must never retain Python's lock.
	return false, file.Close()
}

func (i instance) stopping(id string) bool {
	raw, err := readSmallFile(filepath.Join(i.run, "stop.json"))
	var requested string
	return err == nil && json.Unmarshal(raw, &requested) == nil && requested == id
}

func (i instance) ready() (serviceState, error) {
	if busy, err := i.locked("lock"); err != nil || !busy {
		return serviceState{}, errors.Join(errState, err)
	}
	state, err := i.state()
	if err == nil && (!state.Ready || i.stopping(state.ID)) {
		err = errState
	}
	return state, err
}

func (i instance) awaitReady(ctx context.Context) (serviceState, error) {
	ticker := time.NewTicker(pollInterval)
	defer ticker.Stop()
	for {
		owner, err := i.locked("launcher.lock")
		if err != nil || !owner {
			return serviceState{}, errState
		}
		state, err := i.ready()
		if err == nil || errors.Is(err, errMode) {
			return state, err
		}
		if state.ID != "" && i.stopping(state.ID) {
			return serviceState{}, errState
		}
		select {
		case <-ctx.Done():
			return serviceState{}, errState
		case <-ticker.C:
		}
	}
}

func (i instance) requestStop(state serviceState) error {
	current, err := i.state()
	if err != nil {
		return err
	}
	if current.ID != state.ID {
		return errChanged
	}
	if i.stopping(state.ID) {
		return nil
	}
	if err := writePrivate(filepath.Join(i.run, "stop.json"), []byte(strconv.Quote(state.ID))); err != nil {
		return errControl
	}
	return nil
}

func (i instance) stop(ctx context.Context) (bool, error) {
	if i.run == "" {
		return false, nil
	}
	busy, err := i.locked("lock")
	if err != nil {
		return false, errControl
	}
	if !busy {
		return false, nil
	}
	state, err := i.state()
	switch {
	case errors.Is(err, errMode):
		return false, errMode
	case err != nil:
		return false, errState
	}
	if err := i.requestStop(state); err != nil {
		// The service can finish stopping between the initial probe and the write.
		if busy, probeErr := i.locked("lock"); !busy && probeErr == nil && !errors.Is(err, errChanged) {
			return true, nil
		}
		if errors.Is(err, errChanged) || errors.Is(err, errControl) || errors.Is(err, errMode) {
			return false, err
		}
		return false, errState
	}
	return true, i.awaitStop(ctx, state.ID)
}

func (i instance) awaitStop(ctx context.Context, id string) error {
	ticker := time.NewTicker(pollInterval)
	defer ticker.Stop()
	for {
		busy, err := i.locked("lock")
		if err != nil {
			return errControl
		}
		if current, err := i.state(); (err == nil || errors.Is(err, errMode)) && current.ID != id {
			return errChanged
		}
		if !busy {
			return nil
		}
		select {
		case <-ctx.Done():
			return errTimeout
		case <-ticker.C:
		}
	}
}

func stopCLI(i instance) error {
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	stopped, err := i.stop(ctx)
	if err != nil {
		return err
	}
	if stopped {
		fmt.Fprintln(os.Stdout, "已停止 Curio。")
	} else {
		fmt.Fprintln(os.Stdout, "当前实例未运行。")
	}
	return nil
}
