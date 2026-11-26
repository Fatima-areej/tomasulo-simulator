from dataclasses import asdict
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from .config import Config, ConfigError, OP_UNIT
from .engine import TomasuloSim
from .isa import parse_program, ParseError

PROGRAMS_DIR = Path(__file__).resolve().parent.parent / "programs"

app = Flask(__name__, static_folder="static", static_url_path="/static")


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/programs")
def programs():
    """All example programs in programs/, so the page can offer them in a dropdown."""
    return jsonify({p.stem: p.read_text() for p in sorted(PROGRAMS_DIR.glob("*.s"))})


@app.get("/api/defaults")
def defaults():
    return jsonify(Config().to_dict())


@app.post("/api/simulate")
def simulate():
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400
    try:
        program = parse_program(data.get("source", ""))
        if not program:
            raise ValueError("The program is empty.")
        cfg = Config.from_dict(data.get("config", {}))
        sim = TomasuloSim(program, cfg).run()
    except (ParseError, ConfigError, ValueError, RuntimeError) as e:
        return jsonify({"error": str(e)}), 400

    return jsonify({
        "summary": cfg.summary(),
        "config": cfg.to_dict(),
        "program": [{"text": i.text, "op": i.op} for i in program],
        "timing": [asdict(t) for t in sim.timing],
        "history": sim.history,
        "metrics": compute_metrics(sim, cfg),
    })


def compute_metrics(sim, cfg):
    cycles = sim.total_cycles
    busy = {u: 0 for u in cfg.unit_count}
    for instr in sim.program:
        # a pipelined unit is only blocked for 1 cycle per instruction
        busy[OP_UNIT[instr.op]] += 1 if cfg.pipelined_units else cfg.latency[instr.op]
    writes = sum(1 for t in sim.timing if t.write is not None)
    return {
        "cycles": cycles,
        "instructions": len(sim.program),
        "ipc": round(sim.ipc, 2),
        "cpi": round(1 / sim.ipc, 2),
        "stalls": sim.stalls,
        "unit_utilization": {u: round(busy[u] / (cycles * cfg.unit_count[u]), 2) for u in busy},
        "cdb_utilization": round(writes / (cycles * cfg.cdb_count), 2),
    }


if __name__ == "__main__":
    app.run(debug=True, port=5000)