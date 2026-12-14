package main

import (
	"bytes"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

func registrationRequest(endpoint, domain, service, class string) (*http.Request, error) {
	u, err := url.Parse(endpoint)
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.Path != "" || u.RawQuery != "" || u.Fragment != "" || domain == "" || service == "" || class == "" {
		return nil, errors.New("invalid service binding")
	}
	body, _ := json.Marshal(map[string]any{"domain": domain, "definition": map[string]any{"service": service, "class": class, "probePath": "/readyz", "acceptedStatuses": []int{200}}})
	u.Path = "/v1/installation/service-register"
	req, err := http.NewRequest("POST", u.String(), bytes.NewReader(body))
	if err != nil {
		return nil, errors.New("invalid PublicEdge endpoint")
	}
	req.Header.Set("Content-Type", "application/json")
	return req, nil
}

func registrationTransport(path string) (*http.Transport, error) {
	cfg := &tls.Config{MinVersion: tls.VersionTLS12}
	if path != "" {
		ca, err := os.ReadFile(path)
		roots := x509.NewCertPool()
		if err != nil || !roots.AppendCertsFromPEM(ca) {
			return nil, errors.New("customer public CA unavailable")
		}
		cfg.RootCAs = roots
	}
	return &http.Transport{TLSClientConfig: cfg}, nil
}

func registerService() (string, error) {
	domain := os.Getenv("EIGHTI_PUBLIC_HOST")
	req, err := registrationRequest(os.Getenv("EIGHTI_PUBLICEDGE_ORIGIN"), domain, os.Getenv("EIGHTI_PUBLICEDGE_SERVICE"), os.Getenv("EIGHTI_PUBLICEDGE_CLASS"))
	if err != nil {
		return "", err
	}
	raw, err := os.ReadFile("/var/run/eighti/installation/token")
	if err != nil || len(raw) == 0 || len(raw) > 8192 {
		return "", errors.New("installation projection unavailable")
	}
	req.Header.Set("Authorization", "Bearer "+strings.TrimSpace(string(raw)))
	transport, err := registrationTransport(os.Getenv("EIGHTI_PUBLICEDGE_CA_FILE"))
	if err != nil {
		return "", err
	}
	c := http.Client{Transport: transport, Timeout: 30 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, err := c.Do(req)
	if err != nil {
		return "", errors.New("registration transport failed")
	}
	defer resp.Body.Close()
	var record struct {
		Status, Domain, OperationID string
		Delivery                    struct{ State string }
	}
	if (resp.StatusCode != 200 && resp.StatusCode != 202) || json.NewDecoder(io.LimitReader(resp.Body, 16384)).Decode(&record) != nil {
		return "", errors.New("registration rejected or invalid receipt")
	}
	if record.Status == "unchanged" && record.Domain == domain {
		return "registration unchanged", nil
	}
	if record.Delivery.State == "persisted" && len(record.OperationID) == 64 && strings.Trim(record.OperationID, "0123456789abcdef") == "" {
		return "registration persisted " + record.OperationID, nil
	}
	return "", errors.New("registration persistence unconfirmed")
}
