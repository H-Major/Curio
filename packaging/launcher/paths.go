package main

import (
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"time"
	"unicode/utf8"
)

const markerName = "curio-package.json"
const smallFileLimit = 16 * 1024

var (
	errPackage = errors.New("Curio 安装目录或 curio-package.json 无效，请重新安装。")
	errData    = errors.New("请使用安装目录之外、不含链接的本地绝对目录，且仅允许当前账号访问实例目录。")
	errPython  = errors.New("Curio 安装包缺少内置 Python 或服务入口，请重新安装。")
	versionRE  = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)
	formatRE   = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]*$`)
	pythonRE   = regexp.MustCompile(`^3\.12\.[0-9]+$`)
	digestRE   = regexp.MustCompile(`^[0-9a-f]{64}$`)
	stampRE    = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z$`)
)

type packageMeta struct {
	Distribution string `json:"distribution"`
	Schema       int    `json:"schema_version"`
	Version      string `json:"version"`
	Target       string `json:"target"`
	Format       string `json:"format"`
	BuiltAt      string `json:"built_at"`
	Python       string `json:"python_version"`
	NodeSHA      string `json:"node_sha256"`
}

func packageRoot(executable, override string, explicit bool) (string, packageMeta, error) {
	var meta packageMeta
	root := override
	if !explicit {
		actual, err := filepath.EvalSymlinks(executable)
		if err != nil {
			return "", meta, errPackage
		}
		root = filepath.Dir(actual)
		contents := filepath.Dir(root)
		if runtime.GOOS == "darwin" && filepath.Base(root) == "MacOS" &&
			filepath.Base(contents) == "Contents" && filepath.Ext(filepath.Dir(contents)) == ".app" {
			if _, err := os.Lstat(filepath.Join(root, markerName)); errors.Is(err, fs.ErrNotExist) {
				root = filepath.Join(contents, "Resources")
			}
		}
	}
	if checkPath(root, true) != nil {
		return "", meta, errPackage
	}
	root = filepath.Clean(root)
	raw, err := readSmallFile(filepath.Join(root, markerName))
	if err != nil || json.Unmarshal(raw, &meta) != nil || meta.Schema != 1 ||
		!versionRE.MatchString(meta.Version) || !formatRE.MatchString(meta.Format) ||
		!pythonRE.MatchString(meta.Python) || !digestRE.MatchString(meta.NodeSHA) {
		return "", meta, errPackage
	}
	switch meta.Target {
	case "windows-x64", "windows-arm64", "linux-x64", "linux-arm64", "macos-arm64":
	default:
		return "", meta, errPackage
	}
	if _, err = time.Parse(time.RFC3339, meta.BuiltAt); err != nil || !stampRE.MatchString(meta.BuiltAt) {
		return "", meta, errPackage
	}
	return root, meta, nil
}

func defaultData(platform, home, local, xdg string) string {
	switch platform {
	case "windows":
		if !filepath.IsAbs(local) {
			local = filepath.Join(home, "AppData", "Local")
		}
		return filepath.Join(local, "Curio", "instance")
	case "darwin":
		return filepath.Join(home, "Library", "Application Support", "Curio", "instance")
	default:
		if !filepath.IsAbs(xdg) {
			xdg = filepath.Join(home, ".local", "share")
		}
		return filepath.Join(xdg, "curio", "instance")
	}
}

func instancePath(root, explicit string) (string, error) {
	data := explicit
	if data == "" {
		var ok bool
		data, ok = os.LookupEnv("CURIO_DATA")
		if !ok {
			home, _ := os.UserHomeDir()
			data = defaultData(runtime.GOOS, home, os.Getenv("LOCALAPPDATA"), os.Getenv("XDG_DATA_HOME"))
		}
	}
	if checkPath(data, false) != nil || containsPath(root, data) {
		return "", errData
	}
	return filepath.Clean(data), nil
}

func containsPath(parent, path string) bool {
	rel, err := filepath.Rel(parent, path)
	return err == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(os.PathSeparator))
}

// Validate from the volume root down so that even inspection doesn't traverse
// existing symlinks or reparse points. Missing descendants may be created later.
func checkPath(path string, mustExist bool) error {
	if !filepath.IsAbs(path) || !validVolume(path) {
		return fs.ErrInvalid
	}
	parts := strings.FieldsFunc(path[len(filepath.VolumeName(path)):], func(r rune) bool {
		return r < 128 && os.IsPathSeparator(uint8(r))
	})
	for _, part := range parts {
		if part == ".." {
			return fs.ErrInvalid
		}
	}
	current := filepath.VolumeName(path) + string(os.PathSeparator)
	for index, part := range parts {
		current = filepath.Join(current, part)
		info, err := os.Lstat(current)
		if errors.Is(err, fs.ErrNotExist) && !mustExist {
			return nil
		}
		if err != nil {
			return err
		}
		if isLink(info) || (index < len(parts)-1 && !info.IsDir()) {
			return fs.ErrInvalid
		}
	}
	return nil
}

func controlDir(data string, create bool) (string, error) {
	run := filepath.Join(data, ".launcher")
	if checkPath(run, false) != nil {
		return "", errData
	}
	for _, dir := range []string{data, run} {
		if create {
			if err := makePrivateDir(dir); err != nil {
				return "", errData
			}
		}
		info, err := os.Lstat(dir)
		if !create && errors.Is(err, fs.ErrNotExist) {
			return "", nil
		}
		if err != nil || !info.IsDir() || isLink(info) || !privateDir(info) {
			return "", errData
		}
	}
	return run, nil
}

func bundledFiles(root string) (string, string, error) {
	python := filepath.Join(root, "python", "python.exe")
	if runtime.GOOS != "windows" {
		python = filepath.Join(root, "python", "bin", "python3")
		if _, err := os.Lstat(python); errors.Is(err, fs.ErrNotExist) {
			python = filepath.Join(root, "python", "bin", "python")
		}
	}
	script := filepath.Join(root, "app", "backend", "src", "main.py")
	for _, path := range []string{python, script} {
		if checkPath(path, true) != nil {
			return "", "", errPython
		}
		info, err := os.Lstat(path)
		if err != nil || isLink(info) || !info.Mode().IsRegular() {
			return "", "", errPython
		}
	}
	return python, script, nil
}

func readSmallFile(path string) ([]byte, error) {
	file, err := openRegular(path, os.O_RDONLY)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	raw, err := io.ReadAll(io.LimitReader(file, smallFileLimit+1))
	if len(raw) > smallFileLimit || !utf8.Valid(raw) {
		return nil, fs.ErrInvalid
	}
	return raw, err
}

func writePrivate(path string, data []byte) error {
	dir := filepath.Dir(path)
	if err := checkPath(dir, true); err != nil {
		return err
	}
	if err := checkRegularTarget(path); err != nil {
		return err
	}
	file, err := os.CreateTemp(dir, ".curio-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	_, err = file.Write(data)
	if err == nil {
		err = file.Sync()
	}
	closeErr := file.Close()
	if err != nil || closeErr != nil {
		return errors.Join(err, closeErr)
	}
	return replaceFile(file.Name(), path)
}

func checkRegularTarget(path string) error {
	file, err := openRegular(path, os.O_RDONLY)
	if errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	return file.Close()
}
