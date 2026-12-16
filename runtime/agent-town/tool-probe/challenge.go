package main

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"regexp"
	"strings"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

var challengePattern = regexp.MustCompile(`^(HC[0-9]{3,12})-([A-Z0-9]{4,48})$`)
var noProof = errors.New("mail challenge could not be verified")

// Only an exact, unique, unread challenge may be opened. Never return message data.
func verifyChallenge(ctx context.Context, s *mcp.ClientSession, ref string, b binding) (string, error) {
	parts := challengePattern.FindStringSubmatch(b.Challenge)
	if (parts == nil && !b.Assignment) || !validTestAgent(b.TestAgent) || b.ActiveOrganization != "re8ch" || ref == "" {
		return "", noProof
	}
	role := strings.TrimPrefix(b.TestAgent, "town-test-")
	search := "[8i HC351] " + role
	subject := ""
	if !b.Assignment {
		subject = "[8i " + parts[1] + "] " + role + " " + parts[2]
		search = subject
	}
	lookup := func() string {
		data, err := readTool(ctx, s, "mail_query", map[string]any{"connectionRef": ref, "action": "search", "text": search, "limit": 10, "position": 0})
		items, _ := data["items"].([]any)
		if err != nil || data["mayHaveMore"] != false || data["truncated"] != false || len(items) != 1 {
			return ""
		}
		row, _ := items[0].(map[string]any)
		flags, _ := row["keywords"].(map[string]any)
		id, _ := row["id"].(string)
		if b.Assignment && subject == "" {
			candidate, _ := row["subject"].(string)
			suffix, ok := strings.CutPrefix(candidate, search+" ")
			if !ok || !challengePattern.MatchString("HC351-"+suffix) {
				return ""
			}
			subject = candidate
			b.Challenge = "HC351-" + suffix
		}
		if flags == nil || row["subject"] != subject || len(id) > 255 {
			return ""
		}
		if _, seen := flags["$seen"]; seen {
			return ""
		}
		return id
	}
	id := lookup()
	if id == "" {
		return "", noProof
	}
	data, err := readTool(ctx, s, "mail_read", map[string]any{"connectionRef": ref, "emailId": id})
	items, _ := data["items"].([]any)
	if err != nil || data["truncated"] != false || len(items) != 1 {
		return "", noProof
	}
	row, _ := items[0].(map[string]any)
	if row["id"] != id || row["subject"] != subject {
		return "", noProof
	}
	bodies, _ := row["bodyValues"].(map[string]any)
	textParts, _ := row["textBody"].([]any)
	marker := regexp.MustCompile(`\b` + regexp.QuoteMeta(b.Challenge) + `\b`)
	for _, raw := range textParts {
		part, _ := raw.(map[string]any)
		key, _ := part["partId"].(string)
		body, _ := bodies[key].(map[string]any)
		value, _ := body["value"].(string)
		if key != "" && body["isTruncated"] != true && body["isEncodingProblem"] != true && marker.MatchString(value) {
			if lookup() != id {
				return "", noProof
			}
			return fmt.Sprintf("%x", sha256.Sum256([]byte(strings.Join([]string{"mail-v1", b.User, b.Runtime, b.TestAgent, b.Challenge, id}, "\x00")))), nil
		}
	}
	return "", noProof
}
