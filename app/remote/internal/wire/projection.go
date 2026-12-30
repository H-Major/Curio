package wire

import (
	"crypto/sha256"
	"curio/remote/protocol"
	"encoding/hex"
	"encoding/json"
	"github.com/google/uuid"
	"regexp"
	"slices"
	"strconv"
	"strings"
)

var segment = regexp.MustCompile("^[a-zA-Z0-9_~-][a-zA-Z0-9_.~-]*$")
var requestKeys = strings.Fields("content-type content-length accept-encoding if-match idempotency-key x-library-id x-branch-base x-catalog-revision x-impact-digest x-harness-contract x-model-catalog x-curio-sidebar x-curio-activity")
var responseKeys = strings.Fields("content-type content-length content-disposition content-encoding vary x-draft-revision x-curio-branch-sync x-harness-contract retry-after etag")

func Fingerprint(b []byte) string { d := sha256.Sum256(b); return hex.EncodeToString(d[:]) }

type Rule struct {
	Type     string
	Max      int
	Required bool
	Values   []string
}

func (r Rule) valid(v string) bool {
	if r.Max > 0 && len(v) > r.Max {
		return false
	}
	switch r.Type {
	case "string":
		return !strings.ContainsAny(v, "\r\n\x00")
	case "uuid":
		return uuid.Validate(v) == nil
	case "bool":
		return v == "true" || v == "false"
	case "uint":
		_, e := strconv.ParseUint(v, 10, 64)
		return e == nil
	case "enum":
		return slices.Contains(r.Values, v)
	}
	return false
}

type Operation struct {
	Method, Template, Traffic, Body, Feature string
	Params, Query                            map[string]Rule
	Request                                  []string `json:"request_headers"`
	Response                                 []string `json:"response_headers"`
	parts                                    []string
}
type Projection struct {
	Format     int
	Major      int `json:"api_protocol_major"`
	Operations []Operation
	ID         string `json:"-"`
}

var Local = func() *Projection {
	p, e := Load(protocol.Projection, Fingerprint(protocol.Projection), N(Parse(protocol.Projection), "api_protocol_major"))
	if e != nil {
		panic(e)
	}
	return p
}()

func fixed(method, path string) bool {
	var local Projection
	_ = json.Unmarshal(protocol.Projection, &local)
	for _, o := range local.Operations {
		if o.Method == method && o.Template == path {
			return true
		}
	}
	return false
}
func Load(b []byte, id string, major int) (*Projection, error) {
	var p Projection
	if len(b) > 1<<20 || Fingerprint(b) != id || json.Unmarshal(b, &p) != nil || p.Format != 1 || p.Major != major || len(p.Operations) == 0 {
		return nil, Invalid
	}
	p.ID = id
	seen := map[string]bool{}
	for i := range p.Operations {
		o := &p.Operations[i]
		if !strings.HasPrefix(o.Template, "/") || !slices.Contains([]string{"GET", "POST", "DELETE", "PATCH", "PUT", "WS"}, o.Method) {
			return nil, Invalid
		}
		o.parts = strings.Split(o.Template[1:], "/")
		pattern := o.Method
		for _, s := range o.parts {
			if len(s) > 2 && s[0] == '{' && s[len(s)-1] == '}' {
				if _, ok := o.Params[s[1:len(s)-1]]; !ok {
					return nil, Invalid
				}
				pattern += "/{}"
			} else if segment.MatchString(s) {
				pattern += "/" + s
			} else {
				return nil, Invalid
			}
		}
		if seen[pattern] {
			return nil, Invalid
		}
		seen[pattern] = true
		switch strings.TrimSuffix(o.parts[0], "-v"+strconv.Itoa(major)) {
		case "projects", "trees", "branches", "messages", "drafts", "runs", "requests", "approvals", "versions", "catalog-operations", "usage", "backups", "development":
		default:
			if id != Fingerprint(protocol.Projection) && !fixed(o.Method, o.Template) {
				return nil, Invalid
			}
		}
		for _, k := range o.Request {
			if !slices.Contains(requestKeys, k) {
				return nil, Invalid
			}
		}
		for _, k := range o.Response {
			if !slices.Contains(responseKeys, k) {
				return nil, Invalid
			}
		}
	}
	return &p, nil
}
func (p *Projection) Match(method, path string) *Operation {
	rest, ok := strings.CutPrefix(path, "/api/v1/")
	if !ok {
		return nil
	}
	parts := strings.Split(rest, "/")
	for _, s := range parts {
		if !segment.MatchString(s) {
			return nil
		}
	}
	var found *Operation
next:
	for i := range p.Operations {
		o := &p.Operations[i]
		if o.Method != method || len(parts) != len(o.parts) {
			continue
		}
		for j, s := range o.parts {
			if s[0] == '{' {
				if !o.Params[s[1:len(s)-1]].valid(parts[j]) {
					continue next
				}
			} else if s != parts[j] {
				continue next
			}
		}
		if found != nil {
			return nil
		}
		found = o
	}
	return found
}

type Request struct {
	Kind    string            `json:"kind"`
	Method  string            `json:"method,omitempty"`
	Path    string            `json:"path,omitempty"`
	Headers map[string]string `json:"headers,omitempty"`
	Query   [][]string        `json:"query,omitempty"`
}

func (p *Projection) Check(r Request) (*Operation, error) {
	o := p.Match(r.Method, r.Path)
	if o == nil || (r.Kind == "ws") != (r.Method == "WS") {
		return nil, Invalid
	}
	seen := map[string]bool{}
	for _, kv := range r.Query {
		if len(kv) != 2 || seen[kv[0]] || !o.Query[kv[0]].valid(kv[1]) {
			return nil, Invalid
		}
		seen[kv[0]] = true
	}
	for k, v := range o.Query {
		if v.Required && !seen[k] {
			return nil, Invalid
		}
	}
	for k, v := range r.Headers {
		if !slices.Contains(o.Request, k) || strings.ContainsAny(v, "\r\n\x00") {
			return nil, Invalid
		}
	}
	return o, nil
}
