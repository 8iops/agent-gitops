package eighti

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestMailSnapshot(t *testing.T) {
	root := t.TempDir()
	write := func(path string, v any) {
		b, err := json.Marshal(v)
		if err != nil || os.WriteFile(path, b, 0600) != nil {
			t.Fatal("fixture")
		}
	}
	files := map[string]string{}
	var rows [][]string
	var d CredentialProjection
	for _, name := range []string{"one", "two"} {
		var ref string
		if name == "one" {
			ref = "credential://stalwart/customer/11111111111111111111111111111111"
		} else {
			ref = "credential://stalwart/customer/22222222222222222222222222222222"
		}
		d = CredentialProjection{CredentialRef: ref, Tenant: "customer", Subject: name, AccountID: "id-" + name, Username: name + "@example.org", Origin: "https://mail.example.org", CredentialType: "stalwart-app-password-v1", Password: "app_fixture", Scopes: []string{"mail.read", "mail.send"}, ExpiresAt: time.Now().Add(time.Hour)}
		path := filepath.Join(root, name+".json")
		files[ref] = path
		write(path, d)
		rows = append(rows, []string{name + ".json", ref, d.Tenant, d.Subject, d.AccountID, d.Username, d.Origin})
	}
	index := filepath.Join(root, "credential-files.json")
	write(index, files)
	encoded, _ := json.Marshal(rows)
	sum := sha256.Sum256(encoded)
	pin := hex.EncodeToString(sum[:])
	if err := VerifyMailSnapshot(root, pin); err != nil {
		t.Fatal(err)
	}
	for name, change := range map[string]func(*CredentialProjection){
		"wrong subject":      func(x *CredentialProjection) { x.Subject = "other" },
		"wrong provider":     func(x *CredentialProjection) { x.Origin = "https://wrong.example.org" },
		"wrong account":      func(x *CredentialProjection) { x.AccountID = "other" },
		"wrong username":     func(x *CredentialProjection) { x.Username = "other@example.org" },
		"extra scope":        func(x *CredentialProjection) { x.Scopes = append(x.Scopes, "admin.manage") },
		"expired":            func(x *CredentialProjection) { x.ExpiresAt = time.Now() },
		"malformed password": func(x *CredentialProjection) { x.Password = "no" },
	} {
		altered := d
		change(&altered)
		write(files[d.CredentialRef], altered)
		if VerifyMailSnapshot(root, pin) == nil {
			t.Error(name)
		}
	}
	delete(files, d.CredentialRef)
	write(index, files)
	if VerifyMailSnapshot(root, pin) == nil {
		t.Fatal("missing account accepted")
	}
}
