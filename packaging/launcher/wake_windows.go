package main

import (
	"context"
	"errors"
	"runtime"
	"unsafe"

	"golang.org/x/sys/windows"
)

var (
	user32   = windows.NewLazySystemDLL("user32.dll")
	kernel32 = windows.NewLazySystemDLL("kernel32.dll")
	shell32  = windows.NewLazySystemDLL("shell32.dll")
)

func wakeDesktop(id string) bool {
	name, _ := windows.UTF16PtrFromString(`\\.\pipe\curio-` + id)
	handle, err := windows.CreateFile(name, windows.GENERIC_READ, 0, nil, windows.OPEN_EXISTING, 0, 0)
	if err != nil {
		return false
	}
	windows.CloseHandle(handle)
	return true
}

func openBrowser(_ context.Context, url string) error {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	verb, _ := windows.UTF16PtrFromString("open")
	address, _ := windows.UTF16PtrFromString(url)
	if windows.ShellExecute(0, verb, address, nil, nil, windows.SW_SHOWNORMAL) != nil {
		return errors.New("无法打开默认浏览器。")
	}
	return nil
}

var (
	openClipboard  = user32.NewProc("OpenClipboard")
	closeClipboard = user32.NewProc("CloseClipboard")
	emptyClipboard = user32.NewProc("EmptyClipboard")
	setClipboard   = user32.NewProc("SetClipboardData")
	globalAlloc    = kernel32.NewProc("GlobalAlloc")
	globalLock     = kernel32.NewProc("GlobalLock")
	globalUnlock   = kernel32.NewProc("GlobalUnlock")
	globalFree     = kernel32.NewProc("GlobalFree")
)

func copyAddress(_ context.Context, text string) error {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	// EmptyClipboard requires an owner window to transfer the allocated buffer.
	class, _ := windows.UTF16PtrFromString("Static")
	window, _, err := createWindow.Call(0, uintptr(unsafe.Pointer(class)), 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
	if window == 0 {
		return err
	}
	defer destroyWindow.Call(window)
	if ok, _, err := openClipboard.Call(window); ok == 0 {
		return err
	}
	defer closeClipboard.Call()
	data, err := windows.UTF16FromString(text)
	if err != nil {
		return err
	}
	const gmemMoveable = 0x0002
	memory, _, err := globalAlloc.Call(gmemMoveable, uintptr(len(data)*2))
	if memory == 0 {
		return err
	}
	owned := true
	defer func() {
		if owned {
			globalFree.Call(memory)
		}
	}()
	ptr, _, err := globalLock.Call(memory)
	if ptr == 0 {
		return err
	}
	// RtlMoveMemory copies into the locked Win32 allocation without converting
	// a uintptr returned by the OS into a Go pointer.
	kernel32.NewProc("RtlMoveMemory").Call(ptr, uintptr(unsafe.Pointer(&data[0])), uintptr(len(data)*2))
	globalUnlock.Call(memory)
	if ok, _, err := emptyClipboard.Call(); ok == 0 {
		return err
	}
	const cfUnicodeText = 13
	if ok, _, err := setClipboard.Call(cfUnicodeText, memory); ok == 0 {
		return err
	}
	owned = false
	return nil
}
