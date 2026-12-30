package eighti

import (
	"encoding/json"
	"sync"
)

// Older suppliers lack attribution columns. Retain only recent committed
// origins on this process. Database visibility checks still gate every read.
type liveOrigins struct {
	mu      sync.Mutex
	entries [2048]struct{ tenant, subject, ref, protocol, source string }
	next    int
}

func (l *liveOrigins) record(p Principal, ref, protocol, source string) {
	l.mu.Lock()
	defer l.mu.Unlock()
	e := &l.entries[l.next]
	e.tenant, e.subject, e.ref, e.protocol, e.source = p.Organization, p.Subject, ref, protocol, source
	l.next = (l.next + 1) % len(l.entries)
}
func (l *liveOrigins) snapshot(p Principal, persistent bool) string {
	if persistent {
		return "{}"
	}
	origins := map[string][2]string{}
	l.mu.Lock()
	for i := range l.entries {
		e := &l.entries[i]
		if e.ref != "" && e.tenant == p.Organization && e.subject == p.Subject {
			origins[e.ref] = [2]string{e.protocol, e.source}
		}
	}
	l.mu.Unlock()
	raw, _ := json.Marshal(origins)
	return string(raw)
}
