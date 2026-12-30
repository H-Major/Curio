package site

import (
	"database/sql"
	"errors"
	"sync"
	"sync/atomic"
	"time"

	"github.com/google/uuid"
)

type usageKey struct{ account, month string }
type amount struct{ up, down int64 }

func (a amount) plus(v amount) amount { return amount{a.up + v.up, a.down + v.down} }

// pending and inFlight are disjoint. A batch is immutable until the SQL
// cursor confirms its commit, including after an ambiguous commit result.
type ledger struct {
	db     *sql.DB
	writer string
	batch  int64
	// flushMu also excludes a query between SQL commit and dropping inFlight.
	flushMu           sync.Mutex
	mu                sync.Mutex
	pending, inFlight map[usageKey]amount
	totals            map[usageKey]amount
	unsaved           int64
	failed            atomic.Bool
	wake, stop        chan struct{}
	ended             chan error
}

func newLedger(db *sql.DB) *ledger {
	l := &ledger{db: db, writer: uuid.NewString(), pending: map[usageKey]amount{}, wake: make(chan struct{}, 1), stop: make(chan struct{}), ended: make(chan error, 1)}
	go l.run()
	return l
}

func (l *ledger) run() {
	timer := time.NewTicker(time.Second)
	defer timer.Stop()
	for {
		select {
		case <-l.stop:
			if err := l.flush(); err != nil {
				l.ended <- err
				return
			}
			// Writes that accumulated behind a previously failed batch.
			l.ended <- l.flush()
			return
		case <-l.wake:
		case <-timer.C:
		}
		l.flush()
	}
}

func (l *ledger) close() error { close(l.stop); return <-l.ended }

// Active account counters stay in memory across batch exchanges. On a miss,
// read a stable persisted base, then add exactly those increments not in it.
func (l *ledger) total(k usageKey) (amount, error) {
	l.mu.Lock()
	v, ok := l.totals[k]
	l.mu.Unlock()
	if ok {
		return v, nil
	}
	l.flushMu.Lock()
	defer l.flushMu.Unlock()
	var a amount
	err := l.db.QueryRow("SELECT up_bytes,down_bytes FROM usage_month WHERE account_id=? AND month=?", k.account, k.month).Scan(&a.up, &a.down)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return amount{}, err
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	a = a.plus(l.inFlight[k]).plus(l.pending[k])
	if l.totals == nil || len(l.totals) >= 8192 {
		l.totals = map[usageKey]amount{}
	}
	l.totals[k] = a
	return a, nil
}

func (l *ledger) add(k usageKey, v amount) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.pending[k] = l.pending[k].plus(v)
	if prev, ok := l.totals[k]; ok {
		l.totals[k] = prev.plus(v)
	}
	l.unsaved += v.up + v.down
	if l.unsaved >= 1<<20 && !l.failed.Load() {
		select {
		case l.wake <- struct{}{}:
		default:
		}
	}
	return nil
}

func (l *ledger) flush() error {
	l.flushMu.Lock()
	defer l.flushMu.Unlock()
	l.mu.Lock()
	if len(l.inFlight) == 0 {
		if len(l.pending) == 0 {
			l.mu.Unlock()
			return nil
		}
		l.inFlight, l.pending = l.pending, map[usageKey]amount{}
		l.unsaved = 0
		l.batch++
	}
	l.mu.Unlock()
	err := l.commit(l.batch, l.inFlight)
	l.failed.Store(err != nil)
	if err == nil {
		l.inFlight = nil
	}
	return err
}

func (l *ledger) commit(batch int64, rows map[usageKey]amount) error {
	return transaction(l.db, func(tx *sql.Tx) error {
		var last int64
		err := tx.QueryRow("SELECT last_batch FROM usage_cursor WHERE writer_id=?", l.writer).Scan(&last)
		if err != nil && !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		if batch <= last {
			return nil
		}
		if batch != last+1 {
			return errConflict
		}
		now := time.Now().Unix()
		for k, v := range rows {
			_, err = tx.Exec(`INSERT INTO usage_month VALUES(?,?,?,?,1,?)
                ON CONFLICT(account_id,month) DO UPDATE SET
                up_bytes=up_bytes+excluded.up_bytes,down_bytes=down_bytes+excluded.down_bytes,
                revision=revision+1,updated_at=excluded.updated_at`, k.account, k.month, v.up, v.down, now)
			if err != nil {
				return err
			}
		}
		_, err = tx.Exec(`INSERT INTO usage_cursor VALUES(?,?,?)
          ON CONFLICT(writer_id) DO UPDATE SET last_batch=excluded.last_batch,updated_at=excluded.updated_at`, l.writer, batch, now)
		return err
	})
}

func (s *Site) summary(id string) (map[string]any, error) {
	plan, err := s.Plan(id)
	if err != nil {
		return nil, err
	}
	month, up, down, err := s.Usage(id)
	if err != nil {
		return nil, err
	}
	active, waiting := 0, 0
	if s.usage != nil {
		active, waiting = s.usage(id)
	}
	return map[string]any{"month": month, "used_bytes": up + down, "monthly_bytes": plan.MonthlyBytes,
		"active": active, "slots": plan.Slots, "waiting": waiting, "overage": up+down >= plan.MonthlyBytes,
		"revision": s.now().UnixMilli()}, nil
}
