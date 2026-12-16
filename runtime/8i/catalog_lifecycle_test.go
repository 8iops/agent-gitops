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

func TestLocalMetaPublication(t *testing.T) {
	p := catalogPublish{Server: "registry", Definition: CatalogDefinition{Class: "integration.mcp.meta", Endpoint: "/v1/meta/operations", Protocol: "local-openapi", AuthMode: "caller", Binding: "product"}, Tools: []CatalogTool{{Name: "definition.update", UpstreamName: "definition.update", InputSchema: map[string]any{"type": "object"}}}}
	if !validPublication(p) {
		t.Fatal("local meta definition rejected")
	}
	for _, mutate := range []func(*catalogPublish){
		func(x *catalogPublish) { x.Definition.Class = "integration.mcp.other" },
		func(x *catalogPublish) { x.Definition.Endpoint = "https://upstream.test/mcp" },
		func(x *catalogPublish) { x.Definition.Protocol = "streamable-http" },
		func(x *catalogPublish) { x.Definition.AuthMode = "binding-reference" },
		func(x *catalogPublish) { x.Tools[0].UpstreamName = "agent.register" },
		func(x *catalogPublish) { x.Tools[0].Name = "unknown"; x.Tools[0].UpstreamName = "unknown" },
	} {
		x := p
		x.Tools = append([]CatalogTool(nil), p.Tools...)
		mutate(&x)
		if validPublication(x) {
			t.Fatalf("unsafe publication accepted: %v", x)
		}
	}
}
