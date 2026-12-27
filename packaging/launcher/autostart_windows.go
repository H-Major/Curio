package main

import (
	"errors"
	"os"
	"path/filepath"
	"strings"

	"golang.org/x/sys/windows/registry"
)

const startupKey = `Software\Microsoft\Windows\CurrentVersion\Run`

func startupSetting(root, executable string) autostartSetting {
	path := filepath.Join(root, "Curio.exe")
	if checkPath(path, true) != nil {
		return autostartSetting{enabled: func() bool { return false }}
	}
	return registryStartup(registry.CURRENT_USER, startupKey, `"`+path+`" --open none`)
}

func registryStartup(hive registry.Key, path, command string) autostartSetting {
	enabled := func() bool {
		key, err := registry.OpenKey(hive, path, registry.QUERY_VALUE)
		if err != nil {
			return false
		}
		defer key.Close()
		value, kind, err := key.GetStringValue("Curio")
		return err == nil && kind == registry.SZ && strings.EqualFold(value, command)
	}
	return autostartSetting{available: true, enabled: enabled, set: func(on bool) error {
		if on {
			key, _, err := registry.CreateKey(hive, path, registry.SET_VALUE)
			if err != nil {
				return err
			}
			defer key.Close()
			return key.SetStringValue("Curio", command)
		}
		if !enabled() {
			return nil
		}
		key, err := registry.OpenKey(hive, path, registry.SET_VALUE)
		if err != nil {
			return err
		}
		defer key.Close()
		err = key.DeleteValue("Curio")
		if errors.Is(err, os.ErrNotExist) {
			return nil
		}
		return err
	}}
}
