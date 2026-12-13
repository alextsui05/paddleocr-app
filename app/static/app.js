const $ = (id) => document.getElementById(id);
let lines = [];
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
    p.addEventListener("click", () => toggle(l.id));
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
    t.addEventListener("input", () => (l.text = t.value));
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
