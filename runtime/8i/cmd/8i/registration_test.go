package main

import (
	"encoding/json"
	"testing"
)

func TestRegistrationRequest(t *testing.T) {
	for _, bad := range []string{"http://edge.example.org", "https://user@edge.example.org", "https://edge.example.org/redirect", "https://edge.example.org?next=elsewhere"} {
		if _, err := registrationRequest(bad, "example.org", "app", "web"); err == nil {
			t.Fatal("accepted untrusted endpoint")
		}
	}
	r, err := registrationRequest("https://edge.example.org", "example.org", "app", "web")
	if err != nil || r.URL.Path != "/v1/installation/service-register" || r.Method != "POST" {
		t.Fatal("invalid request")
	}
	var v struct {
		Domain     string
		Definition struct {
			Service, Class, ProbePath string
			AcceptedStatuses          []int
		}
	}
	if json.NewDecoder(r.Body).Decode(&v) != nil || v.Domain != "example.org" || v.Definition.Service != "app" || v.Definition.Class != "web" || v.Definition.ProbePath != "/readyz" || len(v.Definition.AcceptedStatuses) != 1 || v.Definition.AcceptedStatuses[0] != 200 {
		t.Fatal("unexpected registration scope")
	}
}
