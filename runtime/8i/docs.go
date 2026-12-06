package eighti

import (
	"embed"
	"io/fs"
	"net/http"
)

//go:embed docs/*
var documentation embed.FS

func docsHandler() http.Handler {
	files, e := fs.Sub(documentation, "docs")
	if e != nil {
		panic(e)
	}
	server := http.StripPrefix("/docs/", http.FileServer(http.FS(files)))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; frame-src 'none'; object-src 'none'; base-uri 'none'")
		server.ServeHTTP(w, r)
	})
}
