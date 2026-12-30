package eighti

import (
	"bytes"
	"errors"
	"net/http"
)

type componentResponse struct {
	header   http.Header
	Code     int
	Body     bytes.Buffer
	overflow bool
}

func (w *componentResponse) Header() http.Header    { return w.header }
func (w *componentResponse) WriteHeader(status int) { w.Code = status }
func (w *componentResponse) Write(raw []byte) (int, error) {
	if w.Body.Len()+len(raw) > 8<<20 {
		w.overflow = true
		return 0, errors.New("response limit")
	}
	return w.Body.Write(raw)
}
