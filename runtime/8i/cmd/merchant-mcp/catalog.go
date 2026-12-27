package main

import (
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"strings"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

func (c config) specification() map[string]any {
	paths := map[string]any{}
	for action, description := range actions {
		acct := strings.ToLower(c.workspace)
		method := "POST"
		op := map[string]any{
			"operationId": "merchant_" + acct + "_" + action, "summary": "Workspace " + c.workspace + ". " + description,
			"x-re8ch-scopes": []string{"merchant." + acct + "." + action},
			"responses":      map[string]any{"200": map[string]any{"description": "Bounded Stagehand state"}, "409": map[string]any{"description": "Operator takeover or action unavailable"}},
		}
		if action == "observe" {
			method = "GET"
		} else {
			op["requestBody"] = map[string]any{"required": true, "content": map[string]any{"application/json": map[string]any{"schema": map[string]any{"type": "object", "additionalProperties": false, "properties": map[string]any{}}}}}
		}
		path := "/v1/" + action
		paths[path] = map[string]any{strings.ToLower(method): op}
	}
	return map[string]any{"openapi": "3.1.0", "info": map[string]string{"title": "Merchant " + c.workspace, "version": "1"},
		"servers": []map[string]string{{"url": c.origin}}, "security": []any{map[string]any{"bearerAuth": []string{}}},
		"components": map[string]any{"securitySchemes": map[string]any{"bearerAuth": map[string]string{"type": "http", "scheme": "bearer"}}}, "paths": paths}
}

func (c config) catalog(mux *http.ServeMux, backend *http.Client) error {
	mux.HandleFunc("GET /openapi.json", func(w http.ResponseWriter, _ *http.Request) { eighti.JSON(w, c.specification()) })
	for action := range actions {
		method := "POST"
		if action == "observe" {
			method = "GET"
		}
		path := "/v1/" + action
		if c.invocation == "" {
			continue
		}
		auth, err := eighti.MerchantInvocation(c.invocation, c.origin, c.workspace, c.subject, action)
		if err != nil {
			return err
		}
		mux.HandleFunc(method+" "+path, func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Cache-Control", "no-store")
			token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
			if !ok || len(token) > 16384 || len(r.Header.Values("Authorization")) != 1 {
				w.WriteHeader(401)
				return
			}
			if _, err := auth.Authenticate(r.Context(), token); err != nil {
				w.WriteHeader(403)
				return
			}
			if r.Method != method || r.URL.RequestURI() != path || !emptyInput(r) {
				w.WriteHeader(400)
				return
			}
			result, err := invoke(r.Context(), backend, c.workspace, action)
			if errors.Is(err, paused) {
				w.WriteHeader(409)
				return
			}
			if err != nil {
				w.WriteHeader(502)
				return
			}
			eighti.JSON(w, result)
		})
	}

	return nil
}
func emptyInput(r *http.Request) bool {
	if r.Method == "GET" {
		return r.ContentLength == 0
	}
	typ, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if err != nil || typ != "application/json" {
		return false
	}
	b, err := io.ReadAll(io.LimitReader(r.Body, 257))
	var input map[string]json.RawMessage
	return err == nil && len(b) <= 256 && json.Unmarshal(b, &input) == nil && input != nil && len(input) == 0
}
