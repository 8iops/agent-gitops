//go:build linux || darwin

package main

import (
	"bytes"
	"strings"
	"testing"
	"time"
)

func TestCheckRecovery(t *testing.T) {
	for _, s := range []string{"{}{}", "null null", strings.Repeat(" ", 256<<10) + "{}", `{"untrusted":"value"}`} {
		var out bytes.Buffer
		if checkRecovery(strings.NewReader(s), &out, time.Now(), "--check-recovery") != 2 || out.Len() != 0 {
			t.Fatal("invalid evidence disclosed or accepted")
		}
	}
	var out bytes.Buffer
	if checkRecovery(strings.NewReader("{}"), &out, time.Now(), "--check-recovery") != 1 || out.String() != "refresh-inventory\n" {
		t.Fatal("missing evidence")
	}
}
