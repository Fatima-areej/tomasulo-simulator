from pathlib import Path

from tomasulo.config import Config
from tomasulo.engine import TomasuloSim
from tomasulo.inorder import InOrderSim
from tomasulo.isa import parse_file, parse_program


def run_inorder(src, **cfg):
    return InOrderSim(parse_program(src), Config.from_dict(cfg)).run()


def stages(t):
    return (t.issue, t.exec_start, t.exec_end, t.write, t.commit)


def test_inorder_single_add():
    sim = run_inorder("add x1, x2, x3")
    assert stages(sim.timing[0]) == (1, 2, 2, 3, 4)
    assert sim.regs[1] == 5 and sim.total_cycles == 4


def test_inorder_raw_blocks_later_independent_instruction():
    # mul writes x1 in cycle 6; add x4 waits until cycle 6, and sub x6 is blocked behind it
    sim = run_inorder("mul x1, x2, x3\nadd x4, x1, x5\nsub x6, x7, x8", issue_width=2)
    mul, add, sub = sim.timing
    assert mul.issue == 1 and mul.write == 6
    assert add.issue == 6 and sub.issue == 6
    assert sim.stalls["raw"] > 0


def test_inorder_waw_stalls_until_older_writes():
    sim = run_inorder("mul x1, x2, x3\nadd x1, x4, x5", issue_width=2)
    mul, add = sim.timing
    assert add.issue == mul.write
    assert sim.stalls["waw"] > 0
    assert sim.regs[1] == 9


def test_inorder_memory_ordering():
    sim = run_inorder("add x5, x1, x2\nsw x5, 0(x10)\nlw x6, 0(x10)")
    sw, lw = sim.timing[1], sim.timing[2]
    assert lw.issue >= sw.commit
    assert sim.regs[6] == 3
    assert sim.memory == {10: 3}


def test_inorder_matches_tomasulo_state_on_all_programs():
    programs_dir = Path(__file__).resolve().parent.parent / "programs"
    for path in sorted(programs_dir.glob("*.s")):
        prog = parse_file(str(path))
        cfg = Config()
        tom = TomasuloSim(prog, cfg).run()
        ino = InOrderSim(prog, cfg).run()
        assert ino.regs == tom.regs, f"register mismatch on {path.name}"
        assert ino.memory == tom.memory, f"memory mismatch on {path.name}"


def test_inorder_waits_for_branches():
    sim = run_inorder("addi x1, x0, 3\nbeq x1, x1, skip\naddi x5, x0, 99\nskip:\nadd x6, x1, x1")
    assert [i.text for i in sim.trace][-1] == "add x6, x1, x1"
    assert sim.timing[2].issue > sim.timing[1].exec_end
    assert sim.regs[5] == 5 and sim.stalls["branch"] > 0


def test_tomasulo_beats_inorder_on_mixed():
    programs_dir = Path(__file__).resolve().parent.parent / "programs"
    prog = parse_file(str(programs_dir / "mixed.s"))
    cfg = Config()
    tom = TomasuloSim(prog, cfg).run()
    ino = InOrderSim(prog, cfg).run()
    assert tom.total_cycles < ino.total_cycles


def test_tomasulo_never_slower_than_inorder_on_straight_line_programs():
    # With branches a misprediction can cost more than it saves (see branch.s)
    programs_dir = Path(__file__).resolve().parent.parent / "programs"
    for path in sorted(programs_dir.glob("*.s")):
        prog = parse_file(str(path))
        if any(i.is_branch for i in prog):
            continue
        cfg = Config()
        tom = TomasuloSim(prog, cfg).run()
        ino = InOrderSim(prog, cfg).run()
        assert tom.total_cycles <= ino.total_cycles, f"slower on {path.name}"
