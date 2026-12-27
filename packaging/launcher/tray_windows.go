package main

import (
	"path/filepath"
	"runtime"
	"sync/atomic"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	wmClose           = 0x0010
	wmDestroy         = 0x0002
	wmQueryEndSession = 0x0011
	wmEndSession      = 0x0016
	wmLeftUp          = 0x0202
	wmLeftDouble      = 0x0203
	wmRightUp         = 0x0205
	wmTrayClick       = 0x8001
	wmTrayRefresh     = 0x8002

	nimAdd    = 0
	nimModify = 1
	nimDelete = 2
	nifFlags  = 1 | 2 | 4 // NIF_MESSAGE | NIF_ICON | NIF_TIP
)

var (
	createWindow  = user32.NewProc("CreateWindowExW")
	destroyWindow = user32.NewProc("DestroyWindow")
	postMessage   = user32.NewProc("PostMessageW")
	notifyIcon    = shell32.NewProc("Shell_NotifyIconW")
)

type winPoint struct{ X, Y int32 }

type winMessage struct {
	window         uintptr
	message        uint32
	wParam, lParam uintptr
	when           uint32
	point          winPoint
	private        uint32
}

type winClass struct {
	style           uint32
	proc            uintptr
	classExtra      int32
	windowExtra     int32
	instance        windows.Handle
	icon, cursor    uintptr
	background      uintptr
	menu, className *uint16
}

// NOTIFYICONDATAW through guidItem and hBalloonIcon on x64.
type winNotifyIcon struct {
	size, _     uint32
	window      uintptr
	id, flags   uint32
	callback    uint32
	icon        uintptr
	tip         [128]uint16
	state, mask uint32
	info        [256]uint16
	version     uint32
	infoTitle   [64]uint16
	infoFlags   uint32
	guid        windows.GUID
	balloon     uintptr
}

func startTray(root string, model *trayModel, log *launcherLog) func() {
	closing := make(chan struct{})
	done := make(chan struct{})
	go func() {
		defer close(done)
		windowsTray(root, model, log, closing)
	}()
	return func() {
		close(closing)
		<-done
	}
}

func windowsTray(root string, model *trayModel, log *launcherLog, closing <-chan struct{}) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	icon, owned := loadTrayIcon(root)
	if owned {
		defer user32.NewProc("DestroyIcon").Call(icon)
	}
	taskbar, _ := windows.UTF16PtrFromString("TaskbarCreated")
	taskbarMessage, _, _ := user32.NewProc("RegisterWindowMessageW").Call(uintptr(unsafe.Pointer(taskbar)))
	var instance windows.Handle
	_ = windows.GetModuleHandleEx(0x2, nil, &instance) // GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT
	name, _ := windows.UTF16PtrFromString("CurioLauncherTray")
	var lastClick time.Time
	var added bool
	var refreshed atomic.Bool
	update := func(window uintptr, add bool) {
		data := winNotifyIcon{window: window, id: 1, flags: nifFlags, callback: wmTrayClick, icon: icon}
		data.size = uint32(unsafe.Sizeof(data))
		tip := []rune(model.snapshot().tooltip())
		encoded, _ := windows.UTF16FromString(string(tip[:min(100, len(tip))]))
		copy(data.tip[:], encoded)
		if add || !added {
			ok, _, _ := notifyIcon.Call(nimAdd, uintptr(unsafe.Pointer(&data)))
			added = ok != 0
			return
		}
		notifyIcon.Call(nimModify, uintptr(unsafe.Pointer(&data)))
	}
	proc := windows.NewCallback(func(window uintptr, message uint32, wParam, lParam uintptr) uintptr {
		if taskbarMessage != 0 && uintptr(message) == taskbarMessage {
			update(window, true)
			return 0
		}
		switch message {
		case wmTrayRefresh:
			refreshed.Store(false)
			update(window, false)
			return 0
		case wmTrayClick:
			switch lParam {
			case wmLeftUp, wmLeftDouble:
				if time.Since(lastClick) >= 500*time.Millisecond {
					lastClick = time.Now()
					model.click(trayOpen)
				}
			case wmRightUp:
				showTrayMenu(window, model)
			}
			return 0
		case wmQueryEndSession:
			model.requestStop()
			return 1
		case wmEndSession:
			if wParam != 0 {
				model.requestStop()
				select {
				case <-closing:
				case <-time.After(20 * time.Second):
				}
			}
			return 0
		case wmClose:
			user32.NewProc("EndMenu").Call()
			data := winNotifyIcon{window: window, id: 1}
			data.size = uint32(unsafe.Sizeof(data))
			notifyIcon.Call(nimDelete, uintptr(unsafe.Pointer(&data)))
			destroyWindow.Call(window)
			return 0
		case wmDestroy:
			user32.NewProc("PostQuitMessage").Call(0)
			return 0
		}
		result, _, _ := user32.NewProc("DefWindowProcW").Call(window, uintptr(message), wParam, lParam)
		return result
	})
	class := winClass{proc: proc, instance: instance, className: name}
	atom, _, _ := user32.NewProc("RegisterClassW").Call(uintptr(unsafe.Pointer(&class)))
	if atom == 0 {
		log.event("系统托盘不可用，服务将在后台运行。")
		return
	}
	defer user32.NewProc("UnregisterClassW").Call(uintptr(unsafe.Pointer(name)), uintptr(instance))
	window, _, _ := createWindow.Call(0, uintptr(unsafe.Pointer(name)), uintptr(unsafe.Pointer(name)),
		0, 0, 0, 0, 0, 0, 0, uintptr(instance), 0)
	if window == 0 {
		log.event("系统托盘不可用，服务将在后台运行。")
		return
	}
	update(window, true)
	if !added {
		log.event("系统托盘暂不可用，服务将在后台运行。")
	}
	finished := make(chan struct{})
	defer close(finished)
	go func() {
		for {
			select {
			case <-closing:
				postMessage.Call(window, wmClose, 0, 0)
				return
			case <-finished:
				return
			case <-model.changes:
				if !refreshed.Swap(true) {
					postMessage.Call(window, wmTrayRefresh, 0, 0)
				}
			}
		}
	}()
	getMessage := user32.NewProc("GetMessageW")
	dispatch := user32.NewProc("DispatchMessageW")
	for {
		var message winMessage
		result, _, _ := getMessage.Call(uintptr(unsafe.Pointer(&message)), 0, 0, 0)
		if int32(result) <= 0 {
			return
		}
		dispatch.Call(uintptr(unsafe.Pointer(&message)))
	}
}

func loadTrayIcon(root string) (uintptr, bool) {
	path, _ := nativePath(filepath.Join(root, "assets", "curio.ico"))
	loadImage := user32.NewProc("LoadImageW")
	const imageIcon, lrLoadFromFile = 1, 0x10
	if icon, _, _ := loadImage.Call(0, uintptr(unsafe.Pointer(path)), imageIcon, 0, 0, lrLoadFromFile); icon != 0 {
		return icon, true
	}
	createIcon := user32.NewProc("CreateIconFromResourceEx")
	if icon, _, _ := createIcon.Call(uintptr(unsafe.Pointer(&defaultIcon[0])), uintptr(len(defaultIcon)),
		1, 0x30000, 32, 32, 0); icon != 0 {
		return icon, true
	}
	const idiApplication = 32512
	icon, _, _ := user32.NewProc("LoadIconW").Call(0, idiApplication)
	return icon, false
}

func showTrayMenu(window uintptr, model *trayModel) {
	menu, _, _ := user32.NewProc("CreatePopupMenu").Call()
	if menu == 0 {
		return
	}
	defer user32.NewProc("DestroyMenu").Call(menu)
	snapshot := model.snapshot()
	appendMenu := user32.NewProc("AppendMenuW")
	for index, entry := range snapshot.entries() {
		var flags uintptr
		if !entry.enabled {
			flags |= 0x1 // MF_GRAYED
		}
		action := trayAction(index + 1)
		if action == trayAutostart && snapshot.startup {
			flags |= 0x8 // MF_CHECKED
		}
		text, _ := windows.UTF16PtrFromString(entry.label)
		appendMenu.Call(menu, flags, uintptr(action), uintptr(unsafe.Pointer(text)))
	}
	var point winPoint
	user32.NewProc("GetCursorPos").Call(uintptr(unsafe.Pointer(&point)))
	user32.NewProc("SetForegroundWindow").Call(window)
	const tpmReturnCommandAndRightButton = 0x100 | 0x2
	action, _, _ := user32.NewProc("TrackPopupMenuEx").Call(menu, tpmReturnCommandAndRightButton,
		uintptr(point.X), uintptr(point.Y), window, 0)
	postMessage.Call(window, 0, 0, 0) // WM_NULL dismisses the native popup after focus loss.
	if action != 0 {
		model.click(trayAction(action))
	}
}
