package main

import (
	"os"
	"unsafe"

	"golang.org/x/sys/windows"
)

func consoleOutput() {
	if _, err := os.Stdout.Stat(); err == nil {
		return // Preserve inherited pipes and redirection.
	}
	const attachParent = ^uint32(0)
	if ok, _, _ := kernel32.NewProc("AttachConsole").Call(uintptr(attachParent)); ok == 0 {
		return
	}
	if out, err := os.OpenFile("CONOUT$", os.O_WRONLY, 0); err == nil {
		os.Stdout = out
	}
	if _, err := os.Stderr.Stat(); err != nil {
		os.Stderr = os.Stdout
	}
}

func notifyFailure(message string) {
	if noDialog() {
		return
	}
	text, _ := windows.UTF16PtrFromString(message)
	title, _ := windows.UTF16PtrFromString("Curio")
	const mbIconError = 0x10
	user32.NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(text)), uintptr(unsafe.Pointer(title)), mbIconError)
}
