"""Engine checks against small programs traced by hand.

Default timing: an instruction issued in cycle c executes from c+1 at the earliest
(its operands must arrive in an earlier cycle), writes on the CDB the cycle after
execution ends, and commits the cycle after that. Registers start as x5 = 5 and so on.
"""
from tomasulo.config import Config
from tomasulo.engine import TomasuloSim
from tomasulo.isa import parse_program


def run(src, **cfg):
    return TomasuloSim(parse_program(src), Config.from_dict(cfg)).run()


def stages(t):
    return (t.issue, t.exec_start, t.exec_end, t.write, t.commit)


def test_single_add_timing():
    sim = run("add x1, x2, x3")
    assert stages(sim.timing[0]) == (1, 2, 2, 3, 4)
    assert sim.regs[1] == 5 and sim.total_cycles == 4


def test_raw_dependency_waits_for_cdb():
    sim = run("add x1, x2, x3\nadd x4, x1, x5", issue_width=1)
    # x1 is broadcast in cycle 3, so the dependent add can start in cycle 4
    assert stages(sim.timing[1]) == (2, 4, 4, 5, 6)
    assert sim.regs[4] == 10


def test_out_of_order_execute_in_order_commit():
    sim = run("mul x1, x2, x3\nadd x4, x5, x6", issue_width=1, commit_width=1)
    mul, add = sim.timing
    assert add.write < mul.write           # the add finishes first...
    assert add.commit > mul.commit         # ...but commits after the mul


def test_renaming_handles_waw_and_war():
    # mixed.s: mul and the last add both write x1, the first add reads the mul's x1
    sim = run("mul x1, x2, x3\nadd x4, x1, x5\nsub x6, x7, x8\nadd x1, x9, x10")
    assert sim.regs[4] == 2 * 3 + 5        # read the mul's value, not the later x1
    assert sim.regs[1] == 9 + 10           # the youngest write wins
    assert sim.reg_status == {}


def test_one_cdb_serialises_writes_oldest_first():
    sim = run("add x1, x2, x3\nadd x4, x5, x6", cdb_count=1)
    assert [t.exec_start for t in sim.timing] == [2, 2]
    assert [t.write for t in sim.timing] == [3, 4]
    assert sim.stalls["cdb"] == 1


def test_busy_unit_is_a_structural_stall():
    sim = run("add x1, x2, x3\nadd x4, x5, x6", unit_count={"alu": 1})
    assert [t.exec_start for t in sim.timing] == [2, 3]
    assert sim.stalls["unit_busy"] == 1


def test_writes_to_x0_are_ignored():
    sim = run("add x0, x2, x3\nadd x1, x0, x0")
    assert sim.regs[0] == 0 and sim.regs[1] == 0


def test_store_to_load_forwarding():
    sim = run("add x5, x1, x2\nsw x5, 0(x10)\nlw x6, 0(x10)\nlw x7, 4(x10)")
    assert sim.regs[6] == 3                # forwarded from the store
    assert sim.regs[7] == 0                # different address, so it reads memory
    assert sim.memory == {10: 3}


def test_load_waits_for_matching_store_data():
    sim = run("mul x5, x1, x2\nsw x5, 0(x10)\nlw x6, 0(x10)")
    sw, lw = sim.timing[1], sim.timing[2]
    assert lw.exec_start > sw.exec_start   # cannot forward data that doesn't exist yet
    assert sim.regs[6] == 2


def test_store_address_does_not_wait_for_store_data():
    # the store's data comes from a slow mul, but its address (x10) is known at once,
    # so a load from a different address need not wait for the store
    sim = run("mul x4, x2, x3\nsw x4, 0(x10)\nlw x11, 4(x2)")
    sw, lw = sim.timing[1], sim.timing[2]
    assert lw.exec_start < sw.exec_start
    assert sim.regs[11] == 0 and sim.memory == {10: 6}


def test_small_rob_stalls_but_stays_correct():
    src = "add x1, x2, x3\nadd x4, x5, x6\nadd x7, x8, x9"
    sim = run(src, rob_size=1)
    assert sim.stalls["rob_full"] > 0
    assert (sim.regs[1], sim.regs[4], sim.regs[7]) == (5, 11, 17)
    assert sim.total_cycles > run(src).total_cycles


def test_rs_full_stall():
    sim = run("mul x1, x2, x3\nmul x4, x5, x6\nmul x7, x8, x9", rs_count={"mul": 1}, issue_width=4)
    assert sim.stalls["rs_full"] > 0
    assert sim.regs[7] == 72


def test_each_stall_cycle_counted_once():
    sim = run("mul x1, x2, x3\nadd x4, x1, x5\nadd x6, x4, x7")
    assert sim.stalls["raw"] > 0
    assert sum(sim.stalls.values()) <= sim.total_cycles


def test_metrics_include_unit_and_cdb_utilization():
    sim = run("add x1, x2, x3\nmul x4, x5, x6")
    m = sim.metrics()
    assert m["cycles"] == sim.total_cycles
    assert m["instructions"] == 2
    assert m["cdb_utilization"] == round(2 / (sim.total_cycles * 1), 2)
    assert m["unit_utilization"]["alu"] == round(1 / (sim.total_cycles * 2), 2)
    assert m["unit_utilization"]["mul"] == round(4 / (sim.total_cycles * 1), 2)
    assert m["unit_utilization"]["mem"] == 0.0
