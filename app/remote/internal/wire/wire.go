// Package wire defines the common IPC, QUIC and relay envelope.
package wire

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"github.com/coder/websocket"
	"github.com/google/uuid"
	"io"
	"net/http"
	"time"
)

type M = map[string]any

func ID() string        { return uuid.NewString() }
func JSON(v any) []byte { b, _ := json.Marshal(v); return b }
func Map(v any) M       { m, _ := v.(M); return m }
func Parse(b []byte) M {
	var m M
	if json.Unmarshal(b, &m) != nil {
		return nil
	}
	return m
}
func S(m M, k string) string { v, _ := m[k].(string); return v }
func N(m M, k string) int {
	switch v := m[k].(type) {
	case int:
		return v
	case float64:
		return int(v)
	}
	return 0
}
func Copy(m M) M {
	out := M{}
	for k, v := range m {
		out[k] = v
	}
	return out
}
func Event(t string, d any) M { return M{"type": t, "id": ID(), "data": d} }
func Failure(code string) M   { return M{"code": code, "request_id": ID()} }
func Reply(w http.ResponseWriter, status int, d any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	if status != 204 {
		_, _ = w.Write(JSON(d))
	}
}
func Version() M {
	return M{"wire_major": 1, "wire_minor": 0, "api_protocol_major": 1, "api_protocol_minor": 0, "features": []string{"projection_v1", "portal_mount_v1", "machine_activity_v1", ICEFeature, ResumeFeature}, "app_version": AppVersion}
}

var AppVersion = "0.4.6"

func Compatible(m M) bool {
	for _, k := range []string{"wire_major", "wire_minor", "api_protocol_major", "api_protocol_minor"} {
		n, ok := m[k].(float64)
		if !ok || n < 0 || n != float64(int(n)) {
			return false
		}
	}
	fs, ok := m["features"].([]any)
	if !ok {
		return false
	}
	for _, f := range fs {
		if _, ok := f.(string); !ok {
			return false
		}
	}
	return N(m, "wire_major") == 1 && N(m, "api_protocol_major") > 0 && S(m, "app_version") != ""
}

const (
	Control byte = iota + 1
	Open
	Headers
	Data
	Fin
	Reset
	Ack
	Chunk = 16384
	Max   = 65576
)

var Invalid = errors.New("invalid wire frame")
var be = binary.BigEndian

type Frame struct {
	Type, Flags   byte
	Link          uuid.UUID
	Epoch, Stream uint32
	Seq           uint64
	Body          []byte
}

func (f Frame) Encode() []byte {
	b := make([]byte, len(f.Body)+40)
	be.PutUint32(b, uint32(len(b)-4))
	b[4] = f.Type
	b[5] = f.Flags
	copy(b[8:], f.Link[:])
	be.PutUint32(b[24:], f.Epoch)
	be.PutUint32(b[28:], f.Stream)
	be.PutUint64(b[32:], f.Seq)
	copy(b[40:], f.Body)
	return b
}
func (f Frame) Receipt(total uint64) Frame {
	b := make([]byte, 16)
	be.PutUint64(b, f.Seq)
	be.PutUint64(b[8:], total+Chunk)
	f.Type = Ack
	f.Seq = 0
	f.Flags = 0
	f.Body = b
	return f
}
func (f Frame) Credit() uint64    { return be.Uint64(f.Body[8:]) }
func (f Frame) Confirmed() uint64 { return be.Uint64(f.Body) }
func header(b []byte) (Frame, error) {
	var f Frame
	if len(b) < 40 || be.Uint16(b[6:]) != 0 {
		return f, Invalid
	}
	n := be.Uint32(b)
	if n < 36 || n > Max-4 {
		return f, Invalid
	}
	f.Type = b[4]
	f.Flags = b[5]
	copy(f.Link[:], b[8:24])
	f.Epoch = be.Uint32(b[24:])
	f.Stream = be.Uint32(b[28:])
	f.Seq = be.Uint64(b[32:])
	if f.Type < Control || f.Type > Ack || f.Flags > 1 || (f.Flags != 0 && f.Type != Data) || (f.Type == Data && n > 36+Chunk) || (f.Type == Ack && n != 52) || (f.Type == Control) != (f.Stream == 0) || (f.Seq == 0) != (f.Type == Ack || f.Type == Control) {
		return f, Invalid
	}
	return f, nil
}
func Decode(b []byte) (Frame, error) {
	f, e := header(b)
	if e != nil || int(be.Uint32(b))+4 != len(b) {
		return f, Invalid
	}
	f.Body = b[40:]
	return f, nil
}
func Read(r io.Reader) (Frame, error) {
	var h [40]byte
	if _, e := io.ReadFull(r, h[:]); e != nil {
		return Frame{}, e
	}
	f, e := header(h[:])
	if e != nil {
		return f, e
	}
	f.Body = make([]byte, be.Uint32(h[:])-36)
	_, e = io.ReadFull(r, f.Body)
	return f, e
}
func Write(ctx context.Context, c *websocket.Conn, t websocket.MessageType, b []byte) error {
	ctx, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	return c.Write(ctx, t, b)
}
func Alive(ctx context.Context, c *websocket.Conn, observe ...func(time.Duration)) {
	tick := time.NewTicker(15 * time.Second)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
			cc, cancel := context.WithTimeout(ctx, 30*time.Second)
			start := time.Now()
			e := c.Ping(cc)
			if e == nil {
				for _, fn := range observe {
					fn(time.Since(start))
				}
			}
			cancel()
			if e != nil {
				c.CloseNow()
				return
			}
		}
	}
}
