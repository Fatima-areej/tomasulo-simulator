from dataclasses import asdict
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from .compare import compare_programs, compare_widths
from .config import Config, ConfigError
from .engine import NoROBSim, TomasuloSim
from .inorder import InOrderSim
from .isa import parse_program, ParseError

PROGRAMS_DIR = Path(__file__).resolve().parent.parent / "programs"

SIMULATORS = {"tomasulo": TomasuloSim, "norob": NoROBSim, "inorder": InOrderSim}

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
    mode = data.get("mode", "tomasulo")
    if mode not in SIMULATORS:
        return jsonify({"error": f"Unknown mode '{mode}'."}), 400
    try:
        program = parse_program(data.get("source", ""))
        if not program:
            raise ValueError("The program is empty.")
        cfg = Config.from_dict(data.get("config", {}))
        sim = SIMULATORS[mode](program, cfg).run()
        baseline = sim if mode == "inorder" else InOrderSim(program, cfg).run()
    except (ParseError, ConfigError, ValueError, RuntimeError) as e:
        return jsonify({"error": str(e)}), 400

    metrics = sim.metrics()
    metrics["baseline_cycles"] = baseline.total_cycles
    metrics["speedup"] = round(baseline.total_cycles / sim.total_cycles, 2)

    return jsonify({
        "mode": mode,
        "summary": cfg.summary(),
        "config": cfg.to_dict(),
        # one row per instruction run (a loop body appears once per iteration),
        # in the order they were fetched, including wrong-path ones that were flushed
        "program": [{"text": i.text, "op": i.op, "pc": i.pc} for i in sim.trace],
        "static_count": len(program),
        "timing": [asdict(t) for t in sim.timing],
        "history": sim.history,
        "metrics": metrics,
    })


@app.post("/api/compare")
def compare():
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object."}), 400
    try:
        program = parse_program(data.get("source", ""))
        if not program:
            raise ValueError("The program is empty.")
        cfg = Config.from_dict(data.get("config", {}))
        all_programs = {
            p.stem: parse_program(p.read_text())
            for p in sorted(PROGRAMS_DIR.glob("*.s"))
        }
        return jsonify({
            "by_width": compare_widths(program, cfg),
            "by_program": compare_programs(all_programs, cfg),
        })
    except (ParseError, ConfigError, ValueError, RuntimeError) as e:
        return jsonify({"error": str(e)}), 400


if __name__ == "__main__":
    app.run(debug=True, port=5000)