package stalwart
import "testing"
func TestEveryPublishedRequestSchemaCompiles(t *testing.T){if _,err:=requestSchema("/v1/mail/mailboxes");err!=nil{t.Fatal(err)}}
