package main

import (
	"context"
	"sync"
)

type trayPhase int

const (
	trayStarting trayPhase = iota
	trayRunning
	trayStopping
)

type trayAction int

const (
	trayOpen trayAction = iota + 1
	trayBrowser
	trayCopy
	trayAutostart
	trayStop
)

type trayEntry struct {
	label   string
	enabled bool
}

type traySnapshot struct {
	phase     trayPhase
	origin    string
	startup   bool
	available bool
}

func (s traySnapshot) tooltip() string {
	switch s.phase {
	case trayRunning:
		return "Curio（运行中 · " + s.origin + "）"
	case trayStopping:
		return "Curio（正在停止…）"
	default:
		return "Curio（正在启动…）"
	}
}

func (s traySnapshot) entries() [5]trayEntry {
	ready := s.phase == trayRunning
	active := s.phase != trayStopping
	return [5]trayEntry{
		{"打开 Curio", ready},
		{"在浏览器中打开", ready},
		{"复制本机地址", ready},
		{"开机自启动", active && s.available},
		{"停止本机服务（退出 Curio）", active},
	}
}

type trayModel struct {
	mu      sync.Mutex
	state   traySnapshot
	changes chan struct{}
	actions chan trayAction
	stop    chan struct{}
	stopped sync.Once
}

func newTray(available, enabled bool) *trayModel {
	return &trayModel{
		state:   traySnapshot{available: available, startup: enabled},
		changes: make(chan struct{}, 1),
		actions: make(chan trayAction, 1),
		stop:    make(chan struct{}),
	}
}

func (m *trayModel) snapshot() traySnapshot {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.state
}

func (m *trayModel) changed() {
	select {
	case m.changes <- struct{}{}:
	default:
	}
}

func (m *trayModel) update(phase trayPhase, origin string) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.state.phase == trayStopping || (m.state.phase == phase && m.state.origin == origin) {
		return
	}
	m.state.phase, m.state.origin = phase, origin
	m.changed()
}

func (m *trayModel) setStartup(enabled bool) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.state.startup != enabled {
		m.state.startup = enabled
		m.changed()
	}
}

func (m *trayModel) requestStop() {
	m.update(trayStopping, "")
	m.stopped.Do(func() { close(m.stop) })
}

func (m *trayModel) click(action trayAction) {
	entries := m.snapshot().entries()
	if action < trayOpen || int(action) > len(entries) || !entries[action-1].enabled {
		return
	}
	if action == trayStop {
		m.requestStop()
		return
	}
	select {
	case m.actions <- action:
	default:
	}
}

type autostartSetting struct {
	available bool
	enabled   func() bool
	set       func(bool) error
}

func (b backend) trayActions(ctx context.Context, menu *trayModel, startup autostartSetting, log *launcherLog) {
	for {
		select {
		case <-ctx.Done():
			return
		case action := <-menu.actions:
			if ctx.Err() != nil || !menu.snapshot().entries()[action-1].enabled {
				continue
			}
			if action == trayAutostart {
				if err := startup.set(!startup.enabled()); err != nil {
					log.event("开机自启动设置未保存。")
				}
				menu.setStartup(startup.enabled())
				continue
			}
			state, err := b.ready()
			if err == nil {
				switch action {
				case trayCopy:
					err = copyAddress(ctx, state.origin()+"/")
				case trayOpen:
					err = b.wake(ctx, state, "auto", true, log)
				case trayBrowser:
					err = b.wake(ctx, state, "browser", true, log)
				}
			}
			if err != nil && ctx.Err() == nil {
				log.event("托盘操作未完成，请检查本机服务或桌面环境。")
			}
		}
	}
}
