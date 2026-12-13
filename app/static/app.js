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
// Each line is drawn as one span per word box (per character for CJK) when the OCR provided
// them, so mixed Latin/CJK text stays aligned; otherwise as one stretched span per line.
const lineEls = new Map(); // line id -> [span elements]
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

// mode: "line" = one stretched span per line; "words" = stretch each piece to its own box;
// "anchored" = each piece keeps its natural width (scaled by the line's stretch factor) and is
// centred on its word box. OCR word-box *centres* are accurate; their *widths* are not.
let layoutMode = "anchored";

function renderLine(l, mode = layoutMode) {
  for (const el of lineEls.get(l.id) || []) el.remove();
  if (!l.words) mode = "line";
  const mk = () => {
    const el = document.createElement("div");
    el.className = "t";
    el.dataset.id = l.id;
    lineNL.get(l.id).before(el);
    return el;
  };
  const els = [];
  if (mode === "line") {
    const el = mk();
    fitSpan(el, l.text, l.polygon);
    els.push(el);
  } else if (mode === "words") {
    for (const w of l.words) {
      const el = mk();
      fitSpan(el, w.text, w.polygon);
      els.push(el);
    }
  } else {
    // Line-level geometry and stretch factor (measured with a throwaway span).
    const [tl, tr, , bl] = l.polygon;
    const lw = Math.hypot(tr[0] - tl[0], tr[1] - tl[1]);
    const lh = Math.hypot(bl[0] - tl[0], bl[1] - tl[1]);
    const ux = (tr[0] - tl[0]) / lw, uy = (tr[1] - tl[1]) / lw;
    const probe = mk();
    const scale = lw / fitSpan(probe, l.text, l.polygon).natW;
    probe.remove();
    for (const w of l.words) {
      const el = mk();
      const cx = w.polygon.reduce((a, p) => a + p[0], 0) / 4 - tl[0];
      const cy = w.polygon.reduce((a, p) => a + p[1], 0) / 4 - tl[1];
      const t = cx * ux + cy * uy; // centre's distance along the line direction
      const natW = fitSpan(el, w.text, l.polygon, { width: 0 }).natW; // sizes by line height
      const left = t - (natW * scale) / 2;
      el.style.left = tl[0] + ux * left + "px";
      el.style.top = tl[1] + uy * left + "px";
      el.style.transform = `rotate(${Math.atan2(uy, ux)}rad) scaleX(${scale})`;
      els.push(el);
    }
  }
  lineEls.set(l.id, els);
}

// Position/size/rotate a span to match a polygon (points: TL, TR, BR, BL). Returns the text's
// natural (unstretched) width. With opts.width === 0 the caller positions the span itself.
function fitSpan(el, text, polygon, opts = {}) {
  const [tl, tr, , bl] = polygon;
  const w = Math.hypot(tr[0] - tl[0], tr[1] - tl[1]);
  const h = Math.hypot(bl[0] - tl[0], bl[1] - tl[1]);
  const angle = Math.atan2(tr[1] - tl[1], tr[0] - tl[0]);
  el.textContent = text;
  el.style.left = tl[0] + "px";
  el.style.top = tl[1] + "px";
  el.style.height = h + "px";
  el.style.lineHeight = h + "px";
  el.style.fontSize = h * 0.9 + "px";
  el.style.transform = `rotate(${angle}rad)`;
  el.style.width = "auto";
  el.style.display = "inline-block";
  const natW = el.scrollWidth || 1;
  el.style.width = natW + "px";
  el.style.display = "block"; // block-level so native copy puts a newline between lines
  if (opts.width !== 0) el.style.transform = `rotate(${angle}rad) scaleX(${w / natW})`;
  return { natW };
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

// ---- copy: build the clipboard text ourselves ----
// The text layer is one absolutely-positioned <div> per word/character. Left alone, browsers
// serialize that as separate blocks: rich-text targets (Docs, Word, Slack, Gmail) get one line per
// character, and some browsers insert whitespace between pieces in text/plain too. So: join pieces
// of one line with nothing, join lines with "\n", and publish plain text only (no HTML flavor).
function selectedLayerText(range) {
  const rows = [];
  for (const l of lines) {
    let row = "";
    for (const el of lineEls.get(l.id) || []) {
      const tn = el.firstChild;
      if (!tn) continue;
      const n = tn.length;
      const lo = range.startContainer === tn ? range.startOffset : range.comparePoint(tn, 0) < 0 ? n : 0;
      const hi = range.endContainer === tn ? range.endOffset : range.comparePoint(tn, n) > 0 ? 0 : n;
      if (hi > lo) row += tn.data.slice(lo, hi);
    }
    if (row) rows.push(row);
  }
  return rows.join("\n");
}

document.addEventListener("copy", (e) => {
  const sel = getSelection();
  if (!sel.rangeCount || sel.isCollapsed) return;
  const layer = $("textlayer");
  if (!layer.contains(sel.anchorNode) && !layer.contains(sel.focusNode)) return; // not ours
  e.clipboardData.setData("text/plain", selectedLayerText(sel.getRangeAt(0)));
  e.preventDefault();
});
