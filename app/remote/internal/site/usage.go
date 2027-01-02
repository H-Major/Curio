package site

import (
	"database/sql"
	"errors"
	"sync"
	"sync/atomic"
	"time"

	"github.com/google/uuid"
)

type usageKey struct{ account, period string }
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
	query := "SELECT up_bytes,down_bytes FROM usage_month WHERE account_id=? AND month=?"
	if len(k.period) == len(time.DateOnly) {
		query = "SELECT up_bytes,down_bytes FROM usage_day WHERE account_id=? AND day=?"
	}
	err := l.db.QueryRow(query, k.account, k.period).Scan(&a.up, &a.down)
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
	// Both periods move to the same immutable batch. Count payload only once.
	for _, key := range [...]usageKey{k, {k.account, k.period[:7]}} {
		l.pending[key] = l.pending[key].plus(v)
		if prev, ok := l.totals[key]; ok {
			l.totals[key] = prev.plus(v)
		}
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
			const update = " DO UPDATE SET up_bytes=up_bytes+excluded.up_bytes,down_bytes=down_bytes+excluded.down_bytes,revision=revision+1,updated_at=excluded.updated_at"
			query := "INSERT INTO usage_month VALUES(?,?,?,?,1,?) ON CONFLICT(account_id,month)" + update
			if len(k.period) == len(time.DateOnly) {
				query = "INSERT INTO usage_day VALUES(?,?,?,?,1,?) ON CONFLICT(account_id,day)" + update
			}
			_, err = tx.Exec(query, k.account, k.period, v.up, v.down, now)
			if err != nil {
				return err
			}
		}
		_, err = tx.Exec(`INSERT INTO usage_cursor VALUES(?,?,?)
          ON CONFLICT(writer_id) DO UPDATE SET last_batch=excluded.last_batch,updated_at=excluded.updated_at`, l.writer, batch, now)
		return err
	})
}

// Usage pins both counters to one UTC date for admission, dispatch and display.
type Usage struct {
	Plan
	Day         string
	Today, Used int64
}

func (l *ledger) usage(id, day string) (Usage, error) {
	dk, mk := usageKey{id, day}, usageKey{id, day[:7]}
	l.mu.Lock()
	d, dok := l.totals[dk]
	m, mok := l.totals[mk]
	l.mu.Unlock()
	if !dok || !mok {
		var err error
		if d, err = l.total(dk); err != nil {
			return Usage{}, err
		}
		if m, err = l.total(mk); err != nil {
			return Usage{}, err
		}
	}
	return Usage{Day: day, Today: d.up + d.down, Used: m.up + m.down}, nil
}

func (s *Site) Usage(id string) (Usage, error) {
	p, err := s.Plan(id)
	if err != nil {
		return Usage{}, err
	}
	u, err := s.ledger.usage(id, s.now().UTC().Format(time.DateOnly))
	u.Plan = p
	return u, err
}

func (u Usage) Remaining() int64 {
	left := u.MonthlyBytes - u.Used
	if u.DailyBytes > 0 {
		left = min(left, u.DailyBytes-u.Today)
	}
	return max(0, left)
}

func (u Usage) Summary(active, waiting int, revision int64) map[string]any {
	return map[string]any{"month": u.Day[:7], "used_bytes": u.Used, "monthly_bytes": u.MonthlyBytes,
		"day": u.Day, "today_bytes": u.Today, "daily_bytes": u.DailyBytes,
		"normal_bytes_per_second": u.NormalBytesPerSecond, "overage_bytes_per_second": u.OverageBytesPerSecond,
		"active": active, "slots": u.Slots, "waiting": waiting, "overage": u.Remaining() == 0, "revision": revision}
}

func (s *Site) summary(id string) (map[string]any, error) {
	u, err := s.Usage(id)
	if err != nil {
		return nil, err
	}
	active, waiting := 0, 0
	if s.usage != nil {
		active, waiting = s.usage(id)
	}
	return u.Summary(active, waiting, s.now().UnixMilli()), nil
}
