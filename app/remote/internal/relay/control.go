package relay

import (
	"context"
	"curio/remote/internal/site"
	. "curio/remote/internal/wire"
	"encoding/base64"
	"github.com/coder/websocket"
	"github.com/coder/websocket/wsjson"
	"github.com/google/uuid"
	"net/http"
	"time"
)

func (h *Hub) socket(w http.ResponseWriter, r *http.Request, u site.Session, control bool) {
	c, e := websocket.Accept(w, r, nil) // site.Authenticate verified exact browser Origin
	if e != nil {
		return
	}
	defer c.CloseNow()
	c.SetReadLimit(65536)
	ctx, cancel := context.WithCancel(r.Context())
	defer cancel()
	init, done := context.WithTimeout(ctx, 5*time.Second)
	var first M
	e = wsjson.Read(init, c, &first)
	done()
	if e != nil {
		return
	}
	send := make(chan M, 160)
	var n *node
	if control {
		b := Map(first["data"])
		if S(first, "type") != "hello" || !Compatible(Map(b["version"])) || uuid.Validate(S(b, "machine_id")) != nil {
			return
		}
		n = &node{management: site.OnlineItem{ID: uuid.NewString(), Account: u.AccountID, Since: time.Now(), Kind: "node"}, session: u, id: S(b, "machine_id"), presence: ID(), send: send, cancel: cancel}
		h.mu.Lock()
		for _, p := range h.nodes {
			if p.id == n.id && p.session.AccountID == u.AccountID && p.session.LoginID != u.LoginID {
				h.mu.Unlock()
				_ = wsjson.Write(ctx, c, Event("error", Failure("MACHINE_ID_CONFLICT")))
				return
			}
		}
		if old := h.nodes[u.LoginID]; old != nil {
			old.cancel()
			h.publish(old, nil)
		}
		n.releaseHints = b["release_hints"] == true
		h.nodes[u.LoginID] = n
		n.emit("welcome", M{"presence_id": n.presence, "revision": h.rev, "region": h.s.Config().Region, "relay_endpoint": h.s.Config().Origin, "usage": h.usageLocked(u.AccountID)})
		machines := h.machines(u.AccountID, n.id)
		for part := 0; ; part++ {
			k := min(len(machines), 60)
			n.emit("snapshot", M{"revision": h.rev, "part": part, "last": k == len(machines), "items": machines[:k]})
			if k == len(machines) {
				break
			}
			machines = machines[k:]
		}
		n.notifyRelease(h.s.IntroVersion())
		if b["allow_inbound"] == true && validHost(n, Map(b["host"])) {
			h.publish(n, Map(b["host"]))
		}
		h.mu.Unlock()
		defer func() {
			h.mu.Lock()
			defer h.mu.Unlock()
			if h.nodes[u.LoginID] == n {
				delete(h.nodes, u.LoginID)
				for _, l := range h.links {
					if l.host == n {
						l.close("disconnected")
					}
				}
				h.publish(n, nil)
			}
			for _, l := range h.links {
				if l.client == n || l.host == n {
					l.close("disconnected")
				}
			}
		}()
		go h.syncRevocations(n)
	} else {
		id := S(first, "view_id")
		if S(first, "type") != "auth" || S(first, "session_id") != u.LoginID || S(first, "csrf_token") != u.CSRF || uuid.Validate(id) != nil {
			return
		}
		key := u.LoginID + id
		v := &view{management: site.OnlineItem{ID: uuid.NewString(), Account: u.AccountID, Since: time.Now(), Kind: "web"}, session: u, id: id, cancel: cancel, send: send}
		h.mu.Lock()
		if old := h.views[key]; old != nil {
			old.cancel()
		}
		h.views[key] = v
		links := []M{}
		for _, l := range h.links {
			if l.source.LoginID == u.LoginID && l.view == id {
				links = append(links, l.info())
			}
		}
		v.emit("snapshot", M{"machines": h.machines(u.AccountID, ""), "links": links, "usage": h.usageLocked(u.AccountID)})
		h.mu.Unlock()
		defer func() {
			time.AfterFunc(30*time.Second, func() {
				h.mu.Lock()
				defer h.mu.Unlock()
				if h.views[key] == v {
					delete(h.views, key)
					for _, l := range h.links {
						if l.source.LoginID == u.LoginID && l.view == id {
							l.close("view_closed")
						}
					}
				}
			})
		}()
	}
	go Alive(ctx, c)
	go func() {
		tick := time.NewTicker(15 * time.Second)
		defer tick.Stop()
		defer cancel()
		for {
			select {
			case <-ctx.Done():
				return
			case m := <-send:
				if Write(ctx, c, websocket.MessageText, JSON(m)) != nil {
					return
				}
			case <-tick.C:
				current, e := h.s.Login(u.LoginID)
				if e != nil {
					return
				}
				h.mu.Lock()
				if n != nil {
					n.session.ExpiresAt = current.ExpiresAt
				}
				for _, l := range h.links {
					if l.source.LoginID == u.LoginID && current.ExpiresAt.After(l.source.ExpiresAt) {
						l.source = current
						l.host.emit("peer.renewed", M{"link_id": l.id, "host_epoch": l.epoch, "login_id": u.LoginID, "peer_expires_at": current.ExpiresAt})
					}
				}
				h.mu.Unlock()
				h.promote(u.AccountID)
			}
		}
	}()
	tokens, last := 60., time.Now()
	for {
		var msg M
		if wsjson.Read(ctx, c, &msg) != nil || n == nil {
			return
		}
		now := time.Now()
		tokens = min(60, tokens+now.Sub(last).Seconds()*30) - 1
		last = now
		if tokens < 0 {
			return
		}
		h.handle(n, S(msg, "type"), Map(msg["data"]))
	}
}
func validHost(n *node, m M) bool {
	return S(m, "machine_id") == n.id && uuid.Validate(S(m, "host_epoch")) == nil && len(S(m, "name")) <= 256 && Compatible(Map(m["version"])) && len(JSON(m)) < 1024
}
func (h *Hub) handle(n *node, t string, d M) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.nodes[n.session.LoginID] != n {
		return
	}
	switch t {
	case "revocations.sync":
		go h.syncRevocations(n)
		return
	case "publish":
		if validHost(n, Map(d["host"])) {
			h.publish(n, Map(d["host"]))
		}
		return
	case "withdraw":
		if S(n.host, "host_epoch") == S(d, "host_epoch") {
			h.publish(n, nil)
		}
		return
	case "prepare":
		if uuid.Validate(S(d, "attempt_id")) != nil || !Compatible(Map(d["version"])) || h.prepare(n.session, n, "", d) == nil {
			n.emit("close", M{"link_id": d["link_id"], "attempt_id": d["attempt_id"], "reason": "unavailable"})
		}
		return
	}
	l := h.links[S(d, "link_id")]
	if l == nil || n != l.host && n != l.client || l.attempt != S(d, "attempt_id") {
		return
	}
	switch t {
	case "close", "release":
		if N(d, "path_epoch") != 1 || S(d, "reservation_id") != "" && S(d, "reservation_id") != l.reserve {
			return
		}
		l.close("closed")
	case "accept":
		if n != l.host || l.projection != nil || l.epoch != S(d, "host_epoch") || l.projectionID != "" {
			return
		}
		l.projectionID = S(d, "projection_id")
		l.build = S(d, "build_id")
		if len(l.projectionID) != 64 || l.renderer == "host" && (l.build == "" || N(d, "mount") != 1) {
			l.close("PROJECTION_INCOMPATIBLE")
			return
		}
		d["login_id"] = n.session.LoginID
		d["peer_expires_at"] = n.session.ExpiresAt
		l.client.emit("accept", d)
		if l.projectionID == Local.ID && N(Map(n.host["version"]), "api_protocol_major") == Local.Major {
			l.projection = Local
			l.tickets()
		} else {
			msg := l.signal()
			msg["projection_id"] = l.projectionID
			n.emit("projection.get", msg)
		}
	case "projection.part":
		if n != l.host || l.projection != nil || S(d, "projection_id") != l.projectionID || N(d, "part") != l.part {
			return
		}
		b, e := base64.RawURLEncoding.DecodeString(S(d, "bytes"))
		if e != nil || len(l.parts)+len(b) > 1<<20 {
			l.close("PROJECTION_INCOMPATIBLE")
			return
		}
		l.part++
		l.parts = append(l.parts, b...)
		if d["last"] == true {
			l.projection, e = Load(l.parts, l.projectionID, N(Map(n.host["version"]), "api_protocol_major"))
			l.parts = nil
			if e != nil {
				l.close("PROJECTION_INCOMPATIBLE")
				return
			}
			l.tickets()
		}
	case "activate":
		if n == l.client {
			l.activated = true
			l.activate()
		}
	}
}
