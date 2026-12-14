package custody

import (
	"bytes"
	"encoding/json"
	"io"
	"regexp"
)

var uuidPattern = regexp.MustCompile("^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
var targetFields = map[string]*regexp.Regexp{
	"userId": uuidPattern, "runtimeUID": uuidPattern,
	"expectedEmail":     regexp.MustCompile("^[a-z0-9_+-]+([.][a-z0-9_+-]+)*@[a-z0-9-]+([.][a-z0-9-]+)+$"),
	"organizationRef":   regexp.MustCompile("^[a-z0-9]([-a-z0-9]{0,78}[a-z0-9])?$"),
	"providerSandboxId": regexp.MustCompile("^[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}$"),
}

// Each entry is the identity tuple only. Structural admission never grants a
// session. Verify live ownership and eligibility again at the custody writer.
func validSessionTargets(raw []byte) bool {
	d := json.NewDecoder(bytes.NewReader(raw))
	take := func(expected json.Delim) bool { token, err := d.Token(); return err == nil && token == expected }
	if !take('[') {
		return false
	}
	unique := map[[2]string]bool{}
	tenant := ""
	for d.More() {
		if !take('{') {
			return false
		}
		fields := map[string]bool{}
		for d.More() {
			k, err := d.Token()
			key, ok := k.(string)
			if err != nil || !ok || fields[key] {
				return false
			}
			fields[key] = true
			v, err := d.Token()
			if err != nil {
				return false
			}
			if key == "agentManaged" {
				if v != true {
					return false
				}
				continue
			}
			s, ok := v.(string)
			pattern := targetFields[key]
			if !ok || pattern == nil || len(s) > 254 || !pattern.MatchString(s) {
				return false
			}
			if key == "organizationRef" {
				if s == "admin" || (tenant != "" && tenant != s) {
					return false
				}
				tenant = s
			} else {
				pair := [2]string{key, s}
				if unique[pair] {
					return false
				}
				unique[pair] = true
			}
		}
		if !take('}') || len(fields) != len(targetFields)+1 {
			return false
		}
	}
	if tenant == "" || !take(']') {
		return false
	}
	_, err := d.Token()
	return err == io.EOF
}
