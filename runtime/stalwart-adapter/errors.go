package stalwart

import "errors"

// OperationError carries an HTTP category independent of provider error text.
// Only hard-coded local validations use 4xx; native protocol failures default502.
type OperationError struct {
	Status        int
	Code, message string
}

func (e *OperationError) Error() string { return e.message }
func newOperationError(message string) error {
	status, code := 502, "provider_operation_failed"
	switch message {
	case "invalid business contact", "position must be 0..100000 and limit 1..50", "invalid resource id", "mail search text too long", "contact search text too long", "calendar window must be RFC3339 and at most 31 days", "valid IANA time zone required", "invalid participation status", "invalid bounded mail", "invalid recipient", "invalid account request", "invalid local account name", "unsupported object", "empty or oversized patch", "invalid description", "unsupported administrative field", "invalid quota", "disk quota below current use":
		status, code = 400, "invalid_request"
	case "address book is not writable", "calendar not readable", "contact outside selected address book", "active user-owned collaboration binding required", "collaboration binding expired or revoked", "collaboration scope not granted", "bound provider account is not accessible", "attachment does not belong to selected mail", "binding user is not an attendee", "calendar RSVP permission required", "file is outside authorized collections", "provider resource outside configured origin", "invalid provider resource reference", "noncanonical provider resource path", "encoded path separator denied", "invalid provider resource path", "management authorization required", "bound management domain required", "management domain denied", "account domain denied", "bound sender identity required", "authorized domain unavailable":
		status, code = 403, "operation_denied"
	case "mail not found", "contact not found", "calendar event not found":
		status, code = 404, "not_found"
	case "matching user-owned calendar response plan required", "calendar state changed; refresh response plan", "calendar response outcome unconfirmed; read state before retrying", "calendar response stored but verification unavailable; read state before retrying", "calendar response stored but readback differs; refresh event", "calendar outcome unknown; inspect before retry", "calendar result journal unavailable; inspect before retry", "plan binding mismatch", "management plan mismatch", "native state changed", "management outcome unknown; inspect before retry", "update readback unavailable", "update readback missing", "update readback differs", "result journal unavailable", "mail plan mismatch", "draft creation outcome unknown; do not replay", "draft not confirmed", "draft journal unavailable; do not submit or replay", "submission outcome unknown; inspect native state before retry", "submission not confirmed", "submission receipt unavailable; inspect before retry", "account already exists or ambiguous query", "provision plan mismatch", "provision outcome unknown; inspect before retry", "account created; readback unavailable", "account readback missing", "account readback differs", "provision journal unavailable":
		status, code = 409, "operation_unconfirmed"
	case "durable mutation journal required", "durable journal and idempotency key required", "durable journal required", "management journal required":
		status, code = 503, "dependency_unavailable"
	}
	return &OperationError{Status: status, Code: code, message: message}
}
func operationError(err error) (int, string) {
	var typed *OperationError
	if errors.As(err, &typed) {
		return typed.Status, typed.Code
	}
	return 502, "provider_operation_failed"
}
