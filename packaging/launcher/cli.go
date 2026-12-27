package main

import "errors"

const usage = `用法：Curio [--data <绝对目录>] [--open auto|desktop|browser|none]
      Curio --stop [--data <绝对目录>]
      Curio --version
      Curio --help
`

type options struct {
	action  string
	data    string
	opening string
}

func parseCLI(args []string) (options, error) {
	var opts options
	invalid := errors.New("启动参数无效或重复，请使用 --help 查看用法。")
	for len(args) > 0 {
		arg := args[0]
		args = args[1:]
		switch arg {
		case "--stop", "--version", "--help", "-h":
			if opts.action != "" {
				return opts, invalid
			}
			opts.action = arg
		case "--open", "--data":
			if len(args) == 0 || args[0] == "" || args[0][0] == '-' {
				return opts, invalid
			}
			value := args[0]
			args = args[1:]
			if arg == "--data" && opts.data == "" {
				opts.data = value
			} else if arg == "--open" && opts.opening == "" {
				switch value {
				case "auto", "desktop", "browser", "none":
					opts.opening = value
				default:
					return opts, invalid
				}
			} else {
				return opts, invalid
			}
		default:
			return opts, invalid
		}
	}
	if opts.action != "" && (opts.opening != "" || (opts.action != "--stop" && opts.data != "")) {
		return opts, invalid
	}
	return opts, nil
}
