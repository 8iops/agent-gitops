//go:build linux || darwin

package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

func checkRecovery(in io.Reader, out io.Writer, now time.Time, restart bool) int {
	const limit = 256 << 10
	raw, err := io.ReadAll(io.LimitReader(in, limit+1))
	var e interface{ Check(time.Time) string } = new(eighti.RecoveryEvidence)
	if restart {
		e = new(eighti.RecoveryExercise)
	}
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	if err != nil || len(raw) > limit || d.Decode(e) != nil || d.Decode(new(any)) != io.EOF {
		return 2
	}
	step := e.Check(now)
	if _, err = fmt.Fprintln(out, step); err != nil {
		return 2
	}
	if step == "pilot-evidence-complete" || step == "exercise-evidence-complete" {
		return 0
	}
	return 1
}
