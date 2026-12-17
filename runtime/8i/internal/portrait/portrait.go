// Package portrait renders deterministic, self-contained agent icons.
package portrait

import (
	"crypto/sha256"
	"encoding/base64"
	"fmt"
	"strings"
)

type design struct{ name, sky, ink, symbol string }

var designs = []design{
	{"aurora", "0C2546", "46FAD0", `<path d="M34 123Q57 14 97 82T166 53L152 110Q128 166 91 108T34 148Z" fill="url(#glow)"/><path d="M44 146Q68 67 94 118T154 111" fill="none" stroke="#D3FEFF" stroke-width="6"/>`},
	{"eclipse", "30204E", "F6B657", `<circle cx="95" cy="101" r="58" fill="url(#glow)"/><circle cx="112" cy="89" r="51" fill="#17152D"/><path d="M145 53l4 13 13 4-13 4-4 13-4-13-13-4 13-4Z" fill="white"/>`},
	{"magnetar", "341236", "FF68BE", `<g fill="none" stroke="url(#glow)" stroke-width="7" transform="rotate(32 100 100)"><ellipse cx="72" cy="100" rx="35" ry="53"/><ellipse cx="128" cy="100" rx="35" ry="53"/><path d="M100 30V170"/></g><circle cx="100" cy="100" r="21" fill="white"/>`},
	{"nebula", "261952", "B58AFF", `<g fill="url(#glow)"><circle cx="63" cy="112" r="30"/><circle cx="94" cy="87" r="43"/><circle cx="128" cy="112" r="38"/></g><path d="M106 66L113 95 139 104 113 111 106 140 97 111 71 104 97 95Z" fill="#352069"/>`},
	{"pulsar", "081C55", "47BCFF", `<g transform="rotate(32 100 100)"><ellipse cx="100" cy="100" rx="67" ry="24" fill="none" stroke="#50CAFF" stroke-width="7"/><path d="M100 17L113 100 100 183 87 100Z" fill="url(#glow)"/><circle cx="100" cy="100" r="25" fill="#56A6FF"/><circle cx="100" cy="100" r="16" fill="white"/></g>`},
	{"quasar", "092F35", "8DE765", `<path d="M29 121Q60 23 136 78Q67 61 29 121M171 79Q140 177 64 122Q133 139 171 79" fill="url(#glow)"/><path d="M57 161L100 84 143 39 100 116Z" fill="#A8FF82"/><circle cx="100" cy="100" r="15" fill="white"/>`},
	{"redshift", "410F23", "FF513B", `<g transform="rotate(-32 100 100)" fill="none" stroke="url(#glow)" stroke-linecap="round" stroke-width="10"><path d="M46 72H88M30 100H68M46 128H88"/><path d="M103 52Q178 100 103 148M137 46Q202 100 137 154"/></g><circle cx="95" cy="103" r="17" fill="#FFDCAD"/>`},
	{"solaris", "502007", "FFAD21", `<circle cx="100" cy="100" r="61" stroke="#FFC247" stroke-dasharray="5 11" stroke-width="18" fill="none"/><circle cx="100" cy="100" r="43" fill="url(#glow)"/><path d="M74 91Q81 74 99 72" stroke="white" stroke-width="6" fill="none" stroke-linecap="round"/>`},
	{"supernova", "4D123B", "FF8380", `<path d="M100 20L113 74 150 46 131 86 178 100 129 114 157 150 115 130 100 180 87 128 45 154 71 114 23 100 74 86 48 45 87 75Z" fill="url(#glow)"/><circle cx="100" cy="100" r="20" fill="white"/>`},
	{"zenith", "0C344B", "85E3FF", `<path d="M34 146L100 63 166 146 100 115Z" fill="url(#glow)"/><path d="M65 155L100 134 135 155" fill="none" stroke="#97E9FF" stroke-width="7"/><path d="M100 23L105 37 120 41 105 46 100 60 95 46 80 41 95 37Z" fill="white"/>`},
}

// SVG includes no user text, external resources or scripts.
func SVG(name string) string {
	name = strings.TrimSpace(strings.ToLower(name))
	name = strings.TrimSuffix(strings.TrimPrefix(strings.TrimPrefix(name, "centurion-"), "8i-"), "[bot]")
	name = strings.TrimSuffix(name, "-of-8i")
	h := sha256.Sum256([]byte(name))
	d := designs[int(h[0])%len(designs)]
	d.ink = fmt.Sprintf("%02X%02X%02X", h[1]|128, h[2]|96, h[3]|128)
	for _, v := range designs {
		if name == v.name {
			d = v
			break
		}
	}
	return fmt.Sprintf(`<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200" viewBox="0 0 200 200"><defs><linearGradient id="glow" x2=".4" y2="1"><stop stop-color="#FFFBE8"/><stop offset=".65" stop-color="#%s"/><stop offset="1" stop-color="#%s" stop-opacity=".6"/></linearGradient><radialGradient id="sky"><stop stop-color="#%s"/><stop offset="1" stop-color="#070B20"/></radialGradient></defs><rect width="200" height="200" fill="url(#sky)"/><circle cx="100" cy="100" r="94" fill="none" stroke="#%s" stroke-opacity=".45" stroke-width="2"/><g fill="white" opacity=".75"><circle cx="39" cy="65" r="2"/><circle cx="63" cy="39" r="3"/><circle cx="145" cy="163" r="2"/><circle cx="166" cy="118" r="2"/><circle cx="78" cy="171" r="1.6"/><circle cx="134" cy="35" r="1.8"/></g>%s</svg>`, d.ink, d.ink, d.sky, d.ink, d.symbol)
}

func URL(name string) string {
	return "data:image/svg+xml;base64," + base64.StdEncoding.EncodeToString([]byte(SVG(name)))
}
