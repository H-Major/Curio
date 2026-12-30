package quota

import (
	"context"
	"testing"
	"time"
)

func TestBoundary(t *testing.T) {
	var s Scheduler
	p := Policy{Month: "2026-12", Used: 999, Limit: 1000, Rate: 524288}
	now := time.Unix(0, 0)
	for range 4 {
		if s.delay(now, p, quantum) != 0 {
			t.Fatal("unexpected wait")
		}
		p.Used += quantum
	}
	if s.tokens != 1 {
		t.Fatalf("threshold charged %v tokens", 4*quantum-s.tokens)
	}
	if s.delay(now, p, quantum) <= 0 || s.delay(now.Add(time.Second/32), p, quantum) != 0 {
		t.Fatal("refill")
	}
	p.Month = "2027-01"
	p.Used = 0
	if s.delay(now.Add(time.Second/32), p, 1000) != 0 || s.tokens != 4*quantum {
		t.Fatal("rollover")
	}
}
func TestFairScheduling(t *testing.T) {
	var order []string
	s := Scheduler{Policy: func() (Policy, error) { return Policy{"2026-12", 0, 1 << 25, 524288, 4, 1}, nil }}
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
