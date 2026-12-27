package main

import (
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
)

func startupSetting(root, executable string) autostartSetting {
	unavailable := autostartSetting{enabled: func() bool { return false }}
	path := filepath.Join(root, "Curio")
	if app, present := os.LookupEnv("APPIMAGE"); present {
		if !strings.HasSuffix(app, ".AppImage") || appImageMount(app) {
			return unavailable
		}
		path = app
	} else if appImageMount(root) || appImageMount(executable) {
		return unavailable
	}
	if strings.ContainsAny(path, "\r\n") || checkPath(path, true) != nil {
		return unavailable
	}
	if info, err := os.Lstat(path); err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0111 == 0 {
		return unavailable
	}
	config := os.Getenv("XDG_CONFIG_HOME")
	if !filepath.IsAbs(config) {
		home, _ := os.UserHomeDir()
		config = filepath.Join(home, ".config")
	}
	folder := filepath.Join(config, "autostart")
	file := filepath.Join(folder, "curio.desktop")
	execLine := `Exec="` + desktopExecPath(path) + `" --open none`
	enabled := func() bool {
		if checkPath(file, true) != nil {
			return false
		}
		data, err := readSmallFile(file)
		if err != nil {
			return false
		}
		text := "\n" + string(data) + "\n"
		return strings.Contains(text, "\n"+execLine+"\n") &&
			!strings.Contains(text, "\nHidden=true\n") &&
			!strings.Contains(text, "\nX-GNOME-Autostart-enabled=false\n")
	}
	return autostartSetting{available: true, enabled: enabled, set: func(on bool) error {
		if !on {
			if !enabled() {
				return nil
			}
			err := os.Remove(file)
			if errors.Is(err, fs.ErrNotExist) {
				return nil
			}
			return err
		}
		if err := checkPath(folder, false); err != nil {
			return err
		}
		if err := os.MkdirAll(folder, 0700); err != nil {
			return err
		}
		content := "[Desktop Entry]\nType=Application\nName=Curio\n" + execLine + "\nX-GNOME-Autostart-enabled=true\n"
		return writePrivate(file, []byte(content))
	}}
}

func appImageMount(path string) bool {
	return strings.HasPrefix(filepath.Clean(path), "/tmp/.mount_")
}

func desktopExecPath(path string) string {
	// Desktop entry string escaping is decoded before the Exec grammar.
	return strings.NewReplacer(`\`, `\\\\`, `"`, `\\"`, "`", "\\\\`", "$", `\\$`, "%", "%%", "\t", `\t`).Replace(path)
}
