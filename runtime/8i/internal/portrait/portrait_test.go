package portrait

import (
	"encoding/xml"
	"os"
	"path/filepath"
	"testing"
)

func TestDirectory(t *testing.T) {
	seen := map[string]bool{}
	for _, d := range designs {
		image := SVG(d.name)
		var node struct{ XMLName xml.Name }
		if xml.Unmarshal([]byte(image), &node) != nil || node.XMLName.Local != "svg" || seen[image] || SVG("centurion-"+d.name) != image || SVG("8i-"+d.name+"[bot]") != image || SVG(d.name+"-of-8i[bot]") != image {
			t.Fatal(d.name)
		}
		seen[image] = true
		if out := os.Getenv("PORTRAIT_EXPORT"); out != "" {
			if err := os.WriteFile(filepath.Join(out, d.name+".svg"), []byte(image), 0644); err != nil {
				t.Fatal(err)
			}
		}
	}
	if len(seen) != 10 || URL("New") != URL("new") || URL("new") == URL("another") {
		t.Fatal("unstable directory")
	}
}
