const $ = (id) => document.getElementById(id);
let lines = [];
let natural = { w: 0, h: 0 };
const selected = new Set();

$("file").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  $("status").textContent = "Running OCR…";
  const fd = new FormData();
  fd.append("file", f);
  fd.append("textline_orientation", $("flip").checked ? "true" : "false");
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
    t.addEventListener("input", () => { l.text = t.value; renderLine(l, "line"); }); // edited: word boxes no longer match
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
const lineEls = new Map(); // line id -> [the line's <div>] (array kept for the selection code)
const lineNL = new Map();  // line id -> trailing "\n" text node (line break in native copy)

function buildTextLayer() {
  const layer = $("textlayer");
  layer.innerHTML = "";
  lineEls.clear();
  lineNL.clear();
  layer.style.width = natural.w + "px";
  layer.style.height = natural.h + "px";
  for (const l of lines) {
    const nl = document.createTextNode("\n");
    layer.appendChild(nl);
    lineNL.set(l.id, nl);
    renderLine(l);
  }
  scaleLayer();
}

// One <div> per OCR line: positioned on the line's polygon, rotated, and stretched once.
// With word boxes, its text is split into inline <span>s (one per CJK character / Latin word) so
// each piece can be nudged onto its word box with a plain margin-left. OCR word-box *centres* are
// accurate but their *widths* are not, so each span keeps its natural width (scaled by the line's
// stretch factor) and is centred on its box. No per-piece transforms or absolute positioning:
// the line stays one flow of text, so selection and copy treat it as one piece of text.
const measureCtx = document.createElement("canvas").getContext("2d");

function renderLine(l, mode = "anchored") {
  for (const old of lineEls.get(l.id) || []) old.remove();
  const el = document.createElement("div");
  el.className = "t";
  el.dataset.id = l.id;
  lineNL.get(l.id).before(el);
  lineEls.set(l.id, [el]);

  const [tl, tr, , bl] = l.polygon;
  const lw = Math.hypot(tr[0] - tl[0], tr[1] - tl[1]);
  const lh = Math.hypot(bl[0] - tl[0], bl[1] - tl[1]);
  const ux = (tr[0] - tl[0]) / lw, uy = (tr[1] - tl[1]) / lw;
  el.style.left = tl[0] + "px";
  el.style.top = tl[1] + "px";
  el.style.height = lh + "px";
  el.style.lineHeight = lh + "px";
  el.style.fontSize = lh * 0.9 + "px";

  // Natural (unstretched) text widths, measured with the same font the element uses.
  measureCtx.font = `${lh * 0.9}px ${getComputedStyle(el).fontFamily}`;
  const textW = (t) => measureCtx.measureText(t).width;
  const lineNat = textW(l.text) || 1;
  const scale = lw / lineNat; // the line's overall horizontal stretch

  let width = lineNat;
  if (mode === "line" || !l.words) {
    el.textContent = l.text;
  } else {
    let cursor = 0; // where the previous piece ends, in the div's unscaled coordinates
    for (const w of l.words) {
      const span = document.createElement("span");
      span.textContent = w.text;
      // Centre of the word box, as a distance along the line direction, in unscaled units.
      const cx = w.polygon.reduce((a, p) => a + p[0], 0) / 4 - tl[0];
      const cy = w.polygon.reduce((a, p) => a + p[1], 0) / 4 - tl[1];
      const wNat = textW(w.text);
      const start = (cx * ux + cy * uy) / scale - wNat / 2;
      span.style.marginLeft = start - cursor + "px"; // may be negative if boxes overlap
      cursor = start + wNat;
      el.append(span);
    }
    width = Math.max(width, cursor);
  }
  el.style.width = width + "px";
  el.style.transform = `rotate(${Math.atan2(uy, ux)}rad) scaleX(${scale})`;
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
  for (const [id, els] of lineEls) if (els.some((el) => sel.containsNode(el, true))) selected.add(id);
  render();
});

// Publish plain text only. The browser's HTML flavor of a copy would carry the layer's inline
// styles (including its transparent colour) and layout nodes into rich-text targets.
document.addEventListener("copy", (e) => {
  const sel = getSelection();
  if (sel.isCollapsed || !$("textlayer").contains(sel.anchorNode)) return;
  e.clipboardData.setData("text/plain", sel.toString());
  e.preventDefault();
});
