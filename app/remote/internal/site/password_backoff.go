package site

import (
	"errors"
	"sync"
	"time"
)

const (
	accountFailureThreshold = 5
	peerFailureThreshold    = 10
	passwordFailureExpiry   = 15 * time.Minute
	passwordFailureLimit    = 100_000 // Per dimension, including unknown usernames.
)

type passwordRetryAfter time.Duration

func (passwordRetryAfter) Error() string { return errLimited.Error() }
func (passwordRetryAfter) Unwrap() error { return errLimited }

type passwordFailure struct {
	count, pending        int
	blockedUntil, expires time.Time
}

func (f passwordFailure) wait(now time.Time, threshold int) time.Duration {
	if wait := f.blockedUntil.Sub(now); wait > 0 {
		return wait
	}
	// Reserve the remaining attempts before releasing the lock. Once in backoff,
	// only one password check can run when the waiting period ends.
	if f.pending >= max(1, threshold-f.count) {
		return time.Second
	}
	return 0
}

type passwordFailures map[string]passwordFailure

func (failures passwordFailures) current(key string, now time.Time) passwordFailure {
	f := failures[key]
	if !now.Before(f.expires) {
		return passwordFailure{pending: f.pending}
	}
	return f
}

func (failures passwordFailures) prune(now time.Time) {
	for key, f := range failures {
		if f.pending == 0 && !now.Before(f.expires) {
			delete(failures, key)
		}
	}
}

func (failures passwordFailures) finish(key string, now time.Time, threshold int, rejected, reset bool) {
	f := failures.current(key, now)
	f.pending--
	switch {
	case reset:
		f = passwordFailure{pending: f.pending}
	case rejected:
		// 5, 10, 20, 40 and then 60 seconds. Saturate the counter at the cap.
		f.count = min(f.count+1, threshold+4)
		f.expires = now.Add(passwordFailureExpiry)
		if f.count >= threshold {
			delay := min((5*time.Second)<<(f.count-threshold), time.Minute)
			f.blockedUntil = now.Add(delay)
		}
	}
	if f.pending == 0 && f.count == 0 {
		delete(failures, key)
		return
	}
	failures[key] = f
}

type passwordBackoff struct {
	mu              sync.Mutex
	accounts, peers passwordFailures
	sweep           time.Time
}

func (b *passwordBackoff) begin(username, peer string, now time.Time) (func(time.Time, error), error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.accounts == nil {
		b.accounts = make(passwordFailures)
		b.peers = make(passwordFailures)
	}
	if !now.Before(b.sweep) {
		b.accounts.prune(now)
		b.peers.prune(now)
		b.sweep = now.Add(time.Minute)
	}
	account := b.accounts.current(username, now)
	source := b.peers.current(peer, now)
	if wait := max(account.wait(now, accountFailureThreshold), source.wait(now, peerFailureThreshold)); wait > 0 {
		return nil, passwordRetryAfter(wait)
	}
	_, knownAccount := b.accounts[username]
	_, knownPeer := b.peers[peer]
	if (username != "" && !knownAccount && len(b.accounts) >= passwordFailureLimit) ||
		(!knownPeer && len(b.peers) >= passwordFailureLimit) {
		return nil, errBusy
	}
	if username != "" {
		account.pending++
		b.accounts[username] = account
	}
	source.pending++
	b.peers[peer] = source
	return func(finished time.Time, err error) {
		b.mu.Lock()
		defer b.mu.Unlock()
		rejected := errors.Is(err, errLogin)
		if username != "" {
			b.accounts.finish(username, finished, accountFailureThreshold, rejected, err == nil)
		}
		// A successful login cannot erase failures against other names from this IP.
		b.peers.finish(peer, finished, peerFailureThreshold, rejected, false)
	}, nil
}
