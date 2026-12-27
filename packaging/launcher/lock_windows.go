package main

import (
	"errors"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

var driveRE = regexp.MustCompile(`^[A-Za-z]:$`)
var reservedPath = regexp.MustCompile(`(?i)^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])$`)

func preparePlatform() {}

func validVolume(path string) bool {
	volume := filepath.VolumeName(path)
	if !driveRE.MatchString(volume) {
		return false
	}
	parts := strings.FieldsFunc(path[len(volume):], func(r rune) bool { return r == '/' || r == '\\' })
	for _, part := range parts {
		if part == "." || part == ".." {
			continue
		}
		stem, _, _ := strings.Cut(part, ".")
		if strings.HasSuffix(part, ".") || strings.HasSuffix(part, " ") ||
			reservedPath.MatchString(strings.TrimRight(stem, " ")) ||
			strings.ContainsAny(part, `<>:"|?*`) ||
			strings.IndexFunc(part, func(r rune) bool { return r < 32 }) >= 0 {
			return false
		}
	}
	root, _ := windows.UTF16PtrFromString(volume + `\`)
	return windows.GetDriveType(root) == windows.DRIVE_FIXED
}

func isLink(info fs.FileInfo) bool {
	data := info.Sys().(*syscall.Win32FileAttributeData)
	return data.FileAttributes&windows.FILE_ATTRIBUTE_REPARSE_POINT != 0
}

func privateDir(fs.FileInfo) bool { return true }

func makePrivateDir(path string) error {
	info, err := os.Lstat(path)
	if !errors.Is(err, fs.ErrNotExist) {
		if err == nil && (!info.IsDir() || isLink(info)) {
			return fs.ErrInvalid
		}
		return err
	}
	if err := makePrivateDir(filepath.Dir(path)); err != nil {
		return err
	}
	user, err := windows.GetCurrentProcessToken().GetTokenUser()
	if err != nil {
		return err
	}
	sid := user.User.Sid.String()
	// Windows ignores Mkdir's 0700 mode. Keep inherited grants out of a
	// new instance, and let its children inherit this private ACL.
	descriptor, err := windows.SecurityDescriptorFromString(
		"O:" + sid + "D:P(A;OICI;FA;;;" + sid + ")(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)")
	if err != nil {
		return err
	}
	attrs := windows.SecurityAttributes{SecurityDescriptor: descriptor}
	attrs.Length = uint32(unsafe.Sizeof(attrs))
	name, err := nativePath(path)
	if err != nil {
		return err
	}
	if err = windows.CreateDirectory(name, &attrs); errors.Is(err, windows.ERROR_ALREADY_EXISTS) {
		// Another launcher can create the same instance concurrently.
		info, err = os.Lstat(path)
		if err == nil && (!info.IsDir() || isLink(info)) {
			return fs.ErrInvalid
		}
	}
	return err
}

func nativePath(path string) (*uint16, error) {
	// Internal Win32 spelling only; input device paths are rejected by validVolume.
	if len(path) >= 240 && filepath.IsAbs(path) {
		path = `\\?\` + filepath.Clean(path)
	}
	return windows.UTF16PtrFromString(path)
}

func openRegular(path string, flags int) (*os.File, error) {
	// Permit Python's atomic runtime/stop publication while our read is open.
	access := uint32(windows.GENERIC_READ)
	share := uint32(windows.FILE_SHARE_READ | windows.FILE_SHARE_WRITE | windows.FILE_SHARE_DELETE)
	if flags&(os.O_WRONLY|os.O_RDWR) != 0 {
		access |= windows.GENERIC_WRITE
		share &^= windows.FILE_SHARE_DELETE
	}
	disposition := uint32(windows.OPEN_EXISTING)
	if flags&os.O_CREATE != 0 {
		disposition = windows.OPEN_ALWAYS
	}
	name, err := nativePath(path)
	if err != nil {
		return nil, err
	}
	handle, err := windows.CreateFile(name, access, share, nil, disposition,
		windows.FILE_FLAG_OPEN_REPARSE_POINT|windows.FILE_ATTRIBUTE_NORMAL, 0)
	if err != nil {
		return nil, err
	}
	var info windows.ByHandleFileInformation
	err = windows.GetFileInformationByHandle(handle, &info)
	if err != nil || info.FileAttributes&(windows.FILE_ATTRIBUTE_REPARSE_POINT|windows.FILE_ATTRIBUTE_DIRECTORY) != 0 ||
		info.NumberOfLinks != 1 {
		windows.CloseHandle(handle)
		return nil, errors.Join(fs.ErrInvalid, err)
	}
	return os.NewFile(uintptr(handle), path), nil
}

func tryLock(file *os.File) (bool, error) {
	err := windows.LockFileEx(windows.Handle(file.Fd()),
		windows.LOCKFILE_EXCLUSIVE_LOCK|windows.LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0, &windows.Overlapped{})
	if errors.Is(err, windows.ERROR_LOCK_VIOLATION) {
		return false, nil
	}
	return err == nil, err
}

func replaceFile(source, target string) error {
	from, err := nativePath(source)
	if err != nil {
		return err
	}
	to, err := nativePath(target)
	if err != nil {
		return err
	}
	return windows.MoveFileEx(from, to, windows.MOVEFILE_REPLACE_EXISTING|windows.MOVEFILE_WRITE_THROUGH)
}

func configureChild(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: windows.CREATE_NO_WINDOW}
}

func terminateChild(process *os.Process) { _ = process.Kill() }
