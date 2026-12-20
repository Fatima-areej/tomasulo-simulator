from tomasulo.compare import compare_programs, compare_widths
from tomasulo.config import Config
from tomasulo.isa import parse_program
from tomasulo.server import app


def test_compare_widths_returns_1_2_4():
    prog = parse_program("add x1, x2, x3\nsub x4, x5, x6\nadd x7, x8, x9\nsub x10, x11, x12")
    cfg = Config(cdb_count=4, unit_count={"alu": 4, "mul": 1, "mem": 1})
    rows = compare_widths(prog, cfg)
    assert [r["width"] for r in rows] == [1, 2, 4]
    assert rows[2]["tomasulo"]["cycles"] < rows[0]["tomasulo"]["cycles"]


def test_compare_programs_returns_metrics_and_speedup():
    progs = {
        "ind": parse_program("add x1, x2, x3\nsub x4, x5, x6"),
        "mix": parse_program("mul x1, x2, x3\nadd x4, x1, x5\nsub x6, x7, x8"),
    }
    rows = compare_programs(progs, Config())
    assert [r["name"] for r in rows] == ["ind", "mix"]
    assert rows[1]["speedup"] > 1.0
    assert "norob" in rows[1] and rows[1]["norob_speedup"] > 1.0


def test_api_compare_endpoint():
    client = app.test_client()
    res = client.post("/api/compare", json={"source": "mul x1, x2, x3\nadd x4, x1, x5\nsub x6, x7, x8"})
    assert res.status_code == 200
    data = res.get_json()
    assert [r["width"] for r in data["by_width"]] == [1, 2, 4]
    assert len(data["by_program"]) >= 7


def test_api_simulate_norob_and_trace():
    client = app.test_client()
    src = "addi x1, x0, 3\nbeq x1, x1, skip\naddi x5, x0, 99\nskip:\nadd x6, x1, x1"
    for mode in ("tomasulo", "norob", "inorder"):
        res = client.post("/api/simulate", json={"source": src, "mode": mode,
                                                 "config": {"branch_predictor": "not_taken"}})
        assert res.status_code == 200, res.get_json()
        data = res.get_json()
        assert len(data["program"]) == len(data["timing"])
        assert data["metrics"]["branches"]["branches"] == 1
    flushed = [t for t in data["timing"] if t["squashed"] is not None]
    assert flushed == []                            # in-order never guesses


def test_api_simulate_reports_infinite_loop():
    client = app.test_client()
    res = client.post("/api/simulate", json={"source": "loop:\nbeq x0, x0, loop"})
    assert res.status_code == 400 and "infinite loop" in res.get_json()["error"]


def test_compare_scaled_grows_the_whole_machine():
    from tomasulo.compare import compare_scaled
    prog = parse_program("\n".join(f"add x{i}, x1, x2" for i in range(3, 11)))
    rows = compare_scaled(prog, Config())
    assert [r["width"] for r in rows] == [1, 2, 4]
    ipcs = [r["tomasulo"]["ipc"] for r in rows]
    assert ipcs[0] < ipcs[1] < ipcs[2]
