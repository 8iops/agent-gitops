package eighti

import _ "embed"

//go:embed openapi.json
var OpenAPI []byte

//go:embed stalwart-openapi.json
var StalwartOpenAPI []byte
