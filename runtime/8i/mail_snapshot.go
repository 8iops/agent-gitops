package eighti

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"sort"
	"time"
)

// VerifyMailSnapshot checks the private init snapshot before the server starts.
// The owner-supplied pin covers identity metadata, never the provider password.
// Only the init container writes this volume. The serving container mounts it read-only.
func VerifyMailSnapshot(root, expected string) error {
	denied := errors.New("mail snapshot does not match approved bindings")
	raw, err := os.ReadFile(filepath.Join(root, "credential-files.json"))
	var files map[string]string
	if err != nil || len(raw) > 16384 || json.Unmarshal(raw, &files) != nil || len(files) == 0 {
		return denied
	}
	var rows [][]string
	for ref, path := range files {
		if !credentialReference.MatchString(ref) || filepath.Dir(path) != root || filepath.Join(root, filepath.Base(path)) != path {
			return denied
		}
		data, err := privateProjection(path)
		if err != nil || data.CredentialRef != ref || data.CredentialType != "stalwart-app-password-v1" ||
			data.AccessToken != "" || len(data.ManagementDomains) != 0 ||
			len(data.Scopes) != 2 || !subset([]string{"mail.read", "mail.send"}, data.Scopes) ||
			!data.ExpiresAt.After(time.Now().Add(time.Minute)) {
			return denied
		}
		r := Runtime{stalwart: &StalwartConfig{Origin: data.Origin, CredentialFiles: files}}
		if _, err = r.credential(Principal{Organization: data.Tenant, Subject: data.Subject}, ref); err != nil {
			return denied
		}
		rows = append(rows, []string{filepath.Base(path), ref, data.Tenant, data.Subject, data.AccountID, data.Username, data.Origin})
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i][0] < rows[j][0] })
	encoded, err := json.Marshal(rows)
	sum := sha256.Sum256(encoded)
	if err != nil || hex.EncodeToString(sum[:]) != expected {
		return denied
	}
	return nil
}
