package main

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"errors"
	"io"
	"net"
	"regexp"
)

// Credentials, task input and DNS results must never select the trusted origin.
//
//go:embed customer.json
var reviewedProfile []byte

type mailPolicy struct {
	Host        string   `json:"host"`
	Domain      string   `json:"domain"`
	ReportOwner string   `json:"reportOwner"`
	Peers       []string `json:"peers"`
	allowed     map[string]bool
}

var (
	hostname  = regexp.MustCompile(`^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]([a-z0-9-]{0,61}[a-z0-9])?$`)
	localPart = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]{0,63}$`)
	policy    = mustProfile(reviewedProfile)
	origin    = "https://" + policy.Host
	suffix    = "@" + policy.Domain
	messageID = regexp.MustCompile(`^<town-[a-f0-9]{64}` + regexp.QuoteMeta(suffix) + `>$`)
)

func parseProfile(data []byte) (mailPolicy, error) {
	var p mailPolicy
	d := json.NewDecoder(bytes.NewReader(data))
	d.DisallowUnknownFields()
	invalid := errors.New("invalid reviewed mail profile")
	if d.Decode(&p) != nil || d.Decode(new(any)) != io.EOF || !localPart.MatchString(p.ReportOwner) || len(p.Peers) == 0 {
		return mailPolicy{}, invalid
	}
	for _, name := range []string{p.Host, p.Domain} {
		if len(name) > 253 || !hostname.MatchString(name) || net.ParseIP(name) != nil {
			return mailPolicy{}, invalid
		}
	}
	p.allowed = make(map[string]bool)
	for _, peer := range p.Peers {
		if !localPart.MatchString(peer) || peer == p.ReportOwner || p.allowed[peer] {
			return mailPolicy{}, invalid
		}
		p.allowed[peer] = true
	}
	return p, nil
}

func mustProfile(data []byte) mailPolicy {
	p, err := parseProfile(data)
	if err != nil {
		panic(err)
	}
	return p
}
