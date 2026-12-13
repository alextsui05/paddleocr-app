const $ = (id) => document.getElementById(id);
let lines = [];
let natural = { w: 0, h: 0 };
const selected = new Set();
const spans = new Map(); // line id -> text-layer element

$("file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  $("status").textContent = "Running OCR…";
  const fd = new FormData();
  fd.append("file", f);
  try {
    const r = await fetch("/api/ocr", { method: "POST", body: fd });
    if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
    show(await r.json());
    $("status").textContent = `${lines.length} lines`;
  } catch (err) {
    $("status").textContent = "Error: " + err.message;
  }
});

function show(data) {
  lines = data.lines;
  selected.clear();
  $("img").src = `/api/images/${data.image_id}`;
  $("stage").hidden = false;
  $("hint").hidden = true;
  natural = { w: data.width, h: data.height };
  buildTextLayer();
  const svg = $("overlay");
  svg.setAttribute("viewBox", `0 0 ${data.width} ${data.height}`);
  svg.innerHTML = "";
  const rows = $("lines");
  rows.innerHTML = "";
  for (const l of lines) {
    const p = document.createElementNS("http://www.w3.org/2000/svg", "polygon");
    p.setAttribute("points", l.polygon.map((pt) => pt.join(",")).join(" "));
    p.setAttribute("class", "box");
    p.dataset.id = l.id;
    svg.appendChild(p);

    const row = document.createElement("div");
    row.className = "row" + (l.score < 0.8 ? " low" : "");
    row.dataset.id = l.id;
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.addEventListener("change", () => toggle(l.id));
    const t = document.createElement("input");
    t.type = "text";
    t.value = l.text;
    t.addEventListener("input", () => { l.text = t.value; fitSpan(l); });
    const s = document.createElement("small");
    s.textContent = l.score.toFixed(2);
    row.append(cb, t, s);
    rows.appendChild(row);
  }
}

function toggle(id) {
  selected.has(id) ? selected.delete(id) : selected.add(id);
  render();
}

function render() {
  document.querySelectorAll(".box").forEach((b) => b.classList.toggle("sel", selected.has(+b.dataset.id)));
  document.querySelectorAll(".row").forEach((r) => {
    const on = selected.has(+r.dataset.id);
    r.classList.toggle("sel", on);
    r.querySelector("input[type=checkbox]").checked = on;
  });
}

$("all").onclick = () => { lines.forEach((l) => selected.add(l.id)); render(); };
$("none").onclick = () => { selected.clear(); render(); };
$("copy").onclick = async () => {
  const text = lines.filter((l) => selected.has(l.id)).map((l) => l.text).join("\n");
  await navigator.clipboard.writeText(text);
  $("status").textContent = `Copied ${selected.size} line(s)`;
};

// ---- invisible text layer: native click-drag selection directly on the image ----
function buildTextLayer() {
  const layer = $("textlayer");
  layer.innerHTML = "";
  spans.clear();
  layer.style.width = natural.w + "px";
  layer.style.height = natural.h + "px";
  for (const l of lines) {
    const el = document.createElement("div");
    el.className = "t";
    el.dataset.id = l.id;
    layer.appendChild(el);
    layer.appendChild(document.createTextNode("\n")); // line break in native copy
    spans.set(l.id, el);
    fitSpan(l);
  }
  scaleLayer();
}

// Position/size/rotate the span to match the polygon (points: TL, TR, BR, BL).
function fitSpan(l) {
  const el = spans.get(l.id);
  if (!el) return;
  const [tl, tr, , bl] = l.polygon;
  const w = Math.hypot(tr[0] - tl[0], tr[1] - tl[1]);
  const h = Math.hypot(bl[0] - tl[0], bl[1] - tl[1]);
  const angle = Math.atan2(tr[1] - tl[1], tr[0] - tl[0]);
  el.textContent = l.text;
  el.style.left = tl[0] + "px";
  el.style.top = tl[1] + "px";
  el.style.height = h + "px";
  el.style.lineHeight = h + "px";
  el.style.fontSize = h * 0.9 + "px";
  el.style.transform = `rotate(${angle}rad)`;
  // Stretch the glyphs horizontally so the text exactly spans the box width.
  el.style.width = "auto";
  el.style.display = "inline-block";
  const natW = el.scrollWidth || 1;
  el.style.width = natW + "px";
  el.style.display = "block"; // block-level so native copy puts a newline between lines
  el.style.transform = `rotate(${angle}rad) scaleX(${w / natW})`;
}

// Scale the natural-pixel layer to the image's displayed size.
function scaleLayer() {
  const img = $("img");
  if (!natural.w || !img.clientWidth) return;
  $("textlayer").style.transform = `scale(${img.clientWidth / natural.w})`;
}
new ResizeObserver(scaleLayer).observe($("img"));
$("img").addEventListener("load", scaleLayer);
$("boxes").onchange = (e) => $("stage").classList.toggle("hide-boxes", !e.target.checked);

// Mirror native text selection into the same selection set the side panel uses.
let fromText = false; // current selection set came from the text layer
document.addEventListener("selectionchange", () => {
  const sel = getSelection();
  if (!sel.rangeCount || sel.isCollapsed) {
    if (fromText) { fromText = false; selected.clear(); render(); } // selection was dismissed
    return;
  }
  if (!$("textlayer").contains(sel.anchorNode)) return;
  fromText = true;
  selected.clear();
  for (const [id, el] of spans) if (sel.containsNode(el, true)) selected.add(id);
  render();
});
