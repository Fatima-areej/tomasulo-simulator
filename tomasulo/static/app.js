// Tomasulo simulator front end.
// Four screens (01 Setup, 02 Watch, 03 Inside, 04 Results) chosen by the URL hash.
// Everything shown comes from /api/simulate (one run) and /api/compare (charts).

// ---------------------------------------------------------------- state
let result = null;        // JSON from /api/simulate for the chosen processor
let runs = {};            // the same program on all three processors: { inorder, norob, tomasulo }
let compareWith = null;   // optional second processor shown side by side on 02 Watch
let issueInfos = {};      // issueInfo for each processor
let currentChart = "instr";
let cycle = 0;            // cycle on screen (0 = before the program starts)
let timer = null;         // interval id while playing
let mode = "tomasulo";
let defaults = null;      // default hardware config from the server
let programs = {};        // example name -> source
let activeExample = null; // selected example, or null for the user's own code
let issueInfo = [];       // per instruction run: { seat, tag } from its issue event (out-of-order only)
let screen = "home";

const SCREENS = ["home", "setup", "watch", "inside", "results"];
const PLAYER_SCREENS = ["watch", "inside"];

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const norm = (s) => String(s).replace(/\s+/g, " ").trim();
const ins = (s) => `<span class="ins">${esc(norm(s))}</span>`;
const tagHtml = (t) => `<span class="tag">${esc(t)}</span>`;
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

const ALU_OPS = ["add", "sub", "addi", "and", "or", "xor", "slt", "beq", "bne", "blt"];
const BRANCH_OPS = ["beq", "bne", "blt"];
const UNIT_OF = { ...Object.fromEntries(ALU_OPS.map((o) => [o, "alu"])), mul: "mul", div: "mul", lw: "mem", sw: "mem" };
const UNIT_NAME = { alu: "ALU", mul: "multiplier", mem: "memory" };
const UNIT_OPS = { alu: "add, logic, branches", mul: "mul, div", mem: "lw, sw" };
const isBranch = (op) => BRANCH_OPS.includes(op);
const noCdb = (op) => op === "sw" || isBranch(op);     // stores and branches have no result to share

const MODES = ["inorder", "norob", "tomasulo"];
const MODE_NAME = { tomasulo: "Out of order + ROB", norob: "Out of order, no ROB", inorder: "In order" };
const hasRob = () => mode === "tomasulo";
const comparing = () => !!compareWith && !!runs[compareWith];
// The player runs until the slower of the shown processors is done.
const totalCycles = () => Math.max(result.history.length, comparing() ? runs[compareWith].history.length : 0);

// Runs fn as if processor k were the chosen one (the render functions read result, mode and issueInfo).
function inRun(k, fn) {
  const saved = [result, mode, issueInfo];
  result = runs[k]; mode = k; issueInfo = issueInfos[k] || [];
  try { return fn(); } finally { [result, mode, issueInfo] = saved; }
}
const isOoo = () => mode !== "inorder";

const EXAMPLE_INFO = {
  mixed: { title: "Mixed", text: "A slow multiply, a dependent add and some independent work. Start here." },
  dependent: { title: "Dependent chain", text: "Every instruction needs the one before it, so out of order can't help much." },
  independent: { title: "Independent", text: "No instruction needs another. Watch how many run side by side." },
  long_mul: { title: "Long multiply", text: "One add waits for a slow multiply, while the independent adds after it run during the multiply." },
  memory: { title: "Memory", text: "A store, then loads that read it. Shows a load taking a value straight from a store." },
  loop: { title: "Loop", text: "A branch jumps back 8 times. See guessing pay off, and the no-ROB processor stop at every branch." },
  branch: { title: "Wrong guess", text: "A slow divide decides a branch. The guess is wrong, so started work gets flushed." },
};

// ---------------------------------------------------------------- screens
function showScreen(name) {
  if (!SCREENS.includes(name)) name = "home";
  const changed = name !== screen;
  screen = name;
  SCREENS.forEach((s) => $("screen-" + s).classList.toggle("hidden", s !== name));
  // the home page shows only the logo; tabs and help buttons appear once you start
  document.body.classList.toggle("on-home", name === "home");
  document.querySelectorAll(".tabs a").forEach((a) => a.classList.toggle("active", a.dataset.screen === name));
  const hasPlayer = PLAYER_SCREENS.includes(name) && !!result;
  $("player").classList.toggle("hidden", !hasPlayer);
  document.body.classList.toggle("has-player", hasPlayer);
  $("context").classList.toggle("hidden", name === "home" || name === "setup" || !result);
  if (!hasPlayer) stop();
  if (changed) window.scrollTo(0, 0);
  // first time someone reaches Setup, offer the tour (the home page has its own button)
  if (changed && name === "setup" && !localStorage.getItem("tomasulo-tour-seen")) showTour(0);
}

function updateContext() {
  if (!result) return;
  const name = activeExample ? (EXAMPLE_INFO[activeExample]?.title || activeExample) : "Your own code";
  const vs = comparing() ? ` <em class="ctx-vs">side by side with</em> <b>${MODE_NAME[compareWith]}</b>` : "";
  $("ctx-text").innerHTML = `Program <b>${esc(name)}</b> · Processor <b>${MODE_NAME[mode]}</b>${vs} · <span>${esc(result.summary)}</span>`;
  const flushed = result.metrics.branches.flushed;
  $("start-note").textContent = `${plural(result.metrics.instructions, "instruction")} run${flushed ? ` (+${flushed} flushed)` : ""} · finishes in ${plural(result.history.length, "cycle")}.`;
}

// ---------------------------------------------------------------- hardware settings
const CONFIG_FIELDS = [
  { group: "How wide the processor is" },
  { key: "issue_width", label: "Issue width", hint: "Instructions that can enter per cycle" },
  { key: "commit_width", label: "Commit width", hint: "Instructions that can finish per cycle" },
  { key: "cdb_count", label: "Result buses (CDB)", hint: "Results that can be shared per cycle" },
  { key: "rob_size", label: "Reorder buffer size", hint: "Instructions that can be in flight at once" },
  { key: "branch_predictor", label: "Branch guess", hint: "How the ROB processor guesses branches", type: "select",
    options: [["2bit", "2-bit predictor (learns)"], ["not_taken", "Always “not taken”"], ["taken", "Always “taken”"]] },
  { key: "pipelined_units", label: "Pipelined units", hint: "A unit can start new work every cycle", type: "checkbox" },
  { group: "Calculators (functional units)" },
  { key: "unit_count.alu", label: "ALUs", hint: "Do add, logic and branches" },
  { key: "unit_count.mul", label: "Multipliers", hint: "Do mul and div" },
  { key: "unit_count.mem", label: "Memory units", hint: "Do lw and sw" },
  { group: "Waiting seats (reservation stations)" },
  { key: "rs_count.alu", label: "ALU seats", hint: "For add, logic and branches" },
  { key: "rs_count.mul", label: "Multiplier seats", hint: "For mul and div" },
  { key: "rs_count.mem", label: "Memory seats", hint: "For lw and sw" },
  { group: "Cycles each instruction takes" },
  { key: "latency.add", label: "ALU instructions", hint: "add, sub, addi, and, or, xor, slt, branches" },
  { key: "latency.mul", label: "mul" },
  { key: "latency.div", label: "div" },
  { key: "latency.lw", label: "lw (load)" },
  { key: "latency.sw", label: "sw (store)" },
];

const getKey = (obj, key) => key.split(".").reduce((o, k) => o[k], obj);

function buildConfigForm() {
  const box = $("config");
  box.innerHTML = "";
  for (const f of CONFIG_FIELDS) {
    if (f.group) {
      box.insertAdjacentHTML("beforeend", `<div class="cfg-group">${f.group}</div>`);
      continue;
    }
    const value = getKey(defaults, f.key);
    const id = "cfg-" + f.key.replace(".", "-");
    const control = f.type === "select"
      ? `<select id="${id}" data-key="${f.key}">${f.options.map(([v, l]) => `<option value="${v}" ${v === value ? "selected" : ""}>${l}</option>`).join("")}</select>`
      : f.type === "checkbox"
      ? `<span class="toggle"><input id="${id}" type="checkbox" data-key="${f.key}" ${value ? "checked" : ""}><span></span></span>`
      : `<span class="stepper"><button type="button" data-step="-1" aria-label="Decrease">−</button><input id="${id}" type="number" min="1" data-key="${f.key}" value="${value}"><button type="button" data-step="1" aria-label="Increase">+</button></span>`;
    box.insertAdjacentHTML("beforeend",
      `<div class="cfg-row"><label for="${id}">${f.label}</label>${control}${f.hint ? `<small>${f.hint}</small>` : ""}</div>`);
  }
  box.querySelectorAll(".stepper button").forEach((b) => {
    b.onclick = () => {
      const input = b.parentElement.querySelector("input");
      input.value = Math.max(1, (parseInt(input.value, 10) || 1) + Number(b.dataset.step));
      configChanged();
    };
  });
  box.querySelectorAll("input, select").forEach((i) => { i.oninput = configChanged; });
  markChangedConfig();
}

function readConfig() {
  const cfg = {};
  document.querySelectorAll("#config input, #config select").forEach((input) => {
    const [a, b] = input.dataset.key.split(".");
    const v = input.type === "checkbox" ? input.checked : input.tagName === "SELECT" ? input.value : parseInt(input.value, 10);
    if (b) (cfg[a] ??= {})[b] = v;
    else cfg[a] = v;
  });
  // one "ALU instructions" setting covers every ALU op
  if (cfg.latency) ALU_OPS.forEach((o) => { cfg.latency[o] = cfg.latency.add; });
  return cfg;
}

function markChangedConfig() {
  document.querySelectorAll("#config input, #config select").forEach((input) => {
    const def = getKey(defaults, input.dataset.key);
    const now = input.type === "checkbox" ? input.checked : input.tagName === "SELECT" ? input.value : parseInt(input.value, 10);
    input.closest(".cfg-row").classList.toggle("changed", now !== def);
  });
}

let configTimer = null;
function configChanged() {
  markChangedConfig();
  clearTimeout(configTimer);
  configTimer = setTimeout(() => runSimulation(), 300);
}

// ---------------------------------------------------------------- server calls
async function post(url, body) {
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({ error: "The server sent an unreadable reply." }));
  return { ok: res.ok, data };
}

// Runs the simulation for the current setup. Returns true if it worked.
async function runSimulation() {
  stop();
  const source = $("source").value;
  const config = readConfig();
  let replies;
  try {
    replies = await Promise.all(MODES.map((m) => post("/api/simulate", { source, config, mode: m })));
  } catch {
    showError("Can't reach the simulator. Is the server still running?");
    return false;
  }
  const main = replies[MODES.indexOf(mode)];
  if (!main.ok) {
    result = null;
    $("start-note").textContent = "";
    showError(main.data.error);
    if (screen !== "setup") location.hash = "#setup";
    else showScreen("setup");
    return false;
  }
  $("error").classList.add("hidden");

  result = main.data;
  runs = Object.fromEntries(MODES.map((m, i) => [m, replies[i].ok ? replies[i].data : null]));
  issueInfos = Object.fromEntries(MODES.filter((k) => runs[k]).map((k) => [k, inRun(k, collectIssueInfo)]));
  issueInfo = issueInfos[mode];
  $("slider").max = totalCycles();
  renderTicks();
  renderResults();
  renderHome();
  renderInstrCompare();
  setCaption();
  $("inside-ooo").classList.toggle("hidden", !isOoo());
  $("inside-inorder").classList.toggle("hidden", isOoo());
  $("rob-col").classList.toggle("hidden", !hasRob());
  $("norob-col").classList.toggle("hidden", hasRob());
  document.querySelector(".hint-link").innerHTML = hasRob()
    ? `Tip: hover over any ticket like <span class="tag">ROB0</span> to see everywhere that instruction appears.`
    : `Tip: hover over any seat name like <span class="tag">ALU0</span> to see everywhere it appears.`;
  updateContext();
  goTo(Math.min(cycle, result.history.length));
  showScreen(screen);
  loadComparison(source, config);
  return true;
}

function showError(msg) {
  $("error").textContent = msg;
  $("error").classList.remove("hidden");
}

async function loadComparison(source, config) {
  const { ok, data } = await post("/api/compare", { source, config }).catch(() => ({ ok: false }));
  if (!ok) return;
  renderComparePrograms(data.by_program);
  renderCompareWidths(data.by_width, config.issue_width);
}

// Instructions issue in fetch order, so the n-th "Issue X -> SEAT, ROBk" event
// (or "Issue X -> SEAT" without a ROB) belongs to row n of the trace.
function collectIssueInfo() {
  const info = [];
  if (!isOoo()) return info;
  for (const snap of result.history) {
    for (const e of snap.events) {
      const m = e.match(/^Issue (.+) -> ([A-Z]+\d+)(?:, (ROB\d+))?$/);
      if (m) info.push({ seat: m[2], tag: m[3] || m[2] });
    }
  }
  return info;
}

// Which run of its instruction a row is (loops run the same instruction many times): 1, 2, 3…
function runNumbers(prog, timing) {
  const seen = {};
  return prog.map((p, i) => (timing && timing[i].squashed !== null ? 0 : (seen[p.pc] = (seen[p.pc] || 0) + 1)));
}
const repeats = (prog, timing) => {
  const n = {};
  prog.forEach((p, i) => { if (!timing || timing[i].squashed === null) n[p.pc] = (n[p.pc] || 0) + 1; });
  return n;
};

// ---------------------------------------------------------------- 04 results
const STALL_INFO = {
  raw: { label: "waiting for a result", color: "var(--wait)" },
  memory: { label: "memory ordering", color: "var(--issue)" },
  unit_busy: { label: "calculator busy", color: "var(--exec)" },
  cdb: { label: "result bus busy", color: "var(--ink)" },
  rob_full: { label: "reorder buffer full", color: "#7a1fa2" },
  rs_full: { label: "waiting seats full", color: "#7a1fa2" },
  branch: { label: "waiting for a branch", color: "#e07000" },
  waw: { label: "write-after-write", color: "#888" },
  war: { label: "write-after-read", color: "#bbb" },
};

function renderResults() {
  const m = result.metrics;
  const cyc = Object.fromEntries(MODES.map((k) => [k, runs[k]?.metrics.cycles ?? null]));
  const ino = cyc.inorder;
  const b = m.branches;

  let line;
  if (mode === "inorder") {
    const best = ["tomasulo", "norob"].filter((k) => cyc[k] != null).sort((x, y) => cyc[x] - cyc[y])[0];
    line = best && cyc[best] < ino
      ? `In order needs ${plural(ino, "cycle")}. ${MODE_NAME[best]} would finish <em>${plural(ino - cyc[best], "cycle")} sooner</em> (${(ino / cyc[best]).toFixed(2)}× as fast).`
      : `In order needs ${plural(ino, "cycle")}. The out-of-order processors can't beat it here.`;
  } else if (m.cycles < ino) {
    line = `${MODE_NAME[mode]} finished <em>${plural(ino - m.cycles, "cycle")} sooner</em> than in order. That's ${(ino / m.cycles).toFixed(2)}× as fast.`;
  } else if (m.cycles === ino) {
    const why = b.mispredicted ? "What it gained by running ahead, it lost on wrong guesses."
      : b.branches && mode === "norob" ? "Stopping at every branch takes away its head start."
      : "Every instruction waits for the one before it, so there's nothing to skip ahead to.";
    line = `${MODE_NAME[mode]} and in order both need ${plural(ino, "cycle")}. ${why}`;
  } else {
    line = `${MODE_NAME[mode]} is <em>${plural(m.cycles - ino, "cycle")} slower</em> than in order here. ${b.mispredicted ? `It guessed ${plural(b.mispredicted, "branch")} wrong and had to throw away ${plural(b.flushed, "instruction")}.` : ""}`;
  }
  // a short note comparing the two out-of-order designs
  let robNote = "";
  if (cyc.tomasulo != null && cyc.norob != null && b.branches && mode !== "inorder") {
    const rb = runs.tomasulo.metrics.branches;
    if (cyc.tomasulo < cyc.norob) robNote = `Guessing branches paid off: the ROB processor beat the no-ROB one by ${plural(cyc.norob - cyc.tomasulo, "cycle")}.`;
    else if (cyc.tomasulo > cyc.norob) robNote = `Here waiting at branches was cheaper than guessing: ${plural(rb.mispredicted, "wrong guess")} cost the ROB processor ${plural(cyc.tomasulo - cyc.norob, "cycle")}.`;
  }

  $("results-sub").textContent = `${cap(programName())} on the ${MODE_NAME[mode]} processor, compared with the other two on the same hardware.`;
  $("hero").innerHTML = `<div class="hero-num">${m.cycles}<small>cycles</small></div>
    <div class="hero-text"><h2>${line}</h2>${raceHtml(cyc, mode)}${robNote ? `<p class="rob-note">${robNote}</p>` : ""}</div>`;

  // Headline numbers, always visible
  const stalls = Object.entries(m.stalls).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
  const totalStalls = stalls.reduce((s, [, v]) => s + v, 0);
  const speed = mode === "inorder" ? 1 : ino / m.cycles;
  const kpi = (label, tip, num, unit, text, cls = "") => `<div class="kpi ${cls}">
      <div class="stat-label"><span class="term" data-tip="${tip}">${label}</span></div>
      <div class="kpi-num">${num}${unit ? `<small>${unit}</small>` : ""}</div><p>${text}</p></div>`;
  const kpis = [
    kpi("Speedup", "How many times faster than the in order processor on the same program and hardware.",
      speed.toFixed(2), "×", mode === "inorder" ? "this is the baseline" : speed > 1.005 ? `faster than in order (${ino} cycles)` : speed < 0.995 ? `slower than in order (${ino} cycles)` : `same as in order (${ino} cycles)`,
      speed > 1.005 ? "good" : speed < 0.995 ? "bad" : ""),
    kpi("IPC", "Instructions per cycle: how many instructions finish per clock tick on average. Higher is better.",
      m.ipc.toFixed(2), "", `${plural(m.instructions, "instruction")} in ${plural(m.cycles, "cycle")}`),
    kpi("CPI", "Cycles per instruction: the average number of clock ticks each instruction costs. Lower is better.",
      m.cpi.toFixed(2), "", "cycles per instruction"),
    kpi("Stalled cycles", "Cycles where something had to wait, each counted under one main cause.",
      totalStalls, "", totalStalls ? `mostly ${STALL_INFO[stalls[0][0]]?.label || stalls[0][0]}` : "nothing ever had to wait"),
  ];
  if (b.branches) kpis.push(kpi("Branches", "Branch instructions run, and how many were guessed wrong.",
    b.branches, "", mode === "tomasulo" ? `${plural(b.mispredicted, "wrong guess")}${b.flushed ? `, ${plural(b.flushed, "instruction")} flushed` : ""}` : "waited for each one"));
  $("kpis").innerHTML = kpis.join("");
  $("kpis").style.setProperty("--n", kpis.length);

  // Where the time went, and how busy the hardware was
  const maxStall = Math.max(...stalls.map(([, v]) => v), 1);
  const stallRows = totalStalls === 0
    ? `<p class="note">Nothing ever had to wait.</p>`
    : `<div class="mini">${stalls.map(([k, v]) => `<div class="mini-row"><span>${STALL_INFO[k]?.label || k}</span>
        <span class="bar"><i style="width:${(v / maxStall) * 100}%;background:${STALL_INFO[k]?.color || "#999"}"></i></span><b>${v}</b></div>`).join("")}</div>`;
  const units = Object.entries(m.unit_utilization).map(([u, v]) => `<div class="mini-row"><span>${cap(UNIT_NAME[u] || u)}</span>
    <span class="bar"><i style="width:${v * 100}%;background:var(--exec)"></i></span><b>${Math.round(v * 100)}%</b></div>`).join("");
  $("stats").innerHTML = `
    <div class="panel"><h3>Where the time went <span>${plural(totalStalls, "stalled cycle")}</span></h3>${stallRows}</div>
    <div class="panel"><h3>How busy the hardware was <span>share of cycles in use</span></h3>
      <div class="mini">${units}<div class="mini-row"><span>Result bus (CDB)</span><span class="bar"><i style="width:${m.cdb_utilization * 100}%;background:var(--ink)"></i></span><b>${Math.round(m.cdb_utilization * 100)}%</b></div></div></div>`;
}

// Cycles on all three processors as bars, with the speedup over in order beside each
function raceHtml(cyc, me) {
  const maxC = Math.max(...MODES.map((k) => cyc[k] || 0), 1);
  return `<div class="race">${MODES.filter((k) => cyc[k] != null).map((k) => {
    const x = cyc.inorder / cyc[k];
    const xs = k === "inorder" ? "baseline" : `${x.toFixed(2)}×`;
    return `<div class="race-row ${k === me ? "me" : ""}"><span>${MODE_NAME[k]}</span><div class="race-track"><div class="race-fill ${k === "inorder" ? "ino" : k === "norob" ? "nrb" : "tom"}" style="width:${(cyc[k] / maxC) * 100}%"></div></div><b>${cyc[k]}</b><i class="race-x ${x > 1.005 ? "up" : x < 0.995 ? "down" : ""}">${xs}</i></div>`;
  }).join("")}</div>`;
}

// The home page shows the three processors racing on the loaded program
function renderHome() {
  const cyc = Object.fromEntries(MODES.map((k) => [k, runs[k]?.metrics.cycles ?? null]));
  if (cyc.inorder == null || cyc.tomasulo == null) { $("home-proof").innerHTML = ""; return; }
  const x = cyc.inorder / cyc.tomasulo;
  $("home-proof").innerHTML = `<p class="home-kicker">On the “${esc(programName())}” example</p>
    <div class="proof-num">${x.toFixed(2)}<small>×</small></div>
    <p class="proof-text">${x > 1.005 ? "faster with out of order execution and a reorder buffer" : "no gain here: this program leaves nothing to run ahead"}</p>
    ${raceHtml(cyc, "tomasulo")}
    <p class="note">Cycles to finish. Fewer is better.</p>`;
}

// One bar per row: how much faster out of order is. The raw numbers sit in small print.
function speedRow(label, speedup, maxSpeed, detail, current) {
  // The bar measures only the gain over in order: no gain = empty bar, biggest gain = full bar.
  const gain = speedup > 1.005;
  const loss = speedup < 0.995;
  const w = gain && maxSpeed > 1 ? Math.max(3, ((speedup - 1) / (maxSpeed - 1)) * 100) : 0;
  return `<div class="chart-row ${current ? "current" : ""}">
    <div class="chart-label"><strong>${label}</strong><small>${detail}</small></div>
    <div class="bar-line"><div class="bar-bg"><span class="bar ${gain ? "tom" : "ino"}" style="width:${w}%"></span></div>
      <span class="bar-val ${gain ? "gain" : ""}">${gain ? `${speedup.toFixed(2)}× faster` : loss ? `slower (${speedup.toFixed(2)}×)` : "no gain"}</span></div>
  </div>`;
}

// The charts show the out-of-order design you picked (with a ROB if you picked in order).
const chartKey = () => (mode === "norob" ? "norob" : "tomasulo");
const chartSpeed = (r) => (mode === "norob" ? r.norob_speedup : r.speedup);

function renderComparePrograms(rows) {
  const max = Math.max(...rows.map(chartSpeed), 1);
  $("chart-programs").innerHTML = rows.map((r) =>
    speedRow(EXAMPLE_INFO[r.name]?.title || esc(r.name), chartSpeed(r), max,
      `${r.inorder.cycles} → ${r[chartKey()].cycles} cycles`, r.name === activeExample)).join("");
}

function renderCompareWidths(rows, width) {
  const max = Math.max(...rows.map(chartSpeed), 1);
  $("chart-widths").innerHTML = rows.map((r) =>
    speedRow(`${r.width} wide`, chartSpeed(r), max,
      `IPC ${r.inorder.ipc.toFixed(2)} → ${r[chartKey()].ipc.toFixed(2)}`, r.width === width)).join("");
}

// The instructions that really ran (not flushed), in program order: the same list on every processor.
function finishedRows(run) {
  return run.program.map((p, i) => ({ p, t: run.timing[i] })).filter((x) => x.t.commit !== null);
}

// Per instruction: the cycle it finished on each processor, on one shared cycle axis.
function renderInstrCompare() {
  if (MODES.some((k) => !runs[k])) { $("chart-instr").innerHTML = ""; return; }
  const rows = Object.fromEntries(MODES.map((k) => [k, finishedRows(runs[k])]));
  const max = Math.max(...MODES.map((k) => runs[k].history.length), 1);
  const nums = runNumbers(rows.inorder.map((x) => x.p));
  const reps = repeats(rows.inorder.map((x) => x.p));
  const short = { inorder: "in order", norob: "no ROB", tomasulo: "+ ROB" };
  const LIMIT = 12;
  const total = rows.inorder.length;
  const shown = showAllInstr ? total : Math.min(total, LIMIT);
  $("chart-instr").innerHTML = rows.inorder.slice(0, shown).map(({ p }, i) => {
    const at = Object.fromEntries(MODES.map((k) => [k, rows[k][i].t.commit]));
    const bars = MODES.map((k) => {
      let val = short[k];
      if (k !== "inorder") {
        const d = at.inorder - at[k];
        val = d > 0 ? `<span class="gain">${short[k]}: ${d} sooner</span>` : d < 0 ? `${short[k]}: ${-d} later` : `${short[k]}: same`;
      }
      return `<div class="bar-line ${k === mode ? "me" : ""}"><div class="bar-bg"><span class="bar ${k === "inorder" ? "ino" : k === "norob" ? "nrb" : "tom"}" style="width:${(at[k] / max) * 100}%"></span></div><span class="bar-val">${val}</span></div>`;
    }).join("");
    return `<div class="chart-row">
      <div class="chart-label"><strong class="mono-label">${esc(norm(p.text))}${reps[p.pc] > 1 ? ` <em class="run-badge">run ${nums[i]}</em>` : ""}</strong><small>finished at cycle ${MODES.map((k) => at[k]).join(" · ")}</small></div>
      <div class="pair">${bars}</div>
    </div>`;
  }).join("") + (total > LIMIT
    ? `<button class="linkish more-rows" id="toggle-instr">${showAllInstr ? "Show fewer" : `Show all ${total} (only ${LIMIT} shown; the last one finishes at cycle ${MODES.map((k) => rows[k][total - 1].t.commit).join(" · ")})`}</button>`
    : "");
  const tog = $("toggle-instr");
  if (tog) tog.onclick = () => { showAllInstr = !showAllInstr; renderInstrCompare(); };
}
let showAllInstr = false;

function programName() {
  return activeExample ? (EXAMPLE_INFO[activeExample]?.title || activeExample) : "your own code";
}

// Title and caption above the comparison chart always name the program being run.
function setCaption() {
  if (!result) return;
  const name = programName();
  const captions = {
    instr: `When each instruction of “${name}” finished on the three processors. Grey = in order, blue = no ROB, black = with ROB. Shorter means sooner. Flushed instructions are left out.`,
    widths: `“${name}” with 1, 2 and 4 instructions entering per cycle. The bar shows how much ${MODE_NAME[chartKey()].toLowerCase()} gains over in order. Your current width is marked ←.`,
    programs: `Not just your program: every example, on your current hardware. The bar shows how much ${MODE_NAME[chartKey()].toLowerCase()} gains over in order. “${name}” is marked ← if it's one of them.`,
  };
  const titles = {
    instr: `“${name}”, instruction by instruction`,
    widths: `“${name}” at different issue widths`,
    programs: "All example programs, for comparison",
  };
  $("chart-caption").textContent = captions[currentChart];
  $("compare-title").textContent = titles[currentChart];
}

// ---------------------------------------------------------------- moving through cycles
function goTo(c) {
  if (!result) return;
  cycle = Math.max(0, Math.min(c, totalCycles()));
  $("slider").value = cycle;
  $("cycle-label").innerHTML = `cycle <b>${cycle}</b> / ${totalCycles()}`;
  for (const id of ["clock", "clock2", "clock3"]) {
    const el = $(id);
    el.textContent = cycle;
    const block = el.parentElement;
    block.classList.remove("tick"); void block.offsetWidth; block.classList.add("tick");
  }

  // when comparing, this processor may already be done while the other keeps going
  const cc = Math.min(cycle, result.history.length);
  const snap = cc > 0 ? result.history[cc - 1] : null;
  const prev = cc > 1 ? result.history[cc - 2] : null;
  $("single-view").classList.toggle("hidden", comparing());
  $("compare-view").classList.toggle("hidden", !comparing());
  if (comparing()) renderCompare();
  renderStory(snap, prev);
  renderJourney(snap);
  renderTimeline();
  if (isOoo()) renderStations(snap);
  if (hasRob()) renderRob(snap);
  else if (isOoo()) renderNoRobBranch(snap);
  renderRegisters(snap, prev);
  renderMemory(snap, prev);
}

function play() {
  if (!result) return;
  if (timer) return stop();
  if (cycle >= totalCycles()) goTo(0);
  $("play").textContent = "❚❚ Pause";
  const step = () => {
    if (cycle >= totalCycles()) { stop(); return; }
    goTo(cycle + 1);
  };
  step();
  timer = setInterval(step, Number($("speed").value));
}

function stop() {
  clearInterval(timer);
  timer = null;
  $("play").textContent = "▶ Play";
}

function renderTicks() {
  // when comparing, a tick shows what happened on either processor
  const both = [result, ...(comparing() ? [runs[compareWith]] : [])];
  const merged = Array.from({ length: totalCycles() }, (_, c) => ({ events: both.flatMap((r) => r.history[c]?.events || []) }));
  $("ticks").innerHTML = merged.map((s) => {
    const flush = s.events.some((e) => e.startsWith("Flush"));
    const stall = s.events.some((e) => /stall/i.test(e));
    const commit = s.events.some((e) => e.startsWith("Commit") || e.startsWith("Store") || (mode === "norob" && e.startsWith("CDB")));
    return `<i class="${flush ? "ev-flush" : stall ? "ev-stall" : commit ? "ev-commit" : ""}"></i>`;
  }).join("");
}

// ---------------------------------------------------------------- 02 watch: narrator
const HAZARD_WHY = {
  RAW: "It needs a result that isn't ready yet, and an in-order processor can't skip ahead to later work.",
  WAW: "It would write a register that an older instruction still has to write.",
  WAR: "It would overwrite a register that an older instruction still has to read.",
  MEMORY: "An older memory instruction has to go first.",
  "unit busy": "The calculator it needs is still busy.",
};

const where = (s) => (s === "the end of the program" ? "the end of the program" : ins(s.replace(/^'|'$/g, "")));

// The instruction holding a ticket (ROB3) or, without a ROB, a seat (ALU0).
function robInstr(snap, tag) {
  const snaps = [snap];
  if (cycle > 1) snaps.push(result.history[cycle - 2]);
  for (const s of snaps) {
    const r = (s?.rob || []).find((x) => x.tag === tag);
    if (r) return r;
    const e = Object.values(s?.rs || {}).flat().find((x) => x && x.dest === tag);
    if (e) return { instr: e.instr, tag, dest: "", value: null };
  }
  return null;
}

// Turns one engine event string into a plain-language line.
function narrate(e, snap, prev) {
  let m;
  if ((m = e.match(/^Issue stall: waiting for branch (.+) to resolve$/)))
    return { k: "stall", label: "Blocked", text: `Nothing new can enter until ${ins(m[1])} knows where to go.`,
      why: "Without a reorder buffer a wrong guess couldn't be undone, so the processor doesn't guess." };
  if ((m = e.match(/^In-order stall \(branch\): waiting for (.+) to resolve$/)))
    return { k: "stall", label: "Blocked", text: `Nothing new can enter until ${ins(m[1])} knows where to go.`,
      why: "The in-order processor doesn't guess where branches go." };
  if ((m = e.match(/^Predict (.+): (taken|not taken), fetch continues at (.+)$/)))
    return { k: "branch", label: "Guess", text: `${ins(m[1])} doesn't know its answer yet, so the processor guesses <b>${m[2]}</b>.`,
      why: `It keeps fetching from ${where(m[3])}. If the guess is wrong, that work is thrown away later.` };
  if ((m = e.match(/^Branch (.+) resolved: (taken|not taken), MISPREDICTED/)))
    return { k: "flush", label: "Wrong guess", text: `${ins(m[1])} is actually <b>${m[2]}</b>. The guess was wrong!`,
      why: "Everything fetched after it is on the wrong path. It gets flushed when the branch reaches the front of the reorder buffer." };
  if ((m = e.match(/^Branch (.+) resolved: (taken|not taken), predicted correctly$/)))
    return { k: "branch", label: "Right guess", text: `${ins(m[1])} is <b>${m[2]}</b>, as guessed.`,
      why: "The instructions fetched after it were the right ones, so nothing is lost." };
  if ((m = e.match(/^Branch (.+) resolved: (taken|not taken), issue continues at (.+)$/)))
    return { k: "branch", label: "Decided", text: `${ins(m[1])} is <b>${m[2]}</b>.`,
      why: `New instructions can enter again, starting at ${where(m[3])}.` };
  if ((m = e.match(/^Flush (\d+) wrong-path instructions?; fetch restarts at (.+)$/)))
    return { k: "flush", label: "Flush", text: `${plural(Number(m[1]), "instruction")} from the wrong path ${m[1] === "1" ? "is" : "are"} thrown away.`,
      why: `They never changed registers or memory. Fetching restarts at ${where(m[2])}.` };
  if ((m = e.match(/^Issue (.+) -> ([A-Z]+\d+)$/)))
    return { k: "issue", label: "Enter", text: `${ins(m[1])} enters and takes waiting seat <b>${m[2]}</b>.`,
      why: `Anyone who needs its result now waits for seat ${tagHtml(m[2])}.` };
  if ((m = e.match(/^CDB: (\S+) broadcasts (\S+) = (-?\d+) for (.+)$/)))
    return { k: "write", label: "Share", text: `${ins(m[4])} shares its result on the bus: <b>${esc(m[2])} = <span class="val">${m[3]}</span></b>`,
      why: m[2] === "-" ? "" : `With no reorder buffer it goes straight into the register, so this instruction is finished.` };
  if ((m = e.match(/^Store (.+) writes mem\[(-?\d+)\] = (-?\d+)$/)))
    return { k: "commit", label: "Finish", text: `${ins(m[1])} writes <span class="val">${m[3]}</span> to memory[${m[2]}].`,
      why: "Without a reorder buffer a store writes memory as soon as it's done." };
  if ((m = e.match(/^(.+) waits: older store (\S+) to the same address hasn't written memory$/)))
    return { k: "wait", label: "Wait", text: `${ins(m[1])} has to wait.`,
      why: `An older store (${m[2]}) to the same address hasn't written memory yet, and with no reorder buffer there's no store queue to copy from.` };
  if ((m = e.match(/^Issue stall: ROB full \((.+)\)$/)))
    return { k: "stall", label: "Blocked", text: `${ins(m[1])} can't enter yet.`, why: "The reorder buffer is full. It needs a free ticket first." };
  if ((m = e.match(/^Issue stall: no free (\w+) station \((.+)\)$/)))
    return { k: "stall", label: "Blocked", text: `${ins(m[2])} can't enter yet.`, why: `All ${m[1]} waiting seats (reservation stations) are taken.` };
  if ((m = e.match(/^Issue (.+) -> (\w+) unit (\d+) \(exec (\d+)-(\d+)\)$/)))
    return { k: "issue", label: "Enter", text: `${ins(m[1])} enters and goes straight to ${m[2]} unit ${m[3]}.`,
      why: m[4] === m[5] ? `It computes in cycle ${m[4]}.` : `It computes in cycles ${m[4]}–${m[5]}.` };
  if ((m = e.match(/^Issue (.+) -> ([A-Z]+\d+), (ROB\d+)$/)))
    return { k: "issue", label: "Enter", text: `${ins(m[1])} enters and takes waiting seat <b>${m[2]}</b>.`,
      why: `It gets ticket ${tagHtml(m[3])}. Anyone who needs its result now waits for ${m[3]}.` };
  if ((m = e.match(/^Address of (.+) = (-?\d+)$/)))
    return { k: "addr", label: "Address", text: `${ins(m[1])} works out its memory address: <b>${m[2]}</b>.` };
  if ((m = e.match(/^Execute (.+) on (\w+) unit (\d+) \(cycles (\d+)-(\d+)\)$/))) {
    const n = Number(m[5]) - Number(m[4]) + 1;
    return { k: "exec", label: "Compute", text: `${ins(m[1])} starts computing on ${m[2]} unit ${m[3]}.`,
      why: n === 1 ? "It takes 1 cycle." : `It takes ${n} cycles (${m[4]}–${m[5]}).` };
  }
  if ((m = e.match(/^Forward (\S+) -> (.+) \(addr (-?\d+)\)$/)))
    return { k: "other", label: "Shortcut", text: `${ins(m[2])} takes its value straight from the store with ticket ${tagHtml(m[1])}.`,
      why: `That store writes address ${m[3]} but hasn't finished yet, so the load copies its data instead of reading memory (forwarding).` };
  if ((m = e.match(/^(.+) waits: older store (\S+) address unknown$/)))
    return { k: "wait", label: "Wait", text: `${ins(m[1])} has to wait.`,
      why: `An older store (${m[2]}) doesn't know its address yet, so they might touch the same memory.` };
  if ((m = e.match(/^(.+) waits: store (\S+) data not ready$/)))
    return { k: "wait", label: "Wait", text: `${ins(m[1])} has to wait.`,
      why: `It reads the same address as store ${m[2]}, and that store's data isn't ready yet.` };
  if ((m = e.match(/^(.+) waits for CDB$/)))
    return { k: "wait", label: "Wait", text: `${ins(m[1])} has its answer but must wait to share it.`,
      why: "The result bus is being used by an older instruction this cycle." };
  if ((m = e.match(/^CDB: (ROB\d+) broadcasts (\S+) = (-?\d+)$/))) {
    const r = robInstr(snap, m[1]);
    return { k: "write", label: "Share", text: `${r ? ins(r.instr) + " " : ""}shares its result on the bus: <b>${esc(m[2])} = <span class="val">${m[3]}</span></b>`,
      why: `Every instruction waiting for ${tagHtml(m[1])} picks up the value now.` };
  }
  if ((m = e.match(/^CDB: (.+) writes (x\d+) = (-?\d+)$/)))
    return { k: "write", label: "Share", text: `${ins(m[1])} shares its result: <b>${m[2]} = <span class="val">${m[3]}</span></b>` };
  if ((m = e.match(/^CDB: (.+) writes -$/)))
    return { k: "write", label: "Share", text: `${ins(m[1])} is done computing.` };
  if ((m = e.match(/^Commit (.+): mem\[(-?\d+)\] = (-?\d+)$/)))
    return { k: "commit", label: "Finish", text: `${ins(m[1])} finishes and writes <span class="val">${m[3]}</span> to memory[${m[2]}].`,
      why: "Stores only change memory when they finish, in program order." };
  if ((m = e.match(/^Commit (.+)$/))) {
    const r = (prev?.rob || []).find((x) => norm(x.instr) === norm(m[1]));
    return { k: "commit", label: "Finish", text: `${ins(m[1])} finishes.`,
      why: r && r.value != null ? `${esc(r.dest)} = ${r.value} is now saved for good.` : "" };
  }
  if ((m = e.match(/^In-order stall \(([^)]+)\): (.+)$/)))
    return { k: "stall", label: "Blocked", text: `${ins(m[2])} can't start yet.`, why: HAZARD_WHY[m[1]] || m[1] };
  return { k: "other", label: "Note", text: esc(e) };
}

const STORY_ORDER = { flush: -1, issue: 0, branch: 1, addr: 1, exec: 2, other: 3, write: 4, wait: 5, commit: 6, stall: 7 };

function cycleHeadline(lines) {
  const total = result.history.length;
  if (cycle === 0) return "Before the first cycle";
  if (cycle >= total) return "Last cycle. The program is complete.";
  const count = (k) => lines.filter((l) => l.k === k).length;
  const parts = [];
  if (count("issue")) parts.push(`${count("issue")} entered`);
  if (count("exec")) parts.push(`${count("exec")} started computing`);
  if (count("write")) parts.push(`${count("write")} shared a result`);
  if (count("commit")) parts.push(`${count("commit")} finished`);
  if (lines.some((l) => l.label === "Flush")) return "Wrong guess! Flushing the wrong path.";
  if (count("stall") || count("wait")) parts.push(`${count("stall") + count("wait")} had to wait`);
  if (!parts.length) return "A quiet cycle.";
  // "1 instruction shared a result, 2 finished."
  const n = parseInt(parts[0], 10);
  parts[0] = parts[0].replace(/^\d+/, `${n} instruction${n === 1 ? "" : "s"}`);
  return parts.join(", ") + ".";
}

function renderStory(snap, prev) {
  const total = result.history.length;
  const lines = snap ? snap.events.map((e) => narrate(e, snap, prev)).sort((a, b) => STORY_ORDER[a.k] - STORY_ORDER[b.k]) : [];
  const headline = cycleHeadline(lines);
  $("narrator-title").textContent = headline;
  $("inside-title").textContent = headline;

  if (!snap) {
    $("narrator-sub").innerHTML = `${plural(result.program.length, "instruction")} are lined up. Press <b>Play</b> or <kbd>→</kbd> to start.`;
    $("story").innerHTML = `<li class="empty">Nothing has happened yet. Each cycle, this list explains in plain words what changed.</li>`;
    return;
  }
  const live = (t) => t.squashed === null || t.squashed > cycle;
  const working = result.timing.filter((t) => live(t) && t.exec_start !== null && t.exec_start <= cycle && cycle <= t.exec_end).length;
  const done = result.timing.filter((t) => t.commit !== null && t.commit <= cycle).length;
  const all = result.metrics.instructions;
  const flushed = result.timing.filter((t) => t.squashed !== null && t.squashed <= cycle).length;
  $("narrator-sub").innerHTML = cycle >= total
    ? `All ${all} instructions finished in ${total} cycles${flushed ? ` (${flushed} more were flushed)` : ""}. See <a href="#results">04 Results</a>, or press ⏮ to watch again.`
    : `${done} of ${all} finished · ${working} computing right now${flushed ? ` · ${flushed} flushed` : ""}`;

  $("story").innerHTML = lines.length
    ? lines.map((l) => `<li class="k-${l.k}"><span class="kind">${l.label}</span><span>${l.text}${l.why ? `<span class="why">${l.why}</span>` : ""}</span></li>`).join("")
    : `<li class="empty">Nothing new this cycle. Instructions that are computing keep working, and the rest keep waiting.</li>`;
}

// ---------------------------------------------------------------- 02 watch: instruction progress
const STOPS = [
  { key: "issue", name: "Enter" },
  { key: "wait", name: "Wait" },
  { key: "exec", name: "Compute" },
  { key: "write", name: "Share" },
  { key: "commit", name: "Finish" },
];

// Where instruction i is at cycle c: { stage (-1..5), status html, cls }
function journeyState(i, c, snap) {
  const t = result.timing[i];
  const op = result.program[i].op;
  const isStore = noCdb(op);
  const unit = UNIT_NAME[UNIT_OF[op]];
  const evs = (snap?.events || []).filter((e) => norm(e).includes(norm(result.program[i].text)));

  if (t.squashed !== null && c >= t.squashed)
    return { stage: 6, cls: "c-flush", status: `<b>Flushed ✕</b>${c === t.squashed ? "Thrown away just now: wrong path" : `Wrong path, thrown away at cycle ${t.squashed}`}` };
  if (t.issue === null || c < t.issue) {
    // stall messages are about the next instruction to enter, i.e. the first one not yet issued
    const next = result.timing.findIndex((x) => x.issue > c);
    const blocked = i === next ? (snap?.events || []).find((e) => /stall/i.test(e)) : null;
    if (blocked) return { stage: -1, cls: "c-stall", status: `<b>Blocked</b>${narrate(blocked, snap, null).why}` };
    return { stage: -1, cls: "", status: c === 0 ? "<b>Not started</b>In line to enter" : "<b>Not started</b>Still in line" };
  }
  if (t.commit !== null && c >= t.commit) {
    const what = isBranch(op) ? "Its direction is final" : op === "sw" ? "Memory is written" : "Its result is saved";
    return { stage: 5, cls: "c-commit", status: c === t.commit ? `<b>Finished just now ✓</b>${what}` : `<b>Finished ✓</b>at cycle ${t.commit}` };
  }
  if (c === t.issue && (t.exec_start === null || t.exec_start > c)) {
    const tag = issueInfo[i]?.tag;
    const got = !tag ? "Sent to a calculator" : hasRob() ? `Got ticket ${tagHtml(tag)} and a seat` : `Got seat ${tagHtml(tag)}`;
    return { stage: 0, cls: "c-issue", status: `<b>Just entered</b>${got}` };
  }
  if (t.exec_start === null || c < t.exec_start) return { stage: 1, cls: "c-wait", status: waitingReason(i, snap, evs) };
  if (c <= t.exec_end) {
    const n = t.exec_end - t.exec_start + 1;
    return { stage: 2, cls: "c-exec", status: `<b>Computing</b>On the ${unit} unit${n > 1 ? `, cycle ${c - t.exec_start + 1} of ${n}` : ""}` };
  }
  if (!isStore && (t.write === null || c < t.write))
    return { stage: 3, cls: "c-wait", status: "<b>Answer ready</b>Waiting for the result bus to be free" };
  if (!isStore && c === t.write) {
    const r = issueInfo[i] ? robInstr(snap, issueInfo[i].tag) : null;
    return { stage: 3, cls: "c-write", status: `<b>Sharing its result</b>${r && r.value != null ? `${esc(r.dest)} = ${r.value}` : "Others can use it now"}` };
  }
  if (isBranch(op)) {
    if (!isOoo()) return { stage: 4, cls: "c-wait", status: "<b>Direction known</b>Finishes when it's its turn" };
    const r = hasRob() ? (snap?.rob || []).find((x) => x.seq === i) : null;
    const wrong = r?.branch?.mispredicted;
    return { stage: 4, cls: wrong ? "c-stall" : "c-wait", status: wrong
      ? "<b>Guessed wrong!</b>Flushes everything behind it when it reaches the front"
      : "<b>Guessed right</b>Waiting its turn to finish" };
  }
  return { stage: 4, cls: "c-wait", status: isStore
    ? "<b>Ready to finish</b>Writes memory when it's its turn"
    : "<b>Done, waiting its turn</b>Older instructions must finish first" };
}

function waitingReason(i, snap, evs) {
  const ev = evs.find((e) => /waits/.test(e));
  if (ev) return `<b>Waiting</b>${narrate(ev, snap, null).why}`;
  const tag = issueInfo[i]?.tag;
  if (snap && tag) {
    const entry = Object.values(snap.rs).flat().find((e) => e && e.seq === i);
    if (entry) {
      const needs = [entry.vj, entry.vk].filter((v) => typeof v === "string");
      if (needs.length) {
        const who = needs.map((tg) => { const r = robInstr(snap, tg); return r ? ins(r.instr) : tagHtml(tg); }).join(" and ");
        return `<b>Waiting for inputs</b>Needs the result of ${who}`;
      }
      return `<b>Waiting</b>Inputs ready, waiting for a free ${UNIT_NAME[UNIT_OF[result.program[i].op]]} unit`;
    }
  }
  return "<b>Waiting</b>Its inputs or a calculator aren't ready yet";
}

function stopLabel(i, key, c) {
  const t = result.timing[i];
  switch (key) {
    case "issue": return t.issue !== null && t.issue <= c ? `c${t.issue}` : "";
    case "wait": {
      if (t.issue === null || t.issue >= c) return "";
      const started = t.exec_start !== null && t.exec_start <= c;
      const n = (started ? t.exec_start : c + 1) - t.issue - 1;
      return n <= 0 ? (started ? "none" : "") : `${n} cyc`;
    }
    case "exec":
      if (t.exec_start === null || t.exec_start > c) return "";
      return t.exec_start === t.exec_end ? `c${t.exec_start}` : `c${t.exec_start}–${Math.min(t.exec_end, c)}`;
    case "write":
      if (noCdb(result.program[i].op)) return t.exec_end !== null && t.exec_end < c ? "skip" : "";
      return t.write !== null && t.write <= c ? `c${t.write}` : "";
    case "commit": return t.commit !== null && t.commit <= c ? `c${t.commit}` : "";
  }
  return "";
}

function renderJourney(snap, target = "journey") {
  const nums = runNumbers(result.program, result.timing);
  const reps = repeats(result.program, result.timing);
  $(target).innerHTML = result.program.map((p, i) => {
    const st = journeyState(i, cycle, snap);
    const flushed = st.stage === 6;
    const rowCls = flushed ? (result.timing[i].squashed === cycle ? "is-active is-flushed" : "is-done is-flushed")
      : st.stage === 5 ? (result.timing[i].commit === cycle ? "is-active" : "is-done")
      : st.stage === -1 ? (st.cls === "c-stall" ? "is-active" : "is-future") : "is-active";
    const reached = flushed ? journeyReached(i) : st.stage;
    const stops = STOPS.map((s, k) => {
      let cls = `stop st-${s.key}`;
      if (reached > k) cls += " done";
      else if (reached === k && !flushed) cls += " current";
      if (noCdb(p.op) && s.key === "write") cls += " skipped";
      const lc = flushed ? result.timing[i].squashed - 1 : cycle;     // a flushed row stops where it was thrown away
      return `<div class="${cls}" title="${s.name}"><i></i><small>${stopLabel(i, s.key, lc)}</small></div>`;
    }).join("");
    const fill = reached <= 0 ? 0 : Math.min(reached, 4) * 20;
    const badge = reps[p.pc] > 1 && nums[i] ? `<em class="run-badge" title="This instruction runs ${reps[p.pc]} times (a loop)">run ${nums[i]}</em>` : "";
    return `<div class="jrow ${rowCls}">
      <span class="num">${i + 1}</span>
      <span class="code" title="${esc(p.text)}">${esc(norm(p.text))}${badge}</span>
      <div class="track"><div class="fill" style="width:${fill}%"></div>${stops}</div>
      <div class="status ${st.cls}">${st.status}</div>
    </div>`;
  }).join("");
}

// ---------------------------------------------------------------- 02 watch: side by side (optional)
function renderCompare() {
  const keys = [mode, compareWith];
  const len = Object.fromEntries(keys.map((k) => [k, runs[k].history.length]));
  const [a, b] = keys;
  const bothDone = cycle >= len[a] && cycle >= len[b];
  const faster = len[a] === len[b] ? null : len[a] < len[b] ? a : b;
  $("cmp-title").textContent = cycle === 0 ? `${MODE_NAME[a]} vs. ${MODE_NAME[b]}`
    : bothDone ? (faster ? `${MODE_NAME[faster]} wins by ${plural(Math.abs(len[a] - len[b]), "cycle")}.` : "A tie: both took the same number of cycles.")
    : cycle >= Math.min(len[a], len[b]) ? `${MODE_NAME[faster]} is done. The other is still working.`
    : "Both are still running.";

  $("compare-cols").innerHTML = keys.map((k, n) => inRun(k, () => {
    const L = len[k];
    const cc = Math.min(cycle, L);
    const snap = cc > 0 ? result.history[cc - 1] : null;
    const prev = cc > 1 ? result.history[cc - 2] : null;
    let line;
    if (cycle === 0) line = "Waiting to start.";
    else if (cycle > L) line = `Finished at cycle ${L} ✓`;
    else if (cycle === L) line = "Finished just now ✓";
    else line = cycleHeadline(snap.events.map((e) => narrate(e, snap, prev)));
    const doneCount = result.timing.filter((t) => t.commit !== null && t.commit <= cycle).length;
    const state = cycle >= L
      ? `<span class="cmp-state ${k === faster ? "win" : ""}">${L} cycles${k === faster && bothDone ? " · faster" : ""}</span>`
      : `<span class="cmp-state">${doneCount} of ${result.metrics.instructions} finished</span>`;
    renderJourney(snap, "cmp-tmp");
    return `<div class="cmp-col ${n === 0 ? "me" : ""}">
      <div class="cmp-head"><span class="cmp-name">${MODE_NAME[k]}</span>${state}</div>
      <p class="cmp-line">${line}</p>
      <div class="journey compact">${$("cmp-tmp").innerHTML}</div>
    </div>`;
  })).join("");
}

function syncCompareOption() {
  const sel = $("compare-with");
  const others = MODES.filter((k) => k !== mode);
  const keep = others.includes(sel.value) ? sel.value : others.includes("inorder") ? "inorder" : others[0];
  sel.innerHTML = others.map((k) => `<option value="${k}" ${k === keep ? "selected" : ""}>${MODE_NAME[k]}</option>`).join("");
  compareWith = $("compare-on").checked ? sel.value : null;
  $("compare-opt").classList.toggle("on", !!compareWith);
}

function compareChanged() {
  syncCompareOption();
  if (!result) return;
  $("slider").max = totalCycles();
  renderTicks();
  updateContext();
  goTo(Math.min(cycle, totalCycles()));
}

// How far a flushed instruction got before it was thrown away (for the greyed-out track).
function journeyReached(i) {
  const t = result.timing[i], c = t.squashed - 1;
  if (t.write !== null && t.write <= c) return 4;
  if (t.exec_start !== null && t.exec_start <= c) return t.exec_end <= c ? 3 : 2;
  return t.issue <= c ? 1 : 0;
}

function renderTimeline() {
  const total = result.history.length;
  let html = "<tr><th></th>";
  for (let c = 1; c <= total; c++) html += `<th class="${c === cycle ? "now" : ""}">${c}</th>`;
  html += "</tr>";
  result.program.forEach((p, i) => {
    const t = result.timing[i];
    const gone = t.squashed !== null && t.squashed <= cycle;
    html += `<tr class="${gone ? "flushed" : ""}"><td class="name">${esc(norm(p.text))}</td>`;
    for (let c = 1; c <= total; c++) {
      let letter = "";
      if (t.squashed !== null && c > t.squashed) letter = "";
      else if (c === t.squashed) letter = "F";
      else if (c === t.issue) letter = "I";
      else if (t.exec_start !== null && c >= t.exec_start && c <= t.exec_end) letter = "E";
      else if (c === t.write) letter = "W";
      else if (c === t.commit) letter = "C";
      const cls = [c > cycle ? "future" : "", c === cycle ? "now" : ""].join(" ");
      html += `<td class="${cls}">${letter ? `<span class="cell c-${letter}">${letter}</span>` : ""}</td>`;
    }
    html += "</tr>";
  });
  $("timeline").innerHTML = html;
}

// ---------------------------------------------------------------- 03 inside
function renderStations(snap) {
  const rs = snap ? snap.rs : Object.fromEntries(Object.entries(result.config.rs_count).map(([u, n]) => [u, Array(n).fill(null)]));
  $("stations").innerHTML = ["alu", "mul", "mem"].filter((u) => rs[u]).map((unit) => {
    // Busy seats get a full card; all the empty ones share one small slot.
    const busy = rs[unit].map((e, i) => {
      if (!e) return "";
      const name = `${unit.toUpperCase()}${i}`;
      const waitsOn = [e.vj, e.vk].filter((v) => typeof v === "string");
      const ops = [e.vj, e.vk].filter((v) => v !== null && v !== undefined).map((v) =>
        typeof v === "string" ? `<span class="tag" data-link="${esc(v)}">waits ${esc(v)}</span>` : `<span class="v">${v}</span>`).join("");
      const state = e.executing ? "running" : "waiting";
      return `<div class="seat busy ${state}" data-link="${esc([e.dest, ...waitsOn].join(" "))}">
        <span class="sname">${name}<span class="badge ${state}">${e.executing ? "computing" : "waiting"}</span></span>
        <div class="sop" title="${esc(e.instr)}">${esc(norm(e.instr))}</div>
        <div class="ops">${ops}</div>
      </div>`;
    }).join("");
    const free = rs[unit].filter((e) => !e).length;
    const freeSlot = free ? `<div class="seat free">${free === rs[unit].length ? "all" : free} free</div>` : "";
    return `<div class="unit"><div class="unit-label">${UNIT_NAME[unit]} seats <span>(${UNIT_OPS[unit]}) · ${rs[unit].length - free} of ${rs[unit].length} taken</span></div>
      <div class="seats">${busy}${freeSlot}</div></div>`;
  }).join("");
}

function renderRob(snap) {
  const rob = snap ? snap.rob : [];
  const size = result.config.rob_size;
  if (!rob.length) {
    $("rob").innerHTML = `<div class="empty-box">Empty. ${cycle === 0 ? "Instructions get a ticket here when they enter." : "Every instruction has finished."}</div>`;
    return;
  }
  const state = (r) => {
    if (r.branch) {
      const guess = `guessed ${r.branch.predicted ? "taken" : "not taken"}`;
      if (!r.ready) return guess;
      return r.branch.mispredicted ? "wrong guess!" : `${guess} ✓`;
    }
    return r.ready ? (r.value != null ? `ready · ${r.value}` : "ready") : "working";
  };
  $("rob").innerHTML = `<div class="rob-head-label">▼ Front of the line, finishes next</div>` + rob.map((r, i) => `
    <div class="ticket ${r.ready ? "ready" : ""} ${i === 0 ? "head" : ""} ${r.branch?.mispredicted ? "wrong" : ""}" data-link="${esc(r.tag)}">
      <span class="tno">${esc(r.tag)}</span>
      <span class="tins">${esc(norm(r.instr))}<small>→ ${esc(r.dest)}</small></span>
      <span class="tstate">${state(r)}</span>
    </div>`).join("") + `<div class="free">${size - rob.length} of ${size} tickets free</div>`;
}

// Without a ROB: say whether issue is stopped at a branch right now.
function renderNoRobBranch(snap) {
  const el = $("norob-branch");
  const ev = (snap?.events || []).find((e) => e.startsWith("Issue stall: waiting for branch"));
  el.classList.toggle("hidden", !ev);
  if (ev) el.innerHTML = `Right now: nothing can enter until ${ins(ev.match(/branch (.+) to resolve/)[1])} is decided.`;
}

function renderRegisters(snap, prev) {
  const used = new Set();
  result.program.forEach((p) => (p.text.match(/x(\d+)/g) || []).forEach((r) => used.add(Number(r.slice(1)))));
  const regs = { ...(snap ? snap.regs : Object.fromEntries(Array.from({ length: 32 }, (_, i) => [i, i]))), 0: 0 };
  const before = prev ? prev.regs : null;
  const pending = snap ? snap.reg_status : {};
  let html = "";
  for (let r = 0; r < 32; r++) {
    const v = regs[r];
    const pend = pending[`x${r}`];
    // By default only registers the program touches (or that changed) are shown.
    if (!showAllRegs && !used.has(r) && v === r && !pend) continue;
    const cls = ["reg", "used", v !== r ? "changed" : "", before && before[r] !== v ? "flash" : "", pend ? "pending" : ""].join(" ");
    const tip = pend ? `x${r} will get the result of ${pend}` : v !== r ? `x${r} changed from ${r} to ${v}` : `x${r} = ${v}`;
    html += `<div class="${cls}" data-tip="${tip}" ${pend ? `data-link="${pend}"` : ""}><span class="rn">x${r}</span><span class="rv">${v}</span>${pend ? `<span class="pend">${pend}</span>` : ""}</div>`;
  }
  $("regs").innerHTML = html;
  $("toggle-regs").textContent = showAllRegs ? "show only used" : "show all 32";
}
let showAllRegs = false;

function renderMemory(snap, prev) {
  const mem = snap ? Object.entries(snap.memory) : [];
  const before = prev ? prev.memory : {};
  // Memory gets its own column only once something has been written.
  $("memory-col").classList.toggle("hidden", !mem.length);
  $("state-cols").classList.toggle("solo", !mem.length);
  $("memory-note").textContent = mem.length ? "" : "Memory: nothing written yet, so every address reads as 0.";
  $("memory").innerHTML = mem.map(([a, v]) =>
    `<div class="mcell ${before[a] !== v ? "flash" : ""}"><span class="rn">[${a}]</span><span class="rv">${v}</span></div>`).join("");
}

// Hovering anything tagged with a ticket (ROB3…) highlights that ticket everywhere on the Inside screen.
function setupLinking() {
  const box = $("screen-inside");
  const clear = () => box.querySelectorAll(".linked").forEach((el) => el.classList.remove("linked"));
  box.addEventListener("mouseover", (e) => {
    clear();
    const el = e.target.closest("[data-link]");
    if (!el) return;
    const tag = (e.target.closest(".tag[data-link]") || el).dataset.link.split(" ")[0];
    box.querySelectorAll("[data-link]").forEach((x) => {
      if (x.dataset.link.split(" ").includes(tag)) x.classList.add("linked");
    });
  });
  box.addEventListener("mouseleave", clear);
}

// ---------------------------------------------------------------- 01 setup: examples
function renderExamples() {
  const ORDER = ["mixed", "dependent", "independent", "long_mul", "memory", "loop", "branch"];
  const rank = (n) => (ORDER.includes(n) ? ORDER.indexOf(n) : 99);
  const names = Object.keys(programs).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  $("examples").innerHTML = names.map((n) => {
    const info = EXAMPLE_INFO[n] || { title: n, text: "" };
    const count = programs[n].split("\n").filter((l) => l.replace(/#.*/, "").replace(/^\s*\w+:/, "").trim()).length;
    return `<button class="example ${n === activeExample ? "active" : ""}" data-name="${esc(n)}">
      <strong>${esc(info.title)}</strong><em class="count">${count} instr</em>${info.text ? `<span>${esc(info.text)}</span>` : ""}
    </button>`;
  }).join("") + (activeExample === null
    ? `<div class="example custom active"><strong>Your own code</strong><span>Edited below. Press “Use this code” to load it.</span></div>` : "");
  $("examples").querySelectorAll(".example[data-name]").forEach((b) => { b.onclick = () => selectExample(b.dataset.name); });
}

function selectExample(name) {
  activeExample = name;
  showAllInstr = false;
  $("source").value = programs[name];
  cycle = 0;
  renderExamples();
  runSimulation();
}

function setMode(m) {
  if (mode === m) return;
  mode = m;
  document.querySelectorAll(".mode").forEach((x) => {
    x.classList.toggle("active", x.dataset.mode === m);
    x.setAttribute("aria-checked", x.dataset.mode === m);
  });
  syncCompareOption();
  runSimulation();
}

// ---------------------------------------------------------------- tour, guide, tooltips
const TOUR = [
  { title: "Welcome", body: "This app shows how a processor runs a small program, <b>one clock tick at a time</b>. You don't need to know anything in advance: every step is explained in plain words.",
    art: ["01", "Setup", "02", "Watch", "03", "Inside", "04", "Results"] },
  { title: "01 · Setup", body: "Pick an example program and a processor type. The <b>Loop</b> and <b>Wrong guess</b> examples show branches. Then press the red <b>Start watching</b> button." },
  { title: "02 · Watch", body: "Press <b>Play</b> in the black bar at the bottom, or use <kbd>←</kbd> <kbd>→</kbd>. The big headline explains what happened in each cycle, and every instruction shows its progress through five stops." },
  { title: "03 · Inside", body: "Curious about the hardware? This screen shows the waiting seats, the reorder buffer, the registers and memory at the same cycle." },
  { title: "04 · Results", body: "How many cycles it took on all three processors (in order, out of order without and with a reorder buffer), and why time was lost. Hover over any <span class='term'>dotted word</span> for an explanation." },
];
let tourStep = 0;

function showTour(step = 0) {
  tourStep = step;
  const s = TOUR[step];
  const art = s.art ? `<div class="tour-art">${[0, 2, 4, 6].map((k) => `<div><span>${s.art[k]}</span>${s.art[k + 1]}</div>`).join("")}</div>` : "";
  $("tour-body").innerHTML = `<div class="tour-num">Step ${step + 1} of ${TOUR.length}</div><h2>${s.title}</h2><p>${s.body}</p>${art}`;
  $("tour-dots").innerHTML = TOUR.map((_, i) => `<i class="${i === step ? "on" : ""}"></i>`).join("");
  $("tour-next").textContent = step === TOUR.length - 1 ? "Let's go" : "Next";
  $("tour-skip").classList.toggle("hidden", step === TOUR.length - 1);
  $("tour").classList.remove("hidden");
  $("tour-next").focus();
}

function closeOverlay(id) {
  $(id).classList.add("hidden");
  if (id === "tour") localStorage.setItem("tomasulo-tour-seen", "1");
}

function setupTooltips() {
  const tip = $("tip");
  document.addEventListener("mouseover", (e) => {
    const el = e.target.closest("[data-tip]");
    if (!el) { tip.classList.add("hidden"); return; }
    tip.textContent = el.dataset.tip;
    tip.classList.remove("hidden");
    const r = el.getBoundingClientRect();
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    tip.style.left = Math.min(Math.max(8, r.left + r.width / 2 - tw / 2), window.innerWidth - tw - 8) + "px";
    tip.style.top = (r.top - th - 8 < 8 ? r.bottom + 8 : r.top - th - 8) + "px";
  });
  document.addEventListener("scroll", () => tip.classList.add("hidden"), true);
}

// ---------------------------------------------------------------- startup
async function init() {
  try {
    [defaults, programs] = await Promise.all([
      fetch("/api/defaults").then((r) => r.json()),
      fetch("/api/programs").then((r) => r.json()),
    ]);
  } catch {
    showError("Can't reach the simulator. Start it with: python -m tomasulo.server");
    return;
  }
  buildConfigForm();
  activeExample = programs.mixed ? "mixed" : Object.keys(programs)[0] ?? null;
  $("source").value = activeExample ? programs[activeExample] : "";
  renderExamples();

  document.querySelectorAll(".mode").forEach((b) => { b.onclick = () => setMode(b.dataset.mode); });
  syncCompareOption();
  $("compare-on").onchange = compareChanged;
  $("compare-with").onchange = () => { $("compare-on").checked = true; compareChanged(); };
  $("compare-off").onclick = () => { $("compare-on").checked = false; compareChanged(); };
  $("source").addEventListener("input", () => {
    if (activeExample !== null) { activeExample = null; renderExamples(); }
  });
  $("source").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); cycle = 0; runSimulation(); }
  });
  $("run").onclick = () => { cycle = 0; runSimulation(); };
  $("reset-config").onclick = () => { buildConfigForm(); runSimulation(); };
  $("start").onclick = async () => {
    if (activeExample === null && !(await runSimulation())) return;
    if (!result) return;
    goTo(0);
    location.hash = "#watch";
  };

  document.querySelectorAll("#screen-watch .switch button").forEach((b, _, all) => {
    b.onclick = () => {
      all.forEach((x) => x.classList.toggle("on", x === b));
      $("view-journey").classList.toggle("hidden", b.dataset.view !== "journey");
      $("view-timeline").classList.toggle("hidden", b.dataset.view !== "timeline");
    };
  });
  const showChart = (name) => {
    currentChart = name;
    document.querySelectorAll("#compare-switch button").forEach((x) => x.classList.toggle("on", x.dataset.chart === name));
    ["instr", "widths", "programs"].forEach((c) => $("chart-" + c).classList.toggle("hidden", c !== name));
    setCaption();
  };
  document.querySelectorAll("#compare-switch button").forEach((b) => { b.onclick = () => showChart(b.dataset.chart); });

  $("toggle-regs").onclick = () => {
    showAllRegs = !showAllRegs;
    const snap = cycle > 0 ? result.history[cycle - 1] : null;
    renderRegisters(snap, null);
  };
  setupLinking();

  $("first").onclick = () => { stop(); goTo(0); };
  $("prev").onclick = () => { stop(); goTo(cycle - 1); };
  $("next").onclick = () => { stop(); goTo(cycle + 1); };
  $("last").onclick = () => { stop(); goTo(totalCycles()); };
  $("play").onclick = play;
  $("slider").oninput = (e) => { stop(); goTo(Number(e.target.value)); };
  $("speed").onchange = () => { if (timer) { stop(); play(); } };

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeOverlay("tour"); closeOverlay("guide"); return; }
    if (["TEXTAREA", "INPUT", "SELECT"].includes(e.target.tagName)) return;
    if (!$("tour").classList.contains("hidden") || !$("guide").classList.contains("hidden")) return;
    if (!PLAYER_SCREENS.includes(screen)) return;
    if (e.key === "ArrowRight") { stop(); goTo(cycle + 1); }
    if (e.key === "ArrowLeft") { stop(); goTo(cycle - 1); }
    if (e.key === " ") { e.preventDefault(); play(); }
  });

  $("open-guide").onclick = () => $("guide").classList.remove("hidden");
  $("open-tour").onclick = () => showTour(0);
  $("home-tour").onclick = () => showTour(0);
  $("home-guide").onclick = () => $("guide").classList.remove("hidden");
  $("watch-again").onclick = () => { goTo(0); location.hash = "#watch"; play(); };
  document.querySelectorAll("[data-close]").forEach((b) => { b.onclick = () => closeOverlay(b.dataset.close); });
  document.querySelectorAll(".overlay").forEach((d) => {
    d.addEventListener("click", (e) => { if (e.target === d) closeOverlay(d.id); });
  });
  $("tour-next").onclick = () => (tourStep < TOUR.length - 1 ? showTour(tourStep + 1) : closeOverlay("tour"));
  $("tour-skip").onclick = () => closeOverlay("tour");
  setupTooltips();

  window.addEventListener("hashchange", () => showScreen(location.hash.slice(1)));
  screen = location.hash.slice(1) || "home";
  await runSimulation();
  showScreen(screen);
  if (screen === "setup" && !localStorage.getItem("tomasulo-tour-seen")) showTour(0);
}

init();
