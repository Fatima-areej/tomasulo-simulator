// State
let result = null;     // the JSON returned by /api/simulate
let cycle = 0;         // the cycle currently shown (0 = before the program starts)
let timer = null;      // interval id while playing

const $ = (id) => document.getElementById(id);

// Hardware settings form
const CONFIG_FIELDS = [
  { group: "Widths & mode" },
  { key: "issue_width", label: "Issue width" },
  { key: "commit_width", label: "Commit width" },
  { key: "cdb_count", label: "CDBs" },
  { key: "rob_size", label: "ROB entries" },
  { key: "pipelined_units", label: "Pipelined units", type: "checkbox" },
  { group: "Functional units" },
  { key: "unit_count.alu", label: "ALUs" },
  { key: "unit_count.mul", label: "Multipliers" },
  { key: "unit_count.mem", label: "Memory units" },
  { group: "Reservation stations" },
  { key: "rs_count.alu", label: "ALU stations" },
  { key: "rs_count.mul", label: "MUL stations" },
  { key: "rs_count.mem", label: "MEM stations" },
  { group: "Latency (cycles)" },
  { key: "latency.add", label: "add" },
  { key: "latency.sub", label: "sub" },
  { key: "latency.mul", label: "mul" },
  { key: "latency.lw", label: "lw" },
  { key: "latency.sw", label: "sw" },
];

function buildConfigForm(defaults) {
  const box = $("config");
  for (const f of CONFIG_FIELDS) {
    if (f.group) {
      box.insertAdjacentHTML("beforeend", `<div class="group">${f.group}</div>`);
      continue;
    }
    const [a, b] = f.key.split(".");
    const value = b ? defaults[a][b] : defaults[a];
    if (f.type === "checkbox") {
      box.insertAdjacentHTML("beforeend",
        `<label class="checkbox"><input type="checkbox" data-key="${f.key}" ${value ? "checked" : ""}>${f.label}</label>`);
    } else {
      box.insertAdjacentHTML("beforeend",
        `<label>${f.label}<input type="number" min="1" data-key="${f.key}" value="${value}"></label>`);
    }
  }
}

function readConfig() {
  const cfg = {};
  document.querySelectorAll("#config input").forEach((input) => {
    const [a, b] = input.dataset.key.split(".");
    const v = input.type === "checkbox" ? input.checked : parseInt(input.value, 10);
    if (b) (cfg[a] ??= {})[b] = v;
    else cfg[a] = v;
  });
  return cfg;
}

// Talking to the server
async function runSimulation() {
  stop();
  $("error").classList.add("hidden");
  const res = await fetch("/api/simulate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      source: $("source").value,
      config: readConfig(),
      mode: $("mode").value,
    }),
  });
  const data = await res.json();
  if (!res.ok) {
    $("error").textContent = data.error;
    $("error").classList.remove("hidden");
    return;
  }
  result = data;
  $("slider").max = result.history.length;
  showMetrics();
  goTo(0);
  loadComparison();
}

async function loadComparison() {
  const res = await fetch("/api/compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source: $("source").value, config: readConfig() }),
  });
  if (!res.ok) return;
  const cmp = await res.json();
  renderCompareWidths(cmp.by_width);
  renderComparePrograms(cmp.by_program);
}

function barRow(label, inoVal, tomVal, maxVal, fmt, extra) {
  const inoPct = maxVal > 0 ? Math.max(4, (inoVal / maxVal) * 100) : 0;
  const tomPct = maxVal > 0 ? Math.max(4, (tomVal / maxVal) * 100) : 0;
  return `<div class="chart-row">
    <div class="chart-label">${label} <span class="muted">${extra}</span></div>
    <div class="chart-bars">
      <div class="bar-line"><span class="bar ino" style="width:${inoPct}%"></span><span class="bar-val">${fmt(inoVal)}</span></div>
      <div class="bar-line"><span class="bar tom" style="width:${tomPct}%"></span><span class="bar-val">${fmt(tomVal)}</span></div>
    </div>
  </div>`;
}

function renderCompareWidths(rows) {
  const maxIpc = Math.max(...rows.flatMap((r) => [r.inorder.ipc, r.tomasulo.ipc]), 1);
  $("chart-widths").innerHTML = rows.map((r) =>
    barRow(
      `${r.width}-way`,
      r.inorder.ipc,
      r.tomasulo.ipc,
      maxIpc,
      (v) => v.toFixed(2),
      `(${r.speedup.toFixed(2)}×)`
    )
  ).join("");
}

function renderComparePrograms(rows) {
  const maxCyc = Math.max(...rows.flatMap((r) => [r.inorder.cycles, r.tomasulo.cycles]), 1);
  $("chart-programs").innerHTML = rows.map((r) =>
    barRow(
      r.name,
      r.inorder.cycles,
      r.tomasulo.cycles,
      maxCyc,
      (v) => `${v} cyc`,
      `(${r.speedup.toFixed(2)}×)`
    )
  ).join("");
}

function showMetrics() {
  const m = result.metrics;
  $("summary").textContent = result.summary;
  $("m-cycles").textContent = m.cycles;
  $("m-speedup").textContent = result.mode === "inorder"
    ? "1.00×"
    : `${m.speedup.toFixed(2)}×`;
  $("m-speedup").title = `In-order baseline: ${m.baseline_cycles} cycles`;
  $("m-ipc").textContent = m.ipc.toFixed(2);
  $("m-cpi").textContent = m.cpi.toFixed(2);
  $("m-cdb").textContent = Math.round(m.cdb_utilization * 100) + "%";
  $("m-units").textContent = Object.entries(m.unit_utilization)
    .map(([u, v]) => `${u.toUpperCase()} ${Math.round(v * 100)}%`)
    .join(" · ");
  $("m-stalls").textContent = result.mode === "inorder"
    ? (m.stalls.raw + m.stalls.waw + m.stalls.war + m.stalls.memory + m.stalls.unit_busy)
    : (m.stalls.rob_full + m.stalls.rs_full);
}

// Moving through cycles
function goTo(c) {
  if (!result) return;
  cycle = Math.max(0, Math.min(c, result.history.length));
  $("slider").value = cycle;
  $("cycle-label").textContent = `Cycle ${cycle}`;
  const snap = cycle > 0 ? result.history[cycle - 1] : null;
  renderTiming();
  renderPipeline();
  renderEvents(snap);
  renderCdb(snap);
  renderStations(snap);
  renderRob(snap);
  renderRegisters(snap);
}

function play() {
  if (timer) return stop();
  if (cycle >= result.history.length) goTo(0);
  $("play").textContent = "⏸ Pause";
  timer = setInterval(() => {
    if (cycle >= result.history.length) return stop();
    goTo(cycle + 1);
  }, 700);
}

function stop() {
  clearInterval(timer);
  timer = null;
  $("play").textContent = "▶ Play";
}

// Which stage an instruction is in at the current cycle
function stageAt(t, c) {
  if (t.commit !== null && t.commit <= c) return "committed";
  if (t.write !== null && t.write <= c) return "written";
  if (t.exec_start !== null && t.exec_start <= c) return t.exec_end <= c ? "executed" : "executing";
  if (t.issue !== null && t.issue <= c) return "waiting";
  return "not-issued";
}

const shown = (v) => (v !== null && v <= cycle ? v : "");
const nowCls = (v) => (v === cycle ? "now" : "");

// Drawing each panel
function renderTiming() {
  let html = "<tr><th>Instruction</th><th>Issue</th><th>Execute</th><th>Write</th><th>Commit</th></tr>";
  result.program.forEach((instr, i) => {
    const t = result.timing[i];
    let exec = "";
    if (t.exec_start !== null && t.exec_start <= cycle) {
      const end = Math.min(t.exec_end, cycle);
      exec = t.exec_start === t.exec_end ? t.exec_start : `${t.exec_start}–${end}`;
    }
    const execNow = t.exec_start !== null && t.exec_start <= cycle && cycle <= t.exec_end ? "now" : "";
    const write = instr.op === "sw" ? (t.exec_end !== null && t.exec_end <= cycle ? "–" : "") : shown(t.write);
    html += `<tr class="st-${stageAt(t, cycle)}">
      <td>${instr.text}</td>
      <td class="${nowCls(t.issue)}">${shown(t.issue)}</td>
      <td class="${execNow}">${exec}</td>
      <td class="${nowCls(t.write)}">${write}</td>
      <td class="${nowCls(t.commit)}">${shown(t.commit)}</td></tr>`;
  });
  $("timing").innerHTML = html;
}

function renderPipeline() {
  const total = result.history.length;
  let html = "<tr><th></th>";
  for (let c = 1; c <= total; c++) html += `<th class="${c === cycle ? "current" : ""}">${c}</th>`;
  html += "</tr>";
  result.program.forEach((instr, i) => {
    const t = result.timing[i];
    html += `<tr><td class="name">${instr.text}</td>`;
    for (let c = 1; c <= total; c++) {
      let letter = "";
      if (c === t.issue) letter = "I";
      else if (t.exec_start !== null && c >= t.exec_start && c <= t.exec_end) letter = "E";
      else if (c === t.write) letter = "W";
      else if (c === t.commit) letter = "C";
      const cls = [c > cycle ? "future" : "", c === cycle ? "col-current" : ""].join(" ");
      html += `<td class="${cls}">${letter ? `<span class="cell-${letter}">${letter}</span>` : ""}</td>`;
    }
    html += "</tr>";
  });
  $("pipeline").innerHTML = html;
}

function renderEvents(snap) {
  if (!snap) {
    $("events").innerHTML = `<li class="muted">Press ▶ to start.</li>`;
    return;
  }
  const cls = (e) => e.startsWith("CDB") ? "cdb" : e.includes("stall") || e.includes("wait") ? "stall"
    : e.startsWith("Commit") ? "commit" : "";
  $("events").innerHTML = snap.events.length
    ? snap.events.map((e) => `<li class="${cls(e)}">${e}</li>`).join("")
    : `<li class="muted">Nothing new. Instructions are executing or waiting.</li>`;
}

function renderCdb(snap) {
  const broadcasts = snap ? snap.events.filter((e) => e.startsWith("CDB")) : [];
  const bar = $("cdb");
  bar.classList.toggle("active", broadcasts.length > 0);
  bar.innerHTML = `<span class="label">CDB</span><div class="bus"></div>
    <span class="msg">${broadcasts.map((e) => e.replace("CDB: ", "")).join(" &nbsp;|&nbsp; ") ||
    '<span class="muted">idle</span>'}</span>`;
}

const val = (v) => typeof v === "string" ? `<span class="tag">${v}</span>` : (v ?? "");

function renderStations(snap) {
  let html = "<tr><th>Station</th><th>Busy</th><th>Op</th><th>Vj / Qj</th><th>Vk / Qk</th><th>Dest</th></tr>";
  const rs = snap ? snap.rs : emptyStations();
  for (const [unit, slots] of Object.entries(rs)) {
    slots.forEach((e, i) => {
      const name = `${unit.toUpperCase()}${i}`;
      if (!e) {
        html += `<tr class="empty"><td>${name}</td><td>no</td><td></td><td></td><td></td><td></td></tr>`;
      } else {
        html += `<tr class="${e.executing ? "st-executing" : "st-waiting"}"><td>${name}</td><td>yes</td>
          <td>${e.op}</td><td>${val(e.vj)}</td><td>${val(e.vk)}</td><td>${e.dest}</td></tr>`;
      }
    });
  }
  $("rs").innerHTML = html;
}

function emptyStations() {
  const out = {};
  for (const [u, n] of Object.entries(result.config.rs_count)) out[u] = Array(n).fill(null);
  return out;
}

function renderRob(snap) {
  let html = "<tr><th></th><th>Entry</th><th>Instruction</th><th>Dest</th><th>Value</th><th>State</th></tr>";
  const rob = snap ? snap.rob : [];
  if (!rob.length) html += `<tr class="empty"><td colspan="6">empty</td></tr>`;
  rob.forEach((r, i) => {
    html += `<tr><td class="head">${i === 0 ? "head →" : ""}</td><td>${r.tag}</td><td>${r.instr}</td>
      <td>${r.dest}</td><td>${r.value ?? ""}</td>
      <td class="${r.ready ? "ready" : "tag"}">${r.ready ? "ready" : "pending"}</td></tr>`;
  });
  $("rob").innerHTML = html;
}

function renderRegisters(snap) {
  const status = snap ? Object.entries(snap.reg_status) : [];
  $("regstatus").innerHTML = status.length
    ? status.map(([r, tag]) => `<span class="chip"><b>${r}</b> → <span class="tag">${tag}</span></span>`).join("")
    : `<span class="muted">No pending writes</span>`;

  const changed = snap ? Object.entries(snap.regs).filter(([r, v]) => Number(r) !== v) : [];
  $("regs").innerHTML = changed.length
    ? changed.map(([r, v]) => `<span class="chip"><b>x${r}</b> = ${v}</span>`).join("")
    : `<span class="muted">Initial values (x<i>i</i> = i)</span>`;

  const mem = snap ? Object.entries(snap.memory) : [];
  $("memory").innerHTML = mem.length
    ? mem.map(([a, v]) => `<span class="chip"><b>[${a}]</b> = ${v}</span>`).join("")
    : `<span class="muted">Empty</span>`;
}

// Startup
async function init() {
  const [defaults, programs] = await Promise.all([
    fetch("/api/defaults").then((r) => r.json()),
    fetch("/api/programs").then((r) => r.json()),
  ]);
  buildConfigForm(defaults);

  const select = $("example");
  select.innerHTML = Object.keys(programs).map((name) => `<option>${name}</option>`).join("");
  select.onchange = () => { $("source").value = programs[select.value]; runSimulation(); };
  if (programs.mixed) select.value = "mixed";
  $("source").value = programs[select.value] || "";

  $("mode").onchange = runSimulation;
  $("run").onclick = runSimulation;
  $("first").onclick = () => goTo(0);
  $("prev").onclick = () => goTo(cycle - 1);
  $("next").onclick = () => goTo(cycle + 1);
  $("last").onclick = () => goTo(result.history.length);
  $("play").onclick = play;
  $("slider").oninput = (e) => goTo(Number(e.target.value));
  document.addEventListener("keydown", (e) => {
    if (e.target.tagName === "TEXTAREA" || e.target.tagName === "INPUT") return;
    if (e.key === "ArrowRight") goTo(cycle + 1);
    if (e.key === "ArrowLeft") goTo(cycle - 1);
    if (e.key === " ") { e.preventDefault(); play(); }
  });

  runSimulation();
}

init();