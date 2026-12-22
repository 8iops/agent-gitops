import { mountFeed } from "./feed.js?v=stream1";
import { strings } from "./labels.js?v=stream1";
import { repo, name, index, color } from "./product.js?v=stream1";
const doc = document.documentElement,
  lang = doc.lang || "en",
  words = strings[lang] || strings.en;
const main = document.querySelector("main");
if (main && main.querySelector("h1")) start();
function start() {
  const host = document.createElement("div");
  host.style.display = "none";
  host.id = "product-exhibit";
  const root = host.attachShadow({ mode: "open" });
  const $ = (q) => root.querySelector(q);
  const sheet = document.createElement("link");
  sheet.rel = "stylesheet";
  sheet.href = new URL("stage.css?v=stream1", import.meta.url);
  root.innerHTML = `<div class="stage"><aside><canvas aria-label="3D"></canvas><footer><button id="rotate" aria-label="3D ↶">↶</button><button id="reset"></button></footer></aside>
 <section><small></small><h1></h1><p></p><div class="actions"><button id="open"></button><button id="down">GitHub ↓</button></div></section>
 <section><article></article><button id="up" aria-label="↑">↑</button></section></div>`;
  host.style.setProperty("--accent", color);
  const original = main.querySelector("h1");
  const style = document.createElement("style");
  // The stage shows the title and lead, so its own copies are hidden once
  // the stage is ready.
  style.textContent = `
 html:has(#product-exhibit),body:has(#product-exhibit){overflow-x:clip}
 #product-exhibit{display:block;width:100%;max-width:none;margin:auto;position:relative}
 .exhibit-repeated{display:none!important}
 `;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  const go = (y) =>
    scrollTo({ top: y, behavior: reduce.matches ? "instant" : "smooth" });
  $("#open").textContent = words[0] + " ↓";
  $("#open").onclick = () =>
    main.scrollIntoView({ behavior: reduce.matches ? "instant" : "smooth" });
  $("#reset").textContent = words[8];
  $("#down").onclick = () =>
    go(scrollY + $("section+section").getBoundingClientRect().top - 64);
  $("#up").onclick = () => go(0);
  function introduce() {
    const block = original.closest("header,section,article,main");
    const lead = [
      ...block.querySelectorAll(".lede,.lead,.wide,p:not(.eyebrow)"),
    ].find((item) => !item.querySelector("a"));
    const copy = original.cloneNode(true);
    copy
      .querySelectorAll("br")
      .forEach((br) => br.replaceWith(/^zh|^ja/.test(lang) ? "" : " "));
    $("h1").textContent = copy.textContent.trim() || name;
    $("h1").classList.toggle("long", $("h1").textContent.length > 42);
    $("p").textContent = lead?.textContent.trim() || "";
    $("section small").textContent = name;
    original.classList.add("exhibit-repeated");
    lead?.classList.add("exhibit-repeated");
  }
  sheet.onload = () => {
    document.head.append(style);
    sheet.onload = null;
    introduce();
    host.style.removeProperty("display");
    // The stage moved the body down; return to the requested section.
    let hash = location.hash.slice(1);
    try {
      hash = decodeURIComponent(hash);
    } catch {}
    if (hash) document.getElementById(hash)?.scrollIntoView({ behavior: "instant" });
    mountFeed(
      $("article"),
      repo,
      lang,
      location.pathname.includes("/community") ? 1 : 0,
    );
    import("./model.js")
      .then((m) => {
        m.build(index, color, 0);
        $("#rotate").onclick = m.rotate;
        $("#reset").onclick = m.reset;
      })
      .catch(() => {
        $("aside").className = "fallback";
        $("aside").textContent = name;
      });
  };
  root.prepend(sheet);
  // Stay hidden until the stylesheet loads, so a failure leaves the page usable.
  main.before(host);
}
