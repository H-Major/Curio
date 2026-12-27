package main

import (
	"errors"
	"fmt"
	"os"
)

func main() {
	preparePlatform()
	os.Exit(run(os.Args[1:]))
}

func run(args []string) int {
	opts, err := parseCLI(args)
	if err != nil {
		consoleOutput()
		fmt.Fprintln(os.Stderr, err)
		return 2
	}
	if opts.action != "" {
		consoleOutput()
	}
	if opts.action == "--help" || opts.action == "-h" {
		fmt.Fprint(os.Stdout, usage)
		return 0
	}
	executable, _ := os.Executable()
	override, explicit := os.LookupEnv("CURIO_APP_ROOT")
	root, meta, err := packageRoot(executable, override, explicit)
	if err == nil && opts.action == "--version" {
		fmt.Fprintln(os.Stdout, meta.Version)
		return 0
	}
	if err == nil {
		err = runInstance(root, executable, opts)
	}
	if err != nil {
		if errors.Is(err, errServiceExit) {
			return 1 // The already-ready service logged its exit; stay quiet.
		}
		fmt.Fprintln(os.Stderr, err)
		if opts.action == "" {
			notifyFailure(err.Error())
		}
		return 1
	}
	return 0
}

func runInstance(root, executable string, opts options) error {
	data, err := instancePath(root, opts.data)
	if err != nil {
		return err
	}
	stop := opts.action == "--stop"
	folder, err := controlDir(data, !stop)
	if err != nil {
		return err
	}
	current := instance{root: root, data: data, run: folder}
	if stop {
		return stopCLI(current)
	}
	return current.launch(executable, opts)
}

func noDialog() bool {
	_, ssh := os.LookupEnv("SSH_CONNECTION")
	_, tty := os.LookupEnv("SSH_TTY")
	return os.Getenv("CURIO_NO_DIALOG") == "1" || ssh || tty
}
