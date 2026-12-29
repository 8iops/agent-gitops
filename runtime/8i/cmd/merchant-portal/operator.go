package main

import (
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

func (p *portal) operatorLabels() []string {
	labels := p.labels[:len(p.labels):len(p.labels)]
	labels = append(labels, p.recoveryLabels...)
	if p.pilot != nil {
		labels = append(labels, pilotLabel)
	}
	if p.codexOwner != nil {
		labels = append(labels, codexOwnerLabel)
	}
	return labels
}

func (p *portal) operator(w http.ResponseWriter, r *http.Request) {
	media, _, _ := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if media != "application/json" || len(r.Header.Values("Origin")) != 1 || r.Header.Get("Origin") != p.origin || r.Header.Get("X-Merchant-UI") != "1" || len(r.Header.Values("Authorization")) != 0 {
		w.WriteHeader(403)
		return
	}
	cookies := r.CookiesNamed(sessionCookie)
	if len(cookies) != 1 {
		w.WriteHeader(401)
		return
	}
	id := cookies[0].Value
	action := r.PathValue("action")
	p.mu.Lock()
	current, ok := p.sessions[id]
	if action == "logout" || time.Now().After(current.until) {
		delete(p.sessions, id)
	}
	p.mu.Unlock()
	if action == "logout" {
		for _, label := range p.operatorLabels() {
			target := p.operatorTarget(label)
			target.mu.Lock()
			if target.owner == id && target.stream != nil {
				target.stream()
			}
			target.mu.Unlock()
		}
		http.SetCookie(w, cookie(sessionCookie, "", -1))
		w.WriteHeader(204)
		return
	}
	if !ok || !time.Now().Before(current.until) || !p.trusted(r.Context(), current.token) {
		w.WriteHeader(401)
		return
	}
	raw := map[string]any{}
	if err := decodeInput(w, r, &raw); err != nil || raw == nil {
		w.WriteHeader(400)
		return
	}
	if action == "list" && len(raw) == 0 {
		eighti.JSON(w, p.operatorLabels())
		return
	}
	label, _ := raw["workspace"].(string)
	delete(raw, "workspace")
	target := p.operatorTarget(label)
	if target == nil {
		w.WriteHeader(403)
		return
	}
	args, err := operatorArgs(action, raw, target)
	if err != nil {
		w.WriteHeader(400)
		return
	}
	if !p.live(id) {
		w.WriteHeader(401)
		return
	}
	result, err := target.manualCall(r.Context(), action, id, args, p.live)
	if errors.Is(err, blocked) {
		w.WriteHeader(409)
		return
	}
	if err != nil {
		w.WriteHeader(502)
		return
	}
	if !p.live(id) {
		w.WriteHeader(401)
		return
	}
	eighti.JSON(w, result)
}
func decodeInput(w http.ResponseWriter, r *http.Request, v any) error {
	raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 4096))
	if err != nil {
		return err
	}
	return json.Unmarshal(raw, v)
}
