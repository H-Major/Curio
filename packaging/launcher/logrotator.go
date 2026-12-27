package main

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"
	"unicode"
)

const maxLogSize = 2 * 1024 * 1024
const fallbackError = "Curio 启动失败，请查看本机启动日志或核对配置。"

var ansiEscape = regexp.MustCompile(`\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))`)
var sensitiveLine = regexp.MustCompile(`(?i)traceback|(?:[a-z]:[\\/]|(^|[\s"'=])[/\\]\S)|://|password|token|secret|key\s*=|authorization|cookie`)

type launcherLog struct {
	mu   sync.Mutex
	path string
	file *os.File
	size int64
}

func newLauncherLog(run string) (*launcherLog, error) {
	log := &launcherLog{path: filepath.Join(run, "launcher.log")}
	if err := checkRegularTarget(log.path + ".1"); err != nil {
		return nil, err
	}
	return log, log.open()
}

func (log *launcherLog) open() error {
	file, err := openRegular(log.path, os.O_CREATE|os.O_RDWR)
	if err != nil {
		return err
	}
	size, err := file.Seek(0, io.SeekEnd)
	if err == nil {
		err = file.Chmod(0600)
	}
	if err != nil {
		file.Close()
		return err
	}
	log.file, log.size = file, size
	return nil
}

func (log *launcherLog) rotate() error {
	err := errors.Join(log.file.Sync(), log.file.Close())
	log.file = nil
	if err != nil {
		return err
	}
	if err := checkRegularTarget(log.path + ".1"); err != nil {
		return err
	}
	if err := replaceFile(log.path, log.path+".1"); err != nil {
		return err
	}
	return log.open()
}

func (log *launcherLog) Write(p []byte) (int, error) {
	log.mu.Lock()
	defer log.mu.Unlock()
	written := 0
	for len(p) != 0 {
		if log.file == nil {
			return written, os.ErrClosed
		}
		if log.size >= maxLogSize {
			if err := log.rotate(); err != nil {
				return written, err
			}
		}
		chunk := min(len(p), int(maxLogSize-log.size))
		n, err := log.file.Write(p[:chunk])
		log.size += int64(n)
		written += n
		if err != nil {
			return written, err
		}
		p = p[n:]
	}
	return written, nil
}

func (log *launcherLog) event(message string) {
	fmt.Fprintf(log, "%s [launcher] %s\n", time.Now().UTC().Format(time.RFC3339), message)
}

func (log *launcherLog) Close() {
	log.mu.Lock()
	defer log.mu.Unlock()
	if log.file != nil {
		log.file.Close()
		log.file = nil
	}
}

// Child writes must keep draining even if the instance disk fills up.
type childOutput struct {
	log  *launcherLog
	tail *stderrTail
}

func (output childOutput) Write(p []byte) (int, error) {
	if output.tail != nil {
		output.tail.capture(p)
	}
	_, _ = output.log.Write(p)
	return len(p), nil
}

type stderrTail struct {
	lines [32]string
	next  int
	line  []byte
	long  bool
}

func (tail *stderrTail) capture(p []byte) {
	for len(p) > 0 {
		line, rest, newline := bytes.Cut(p, []byte{'\n'})
		room := 512 - len(tail.line)
		tail.long = tail.long || len(line) > room
		tail.line = append(tail.line, line[:min(room, len(line))]...)
		if newline {
			tail.finishLine()
		}
		p = rest
	}
}

func (tail *stderrTail) finishLine() {
	line := strings.TrimSpace(string(tail.line))
	if line != "" {
		if tail.long {
			line = fallbackError // A truncated line cannot be reliably redacted.
		}
		tail.lines[tail.next] = line
		tail.next = (tail.next + 1) % len(tail.lines)
	}
	tail.long = false
	tail.line = tail.line[:0]
}

func (tail *stderrTail) diagnostic() string {
	tail.finishLine()
	for offset := 1; offset <= len(tail.lines); offset++ {
		line := tail.lines[(tail.next+len(tail.lines)-offset)%len(tail.lines)]
		line = ansiEscape.ReplaceAllString(line, "")
		line = strings.TrimSpace(strings.Map(func(r rune) rune {
			if unicode.IsControl(r) || unicode.Is(unicode.Cf, r) {
				return -1
			}
			return r
		}, line))
		if line == "" {
			continue
		}
		if sensitiveLine.MatchString(line) {
			return fallbackError
		}
		runes := []rune(line)
		return string(runes[:min(len(runes), 240)])
	}
	return fallbackError
}
