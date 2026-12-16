package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"
)

// The projection is consumed only inside the installed Pod. Report a receipt,
// never the identity token or instance configuration.
func describeSelf() error {
	denied := errors.New("installation self-description unavailable")
	raw, e := os.ReadFile("/var/run/eighti/identity/token")
	if e != nil || len(raw) == 0 || len(raw) > 8192 {
		return denied
	}
	req, e := http.NewRequestWithContext(context.Background(), "POST", "http://127.0.0.1:8080/v1/meta/operations", strings.NewReader(`{"phase":"describe","target":"self"}`))
	if e != nil {
		return denied
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+strings.TrimSpace(string(raw)))
	client := &http.Client{Transport: &http.Transport{Proxy: nil}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }, Timeout: 12 * time.Second}
	res, e := client.Do(req)
	if e != nil {
		return denied
	}
	defer res.Body.Close()
	var receipt struct {
		OperationID string
		Result      struct {
			Phase    string
			Target   struct{ Kind string }
			Revision string
		}
	}
	if res.StatusCode != 200 || json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(&receipt) != nil || !strings.HasPrefix(receipt.OperationID, "op_") || receipt.Result.Phase != "describe" || receipt.Result.Target.Kind != "instance" || receipt.Result.Revision == "" {
		return denied
	}
	fmt.Println(receipt.OperationID, receipt.Result.Revision)
	return nil
}
