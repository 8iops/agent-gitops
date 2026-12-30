package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"sync"
	"sync/atomic"
	"testing"
	"testing/synctest"
	"time"

	"golang.org/x/oauth2"
)

func testSession(access string) session {
	return session{oauth2.StaticTokenSource(&oauth2.Token{AccessToken: access}), time.Now().Add(time.Minute)}
}

func TestWebRefresh(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p := fixture(t, nil)
		var calls atomic.Int32
		p.identity.Transport = route(func(r *http.Request) (*http.Response, error) {
			calls.Add(1)
			if r.Method != "POST" || r.URL.String() != issuer+"/oauth/token?grant_type=refresh_token" || r.Header.Get("Authorization") != "" || r.ParseForm() != nil || r.PostForm.Get("client_id") != "test" || r.PostForm.Get("grant_type") != "refresh_token" || r.PostForm.Get("refresh_token") != "initial" {
				t.Error("unexpected refresh request")
			}
			return tokenJSON(`{"access_token":"good","expires_in":3600,"refresh_token":"rotated"}`), nil
		})
		s, ttl := p.webSession("expired", "initial", 1)
		if ttl != 7*24*time.Hour {
			t.Fatal("wrong session lifetime")
		}
		p.sessions["owner"] = s
		time.Sleep(1050 * time.Millisecond)
		var wait sync.WaitGroup
		for range 8 {
			wait.Go(func() {
				if !p.trustedSession(context.Background(), "owner", s) {
					t.Error("session failed")
				}
			})
		}
		wait.Wait()
		tok, err := s.tokens.Token()
		if err != nil || tok.RefreshToken != "rotated" || calls.Load() != 1 {
			t.Fatal("rotation failed")
		}
		delete(p.sessions, "owner")
		if p.trustedSession(context.Background(), "owner", s) {
			t.Fatal("logout resurrected")
		}
	})
}

func TestRefreshDenied(t *testing.T) {
	for _, access := range []string{"role", "tenant", "other", "revoked", "logout"} {
		t.Run(access, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				p := fixture(t, nil)
				s, _ := p.webSession("expired", "initial", 1)
				p.sessions["owner"] = s
				p.identity.Transport = route(func(r *http.Request) (*http.Response, error) {
					if access == "revoked" {
						w := httptest.NewRecorder()
						w.Header().Set("Content-Type", "application/json")
						w.WriteHeader(400)
						w.WriteString(`{"error":"invalid_grant"}`)
						return w.Result(), nil
					}
					if access == "logout" {
						delete(p.sessions, "owner")
						return tokenJSON(`{"access_token":"good","expires_in":3600}`), nil
					}
					return tokenJSON(`{"access_token":"` + access + `","expires_in":3600}`), nil
				})

				time.Sleep(1050 * time.Millisecond)
				if p.trustedSession(context.Background(), "owner", s) {
					t.Fatal("denial bypassed")
				}
				if (access == "revoked" || access == "logout") && p.live("owner") {
					t.Fatal("session left live")
				}
			})
		})
	}
}

func tokenJSON(body string) *http.Response {
	r := reply(body)
	r.Header.Set("Content-Type", "application/json")
	return r
}

func TestSessionHardDeadlineAndFallback(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p := fixture(t, nil)
		for _, tc := range []struct {
			refresh string
			seconds int64
			ttl     time.Duration
		}{
			{"", 900, 15 * time.Minute}, {"", 3600, 30 * time.Minute}, {"missing-expiry", 0, 30 * time.Minute}, {"renewable", 3600, 7 * 24 * time.Hour},
		} {
			s, ttl := p.webSession("good", tc.refresh, tc.seconds)
			p.sessions["owner"] = s
			if ttl != tc.ttl || !p.live("owner") {
				t.Fatal("invalid deadline")
			}
			time.Sleep(tc.ttl)
			if p.trustedSession(context.Background(), "owner", s) {
				t.Fatal("expired session renewed")
			}
		}
	})
}
