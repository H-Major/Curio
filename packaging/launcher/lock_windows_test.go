package main

import (
	"path/filepath"
	"testing"

	"golang.org/x/sys/windows"
)

func TestNewWindowsInstanceHasProtectedPrivateACL(t *testing.T) {
	data := filepath.Join(canonicalTemp(t), "Curio", "首次启动")
	run, err := controlDir(data, true)
	if err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{filepath.Dir(data), data, run} {
		info, err := windows.GetNamedSecurityInfo(path, windows.SE_FILE_OBJECT,
			windows.OWNER_SECURITY_INFORMATION|windows.DACL_SECURITY_INFORMATION)
		if err != nil {
			t.Fatal(err)
		}
		control, _, err := info.Control()
		if err != nil || control&windows.SE_DACL_PROTECTED == 0 {
			t.Fatalf("new directory inherited its parent's ACL: %v, %v", control, err)
		}
		user, err := windows.GetCurrentProcessToken().GetTokenUser()
		if err != nil {
			t.Fatal(err)
		}
		owner, _, err := info.Owner()
		if err != nil || !owner.Equals(user.User.Sid) {
			t.Fatalf("new directory is not owned by the launcher account: %v", err)
		}
		acl, _, err := info.DACL()
		if err != nil || acl.AceCount != 3 {
			t.Fatalf("new directory has unexpected access grants: %v, %v", acl, err)
		}
	}
}
