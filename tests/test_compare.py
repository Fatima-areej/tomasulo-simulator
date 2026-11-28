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


def test_api_compare_endpoint():
    client = app.test_client()
    res = client.post("/api/compare", json={"source": "mul x1, x2, x3\nadd x4, x1, x5\nsub x6, x7, x8"})
    assert res.status_code == 200
    data = res.get_json()
    assert [r["width"] for r in data["by_width"]] == [1, 2, 4]
    assert len(data["by_program"]) >= 5
