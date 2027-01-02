// Package quota schedules bounded, in-memory frames per account. One sender
// owns the token bucket. No scheduler lock is held during I/O or settlement.
package quota

import (
	"context"
	"sync"
	"time"
)

const quantum = 16 << 10

type Policy struct {
	Day                         string
	Remaining, NormalRate, Rate int64
	Interactive, File           int
}
type Job struct {
	Ctx          context.Context
	File         bool
	Size         int
	Link, Stream string
	Send         func() error
	Commit       func(string)
	Drop         func()
}

// Round-robin first between machines and then between each machine's
// streams. Multiple downloads on a single machine cannot crowd out others.
type streams struct {
	order []string
	jobs  map[string][]Job
}
type queue struct {
	order   []string
	links   map[string]*streams
	balance int
}

func (q *queue) push(j Job) {
	if q.links == nil {
		q.links = map[string]*streams{}
	}
	l := q.links[j.Link]
	if l == nil {
		l = &streams{jobs: map[string][]Job{}}
		q.order = append(q.order, j.Link)
		q.links[j.Link] = l
	}
	if len(l.jobs[j.Stream]) == 0 {
		l.order = append(l.order, j.Stream)
	}
	l.jobs[j.Stream] = append(l.jobs[j.Stream], j)
}
func (q *queue) peek() Job {
	l := q.links[q.order[0]]
	return l.jobs[l.order[0]][0]
}
func (q *queue) pop() {
	link := q.order[0]
	q.order = q.order[1:]
	l := q.links[link]
	key := l.order[0]
	l.order = l.order[1:]
	jobs := l.jobs[key]
	jobs[0] = Job{}
	if len(jobs) > 1 {
		l.order = append(l.order, key)
		l.jobs[key] = jobs[1:]
	} else {
		delete(l.jobs, key)
	}
	if len(l.order) > 0 {
		q.order = append(q.order, link)
	} else {
		delete(q.links, link)
	}
}

type Scheduler struct {
	mu                   sync.Mutex
	queues               [2]queue
	active               bool
	at                   time.Time
	normalTokens, tokens float64
	month                string
	current              int
	Policy               func() (Policy, error)
}

func (s *Scheduler) Submit(j Job) {
	s.mu.Lock()
	defer s.mu.Unlock()
	i := 0
	if j.File {
		i = 1
	}
	s.queues[i].push(j)
	if !s.active {
		s.active = true
		go s.run()
	}
}
func (s *Scheduler) delay(now time.Time, p Policy, size int) time.Duration {
	// Keep the monthly overage bucket across midnight. The daily allowance
	// recovers independently, unless the monthly allowance is also spent.
	if s.month != p.Day[:7] {
		s.month = p.Day[:7]
		s.at = now
		s.tokens, s.normalTokens = 4*quantum, 4*quantum
	}
	elapsed := now.Sub(s.at).Seconds()
	s.at = now
	normal, extra := float64(size), float64(max(0, int64(size)-p.Remaining))
	wait := float64(0)
	if p.NormalRate > 0 {
		rate := float64(p.NormalRate)
		s.normalTokens = min(4*quantum, s.normalTokens+elapsed*rate)
		wait = (normal - s.normalTokens) / rate
	} else {
		normal = 0
	}
	rate := float64(max(1, p.Rate))
	s.tokens = min(4*quantum, s.tokens+elapsed*rate)
	wait = max(wait, (extra-s.tokens)/rate)
	if wait > 0 {
		return min(100*time.Millisecond, time.Duration(wait*1e9)+time.Microsecond)
	}
	s.normalTokens -= normal
	s.tokens -= extra
	return 0
}
func (s *Scheduler) run() {
	var p Policy
	for {
		s.mu.Lock()
		if len(s.queues[0].order)+len(s.queues[1].order) == 0 {
			s.active = false
			s.mu.Unlock()
			return
		}
		s.mu.Unlock()
		next, err := s.Policy()
		if err == nil {
			p = next
		}
		s.mu.Lock()
		q := &s.queues[s.current]
		if len(q.order) == 0 {
			q.balance = 0
			s.current ^= 1
			q = &s.queues[s.current]
		}
		weight := p.Interactive
		if s.current == 1 {
			weight = p.File
		}
		if q.balance <= 0 {
			q.balance += max(1, weight) * quantum
		}
		j := q.peek()
		before, normalBefore := s.tokens, s.normalTokens
		if j.Ctx.Err() == nil {
			if p.Day == "" {
				s.mu.Unlock()
				time.Sleep(100 * time.Millisecond)
				continue
			}
			if delay := s.delay(time.Now(), p, j.Size); delay > 0 {
				s.mu.Unlock()
				time.Sleep(delay)
				continue
			}
		}
		q.pop()
		q.balance -= max(1, j.Size)
		if q.balance <= 0 || len(q.order) == 0 {
			s.current ^= 1
		}
		s.mu.Unlock()
		if j.Ctx.Err() == nil && j.Send() == nil {
			j.Commit(p.Day)
			p.Remaining = max(0, p.Remaining-int64(j.Size))
		} else {
			s.tokens = max(s.tokens, before)
			s.normalTokens = max(s.normalTokens, normalBefore)
		}
		j.Drop()
	}
}
