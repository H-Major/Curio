package quota

import (
	"context"
	"testing"
	"time"
)

func TestBoundary(t *testing.T) {
	var s Scheduler
	p := Policy{Day: "2026-12-31", Remaining: 1, Rate: 524288}
	now := time.Unix(0, 0)
	for range 4 {
		if s.delay(now, p, quantum) != 0 {
			t.Fatal("unexpected wait")
		}
		p.Remaining = 0
	}
	if s.tokens != 1 {
		t.Fatalf("threshold charged %v tokens", 4*quantum-s.tokens)
	}
	if s.delay(now, p, quantum) <= 0 || s.delay(now.Add(time.Second/32), p, quantum) != 0 {
		t.Fatal("refill")
	}
	p.Day = "2027-01-01"
	p.Remaining = 1000
	if s.delay(now.Add(time.Second/32), p, 1000) != 0 || s.tokens != 4*quantum {
		t.Fatal("rollover")
	}
}
func TestFairScheduling(t *testing.T) {
	var order []string
	s := Scheduler{Policy: func() (Policy, error) {
		return Policy{Day: "2026-12-01", Remaining: 1 << 25, Rate: 524288, Interactive: 4, File: 1}, nil
	}}
	for _, v := range []struct {
		link, stream string
		file         bool
	}{{"A", "a", false}, {"A", "b", false}, {"B", "c", false}, {"C", "d", true}} {
		for range 6 {
			i := 0
			if v.file {
				i = 1
			}
			s.queues[i].push(Job{Ctx: context.Background(), Link: v.link, Stream: v.stream, File: v.file, Size: quantum,
				Send: func() error { return nil }, Commit: func(m string) { order = append(order, v.stream) }, Drop: func() {}})
		}
	}
	s.run()
	if len(order) != 24 || order[0] != "a" || order[1] != "c" || order[2] != "b" || order[3] != "c" || order[4] != "d" || order[9] != "d" {
		t.Fatal(order)
	}
}

func TestNormalAndOverageRates(t *testing.T) {
	var s Scheduler
	now := time.Unix(0, 0)
	p := Policy{Day: "2027-01-30", Remaining: 4 * quantum, NormalRate: 2 * quantum, Rate: quantum}
	for range 4 {
		if s.delay(now, p, quantum) != 0 {
			t.Fatal("initial normal burst")
		}
		p.Remaining -= quantum
	}
	if s.delay(now, p, quantum) == 0 || s.tokens != 4*quantum {
		t.Fatal("normal cap or premature overage debit")
	}
	for i := 1; i <= 7; i++ {
		if s.delay(now.Add(time.Duration(i)*time.Second/2), p, quantum) != 0 {
			t.Fatal("refill", i)
		}
	}
	now = now.Add(4 * time.Second)
	p.Day = "2027-01-31"
	if s.delay(now, p, quantum) == 0 {
		t.Fatal("midnight reset monthly throttling")
	}
	p.Remaining = quantum
	if s.delay(now, p, quantum) != 0 {
		t.Fatal("daily quota recovery")
	}
}
