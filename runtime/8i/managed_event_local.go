//go:build linux || darwin

package eighti

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

// LocalManagedBackend uses a dedicated private durable directory shared by
// the trusted projector and worker service only. One directory per customer.
// The provider socket is fixed at installation, never supplied by the caller.
type LocalManagedBackend struct{ dir, socket string }

var errManaged = errors.New("managed authority or receipt unavailable")

func NewLocalManagedBackend(dir, socket string) (*LocalManagedBackend, error) {
	info, err := os.Lstat(dir)
	if err != nil || !info.IsDir() || !filepath.IsAbs(dir) || !filepath.IsAbs(socket) || info.Mode().Perm() != 0700 || info.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		return nil, errManaged
	}
	return &LocalManagedBackend{dir, socket}, nil
}

func (b *LocalManagedBackend) key(tenant, channel, task string) string {
	raw, _ := json.Marshal([3]string{tenant, channel, task})
	return filepath.Join(b.dir, fmt.Sprintf("%x", sha256.Sum256(raw)))
}
func managedLock(key string) (func(), error) {
	f, err := os.OpenFile(key+".lock", os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0600)
	if err != nil {
		return nil, err
	}
	if err = syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		return nil, err
	}
	return func() { f.Close() }, nil
}

func managedWrite(path string, data []byte) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".pending-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if _, err = f.Write(data); err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err != nil || closeErr != nil {
		return errManaged
	}
	if err = os.Rename(f.Name(), path); err != nil {
		return err
	}
	d, err := os.Open(filepath.Dir(path))
	if err != nil {
		return err
	}
	defer d.Close()
	return d.Sync()
}

// Project is restricted to trusted installation code. A nil next revokes
// the binding. Updates compare the full previous snapshot under the same
// per-task lock as admission. No HTTP method exposes this operation.
func (b *LocalManagedBackend) Project(tenant, channel, task string, previous, next *ManagedAuthority) error {
	key := b.key(tenant, channel, task)
	unlock, err := managedLock(key)
	if err != nil {
		return err
	}
	defer unlock()
	current, err := b.Resolve(context.Background(), tenant, channel, task)
	if previous == nil {
		if !errors.Is(err, os.ErrNotExist) {
			return errManaged
		}
	} else if err != nil || !sameSnapshot(current, *previous) {
		return errManaged
	}
	if next != nil && (next.Grant.Tenant != tenant || next.Channel != channel || next.Envelope.Task != task) {
		return errManaged
	}
	data, err := json.Marshal(next)
	if err != nil {
		return err
	}
	return managedWrite(key+".json", data)
}
func sameSnapshot(a, b ManagedAuthority) bool {
	x, e := json.Marshal(a)
	y, f := json.Marshal(b)
	return e == nil && f == nil && bytes.Equal(x, y)
}

func (b *LocalManagedBackend) Resolve(ctx context.Context, tenant, channel, task string) (ManagedAuthority, error) {
	var a ManagedAuthority
	if err := ctx.Err(); err != nil {
		return a, err
	}
	data, err := os.ReadFile(b.key(tenant, channel, task) + ".json")
	if err != nil {
		return a, err
	}
	if json.Unmarshal(data, &a) != nil || a.Grant.Tenant != tenant || a.Channel != channel || a.Envelope.Task != task {
		return ManagedAuthority{}, errManaged
	}
	return a, nil
}

type managedDispatch struct {
	Action    string           `json:"action"`
	Authority ManagedAuthority `json:"authority"`
	Deadline  time.Time        `json:"deadline"`
}

// Persist a fence before contacting the executor. A lost response can
// never cause a second submit, even across process restart or lease renewal.
// The executor must compare the supplied grant and deadline again at use.
func (b *LocalManagedBackend) Execute(ctx context.Context, a ManagedAuthority, action string, deadline time.Time) (json.RawMessage, error) {
	key := b.key(a.Grant.Tenant, a.Channel, a.Envelope.Task)
	unlock, err := managedLock(key)
	if err != nil {
		return nil, err
	}
	defer unlock()
	fresh, err := b.Resolve(ctx, a.Grant.Tenant, a.Channel, a.Envelope.Task)
	if err != nil || !sameSnapshot(fresh, a) {
		return nil, errManaged
	}
	in := ManagedEvent{action, a.Channel, a.Envelope.Task, a.ClaimRevision, a.Envelope}
	limit, ok := fresh.admit(Principal{Subject: a.WorkerSubject, Organization: a.Grant.Tenant, Role: "operator"}, in, time.Now())
	if !ok || !deadline.Equal(limit) {
		return nil, errManaged
	}
	fence := key + "." + a.Envelope.ID
	data, err := os.ReadFile(fence)
	original := a
	if errors.Is(err, os.ErrNotExist) && action == "submit" {
		data, err = json.Marshal(a)
		if err != nil || managedWrite(fence, data) != nil {
			return nil, errManaged
		}
	} else {
		if err != nil || json.Unmarshal(data, &original) != nil || original.Grant != a.Grant || original.AuthorizationID != a.AuthorizationID || original.Envelope != a.Envelope || original.ClaimRevision > a.ClaimRevision {
			return nil, errManaged
		}
		if action == "submit" {
			action = "status"
		}
	}
	raw, err := json.Marshal(managedDispatch{action, a, deadline})
	if err != nil || !time.Now().Before(deadline) {
		return nil, errManaged
	}
	ctx, cancel := context.WithDeadline(ctx, deadline)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "http://provider/internal/managed-agent-event", bytes.NewReader(raw))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	transport := &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", b.socket)
	}}
	res, err := transport.RoundTrip(req)
	if err != nil {
		return nil, errManaged
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return nil, errManaged
	}
	reply, err := io.ReadAll(io.LimitReader(res.Body, (2<<20)+1))
	if err != nil || len(reply) > 2<<20 || !managedReceipt(reply, original) {
		return nil, errManaged
	}
	return reply, nil
}

func managedReceipt(raw []byte, a ManagedAuthority) bool {
	var proof struct {
		State, EventID, EventSHA, EnvelopeSHA, SourceRevision, TaskRef, AuthorizationID, RuntimeUID string
		ClaimRevision                                                                               int64
	}
	envelope, _ := json.Marshal(a.Envelope)
	if json.Unmarshal(raw, &proof) != nil || proof.EventID != a.Envelope.ID || proof.SourceRevision != a.Envelope.Commit || proof.TaskRef != a.Envelope.Task || proof.AuthorizationID != a.AuthorizationID || proof.RuntimeUID != a.Grant.RuntimeUID || proof.ClaimRevision != a.ClaimRevision || proof.EventSHA != fmt.Sprintf("%x", sha256.Sum256([]byte(proof.EventID))) || proof.EnvelopeSHA != fmt.Sprintf("%x", sha256.Sum256(envelope)) {
		return false
	}
	switch proof.State {
	case "accepted", "running", "completed", "unknown", "blocked":
		return true
	}
	return false
}
