package site

import (
	"context"
	"crypto/tls"
	"curio/remote/internal/direct"
	"database/sql"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"golang.org/x/term"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const help = `Usage: curio-relay <command> [--config site.toml] [options]
  init --origin https://host[:port] [--listen host:port] [--data-dir dir]
       [--tls-mode acme|files|self_signed|proxy] [--auth-mode invite_code|static_token|none]
  admin claim|reissue|reset (interactive terminal only)
  check | serve | reload | stats | cert fingerprint
  plan set --id NAME --slots N [--normal-bytes-per-second N] [--daily-bytes N] --monthly-bytes N --overage-bytes-per-second N
  invite issue [--plan NAME] [--max-uses N] [--count N] [--ttl 7d] [--batch name] [--note text]
  invite list [--batch name] | invite revoke (--id UUID | --batch name) [--suspend-issued]
  account usage|ban|unban --id UUID
  account plan --id UUID [--slots N] [--normal-bytes-per-second N] [--daily-bytes N] [--monthly-bytes N] [--overage-bytes-per-second N]`

func parse(args []string) (command, Config, string, error) {
	var c command
	var cfg Config
	var path string
	if len(args) == 0 {
		return c, cfg, path, errInvalid
	}
	c.Op = args[0]
	args = args[1:]
	switch c.Op {
	case "admin", "cert", "invite", "account", "plan":
		if len(args) == 0 {
			return c, cfg, path, errInvalid
		}
		c.Op += " " + args[0]
		args = args[1:]
	}
	f := flag.NewFlagSet("curio-relay", flag.ContinueOnError)
	f.SetOutput(io.Discard)
	f.StringVar(&path, "config", "site.toml", "")
	switch c.Op {
	case "init":
		f.StringVar(&cfg.Origin, "origin", "", "")
		f.StringVar(&cfg.DataDir, "data-dir", "", "")
		f.StringVar(&cfg.Listen, "listen", "", "")
		f.StringVar(&cfg.AuthMode, "auth-mode", "invite_code", "")
		f.StringVar(&cfg.TLSMode, "tls-mode", "", "")
		f.StringVar(&cfg.TokenFile, "token-file", "", "")
		f.StringVar(&cfg.CertFile, "cert-file", "", "")
		f.StringVar(&cfg.KeyFile, "key-file", "", "")
		f.StringVar(&cfg.TrustedProxy, "trusted-proxy", "", "")
	case "invite issue":
		f.IntVar(&c.Count, "count", 1, "")
		f.IntVar(&c.MaxUses, "max-uses", 1, "")
		f.StringVar(&c.Plan, "plan", "default", "")
		f.StringVar(&c.Note, "note", "", "")
		f.StringVar(&c.Batch, "batch", "", "")
		f.Func("ttl", "", func(v string) error {
			if days, ok := strings.CutSuffix(v, "d"); ok {
				i, err := strconv.Atoi(days)
				if err != nil || i <= 0 || i > 36500 {
					return errInvalid
				}
				c.TTL = time.Duration(i) * 24 * time.Hour
				return nil
			}
			duration, err := time.ParseDuration(v)
			if err != nil || duration < time.Second {
				return errInvalid
			}
			c.TTL = duration
			return nil
		})
	case "invite list", "invite revoke":
		f.StringVar(&c.ID, "id", "", "")
		f.StringVar(&c.Batch, "batch", "", "")
		f.BoolVar(&c.Suspend, "suspend-issued", false, "")
	case "account plan", "plan set":
		f.IntVar(&c.Slots, "slots", 0, "")
		for name, dest := range map[string]**int64{"daily-bytes": &c.Daily, "normal-bytes-per-second": &c.NormalRate} {
			f.Func(name, "", func(v string) error {
				n, err := strconv.ParseInt(v, 10, 64)
				if err != nil || n < 0 {
					return errInvalid
				}
				*dest = &n
				return nil
			})
		}
		f.Int64Var(&c.Monthly, "monthly-bytes", 0, "")
		f.Int64Var(&c.Rate, "overage-bytes-per-second", 0, "")
		fallthrough
	case "account usage", "account ban", "account unban":
		f.StringVar(&c.ID, "id", "", "")
	case "admin claim", "admin reissue", "admin reset", "check", "serve", "reload", "stats", "cert fingerprint":
	default:
		return c, cfg, path, errInvalid
	}
	if f.Parse(args) != nil || f.NArg() != 0 {
		return c, cfg, path, errInvalid
	}
	path, err := filepath.Abs(path)
	return c, cfg, path, err
}

func Main(factory func(*Site) http.Handler) {
	if len(os.Args) < 2 || os.Args[1] == "--help" {
		fmt.Println(help)
		return
	}
	if err := run(os.Args[1:], factory, os.Stdout); err != nil {
		// Never print command arguments, parser input or certificate details.
		problem := "operation failed; check site configuration and permissions"
		switch {
		case errors.Is(err, errInvalid):
			problem = help
		case errors.Is(err, os.ErrExist):
			problem = "site files already exist"
		case errors.Is(err, os.ErrNotExist):
			problem = "missing site file or service socket"
		case errors.Is(err, sql.ErrNoRows):
			problem = "site metadata does not match"
		case errors.Is(err, syscall.EADDRINUSE):
			problem = "listener already in use"
		}
		fmt.Fprintln(os.Stderr, problem)
		os.Exit(1)
	}
}

func run(args []string, factory func(*Site) http.Handler, out io.Writer) error {
	op, initial, path, err := parse(args)
	if err != nil {
		return err
	}
	result := json.NewEncoder(out)
	if op.Op == "init" {
		env, err := initialize(path, initial)
		if err != nil {
			return err
		}
		return result.Encode(map[string]any{"ok": true, "fingerprint": env.fingerprint()})
	}
	c, err := readConfig(path)
	if err != nil {
		return err
	}
	if op.Op != "serve" && op.Op != "check" {
		if strings.HasPrefix(op.Op, "admin ") {
			if out != os.Stdout || !term.IsTerminal(int(os.Stdout.Fd())) || !term.IsTerminal(int(os.Stdin.Fd())) {
				return errDenied
			}
			if op.Op == "admin reset" {
				read := func(label string) (string, error) {
					fmt.Fprint(out, label)
					b, err := term.ReadPassword(int(os.Stdin.Fd()))
					fmt.Fprintln(out)
					return string(b), err
				}
				first, err := read("New admin password (12+ characters, max 72 bytes): ")
				if err != nil {
					return err
				}
				confirm, err := read("Confirm password: ")
				if err != nil || confirm != first || !goodPassword(first) {
					return errInvalid
				}
				op.Password = first
			}
		}
		payload, err := sendCommand(c.DataDir, op)
		if err != nil {
			return err
		}
		return result.Encode(payload)
	}
	instance, err := lock(c.DataDir)
	if err != nil {
		return err
	}
	defer instance.Close()
	if op.Op == "check" {
		env, err := loadEnv(c)
		if err != nil {
			return err
		}
		file := filepath.Join(c.DataDir, "relay.sqlite3")
		if err := privateFile(file); err != nil {
			return err
		}
		db, err := connect(file)
		if err != nil {
			return err
		}
		defer db.Close()
		test := Site{db: db}
		if err = test.restore(c.Origin); err != nil {
			return err
		}
		if err = test.loadCA(c.DataDir); err != nil {
			return err
		}
		l, err := net.Listen("tcp", c.Listen)
		if err != nil {
			return err
		}
		l.Close()
		return result.Encode(map[string]any{"ok": true, "fingerprint": env.fingerprint()})
	}
	s, err := open(c)
	if err != nil {
		return err
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	stopReleases := s.startIntroReleases(ctx, c.DataDir)
	defer stopReleases()
	return errors.Join(s.serve(ctx, path, factory(s)), s.Close())
}

type connKey struct{}

func (s *Site) serve(ctx context.Context, path string, relay http.Handler) error {
	env := s.current.Load()
	gateway := s.Handler(relay)
	listener, err := listenControl(env.DataDir)
	if err != nil {
		return err
	}
	defer listener.Close()

	tcp, err := net.Listen("tcp", env.Listen)
	if err != nil {
		return err
	}
	defer tcp.Close()
	if env.STUNListen != "" {
		udp, e := net.ListenPacket("udp", env.STUNListen)
		if e != nil {
			return e
		}
		defer udp.Close()
		go direct.ServeBinding(udp, func(ip string) bool { return s.limits.allow("binding", ip, 120, 120, s.now()) })
	}
	if err := s.startManagement(path, os.Stdout, term.IsTerminal(int(os.Stdout.Fd())) && term.IsTerminal(int(os.Stdin.Fd()))); err != nil {
		return err
	}
	adminDone := make(chan struct{})
	go func() { defer close(adminDone); s.control(listener, path) }()
	defer func() { listener.Close(); <-adminDone }()
	server := http.Server{
		ReadHeaderTimeout: 10 * time.Second, IdleTimeout: 90 * time.Second, MaxHeaderBytes: 32 << 10,
		// The default HTTP error logger includes peer addresses.
		ErrorLog: log.New(io.Discard, "", 0),
		ConnContext: func(ctx context.Context, c net.Conn) context.Context {
			ip, _, _ := net.SplitHostPort(c.RemoteAddr().String())
			if ip == env.TrustedProxy {
				return ctx
			}
			ok := s.limits.allow("connect", ip, 120, 120, s.now())
			return context.WithValue(ctx, connKey{}, ok)
		},
		Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			ok, present := r.Context().Value(connKey{}).(bool)
			if !present && s.Config().TrustedProxy != "" {
				// A trusted frontend may reuse one connection for many
				// users. Attribute WebSocket admissions to its validated IP.
				if r.Header.Get("Upgrade") != "" && !s.limits.allow("connect", s.current.Load().peer(r), 120, 120, s.now()) {
					s.failure(w, errLimited)
					return
				}
			}
			if present && !ok {
				w.Header().Set("Connection", "close")
				s.failure(w, errLimited)
				return
			}
			gateway.ServeHTTP(w, r)
		}),
	}
	done := make(chan error, 1)
	go func() {
		if env.tls == nil {
			done <- server.Serve(tcp)
			return
		}
		server.TLSConfig = &tls.Config{
			MinVersion:         tls.VersionTLS12,
			GetConfigForClient: func(_ *tls.ClientHelloInfo) (*tls.Config, error) { return s.current.Load().tls, nil },
		}
		done <- server.ServeTLS(tcp, "", "")
	}()
	defer server.Close()
	sweep := time.NewTicker(time.Minute)
	defer sweep.Stop()
	for {
		select {
		case err := <-done:
			return err
		case <-sweep.C:
			s.cleanup()
			s.cleanupManagement()
		case <-ctx.Done():
			s.draining.Store(true)
			deadline := time.Now().Add(15 * time.Second)
			if handler, ok := relay.(interface{ Drain(time.Time) }); ok {
				handler.Drain(deadline)
			}
			stop, cancel := context.WithDeadline(context.Background(), deadline)
			err := server.Shutdown(stop)
			cancel()
			if handler, ok := relay.(io.Closer); ok {
				err = errors.Join(err, handler.Close())
			}
			return err
		}
	}
}

func (s *Site) cleanup() {
	now := s.now()
	s.db.Exec("DELETE FROM browser_codes WHERE expires_at<=?", now.Unix())
	s.db.Exec("DELETE FROM logins WHERE expires_at<=? AND NOT EXISTS (SELECT 1 FROM browser_codes WHERE login_id=logins.id)", now.Unix())
	s.presence.Lock()
	for id, last := range s.presence.seen {
		if now.Sub(last) > time.Hour {
			delete(s.presence.seen, id)
		}
	}
	s.presence.Unlock()
}
