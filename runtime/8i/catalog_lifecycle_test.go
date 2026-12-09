package eighti

import (
	"encoding/json"

	"strings"
	"testing"
)

func TestCatalogContractCompiles(t *testing.T) {
	var doc any
	json.Unmarshal(OpenAPI, &doc)
	normalizeContractRegex(doc)
	c := newCatalogCompiler()
	c.AssertFormat()
	if e := c.AddResource("urn:eighti:catalog-contract", doc); e != nil {
		t.Fatal(e)
	}
	for _, p := range []string{"/v1/catalog/revisions", "/v1/catalog/audiences", "/v1/catalog/activate", "/v1/catalog/revoke"} {
		if _, e := c.Compile("urn:eighti:catalog-contract#/paths/" + strings.ReplaceAll(p, "/", "~1") + "/post/requestBody/content/application~1json/schema"); e != nil {
			t.Fatal(e)
		}
	}
}

func TestCatalogSchemaHasNoImplicitLoader(t *testing.T) {
	c := newCatalogCompiler()
	if c.AddResource("urn:test", map[string]any{"$ref": "file:///etc/passwd"}) != nil {
		t.Fatal("fixture")
	}
	if _, e := c.Compile("urn:test"); e == nil {
		t.Fatal("external schema loaded")
	}
}

func TestSchemaPropertyNamesAreNotResourceDirectives(t *testing.T) {
	if !localSchema(map[string]any{"type": "object", "properties": map[string]any{"$id": map[string]any{"type": "string"}}}) {
		t.Fatal("ordinary property confused with schema directive")
	}
}
