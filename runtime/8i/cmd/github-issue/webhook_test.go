package main

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"errors"
	"fmt"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
)

func TestSignedHook(t *testing.T) {
	b := binding{fixture(), 6, "wake", "approved"}
	key := []byte(strings.Repeat("a", 32))
	calls := 0
	h := hook(key, b, func(context.Context) error { calls++; return nil })
	raw := `{"action":"labeled","sender":{"id":6,"type":"User"},"label":{"name":"wake"},"installation":{"id":2},"organization":{"id":1},"repository":{"id":3,"full_name":"customer/service"},"issue":{"id":4,"number":5,"state":"open"}}`
	for _, v := range []struct {
		old, new string
		invalid  bool
	}{
		{"User", "Bot", false}, {"wake", "other", false}, {"customer", "other", false}, {"6", "8", false}, {"2", "7", false}, {"open", "closed", false}, {"labeled", "unlabeled", false}, {"open", "open", true}, {"open", "open", false}} {
		body := strings.Replace(raw, v.old, v.new, 1)
		mac := hmac.New(sha256.New, key)
		mac.Write([]byte(body))
		if v.invalid {
			body += " "
		}
		r := httptest.NewRequest("POST", "/github/issues", strings.NewReader(body))
		r.Header.Set("X-GitHub-Event", "issues")
		r.Header.Set("X-Hub-Signature-256", fmt.Sprintf("sha256=%x", mac.Sum(nil)))
		w := httptest.NewRecorder()
		h(w, r)
		if (w.Code == 403) != v.invalid || (calls == 1) != (body == raw) {
			t.Fatal(v, w.Code, calls)
		}
	}
}
func TestExclusiveReply(t *testing.T) {
	dir := t.TempDir()
	f, err := claim(dir, fixture())
	if err != nil {
		t.Fatal(err)
	}
	f.Close()
	if _, err = claim(dir, fixture()); !errors.Is(err, os.ErrExist) {
		t.Fatal(err)
	}
}
