package stalwart

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"fmt"
	"sync"

	jsonschema "github.com/santhosh-tekuri/jsonschema/v6"
)

//go:embed openapi.json
var OpenAPI []byte
var schemaOnce sync.Once
var schemas map[string]*jsonschema.Schema
var schemaError error

func requestSchema(path string) (*jsonschema.Schema, error) {
	schemaOnce.Do(func() {
		schemas = map[string]*jsonschema.Schema{}
		var doc struct {
			Paths map[string]map[string]struct {
				RequestBody struct {
					Content map[string]struct {
						Schema any `json:"schema"`
					} `json:"content"`
				} `json:"requestBody"`
			} `json:"paths"`
		}
		if err := json.Unmarshal(OpenAPI, &doc); err != nil {
			schemaError = err
			return
		}
		for path, entry := range doc.Paths {
			compiler := jsonschema.NewCompiler()
			compiler.AssertFormat()
			url := "https://8i.invalid/schemas/" + path
			if err := compiler.AddResource(url, entry["post"].RequestBody.Content["application/json"].Schema); err != nil {
				schemaError = err
				return
			}
			compiled, err := compiler.Compile(url)
			if err != nil {
				schemaError = err
				return
			}
			schemas[path] = compiled
		}
	})
	if schemaError != nil {
		return nil, schemaError
	}
	return schemas[path], nil
}
func validateBody(path string, raw []byte) error {
	schema, err := requestSchema(path)
	if err != nil {
		return err
	}
	if schema == nil {
		return fmt.Errorf("unknown operation")
	}
	value, err := jsonschema.UnmarshalJSON(bytes.NewReader(raw))
	if err != nil {
		return err
	}
	return schema.Validate(value)
}
