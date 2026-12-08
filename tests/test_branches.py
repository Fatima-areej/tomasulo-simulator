"""Branches, speculation and Tomasulo without a reorder buffer."""
from pathlib import Path

import pytest

from tomasulo.config import Config
from tomasulo.engine import NoROBSim, TomasuloSim
from tomasulo.inorder import InOrderSim
from tomasulo.isa import alu, parse_file, parse_program

PROGRAMS = sorted((Path(__file__).resolve().parent.parent / "programs").glob("*.s"))
ALL_SIMS = (InOrderSim, NoROBSim, TomasuloSim)

LOOP = """addi x1, x0, 0
addi x2, x0, 4
loop:
add  x1, x1, x2
addi x2, x2, -1
bne  x2, x0, loop
sw   x1, 0(x0)"""

SKIP = """addi x1, x0, 3
beq  x1, x1, skip
addi x5, x0, 99
skip:
add  x6, x1, x1"""


def test_parse_labels_branches_and_immediates():
    prog = parse_program(LOOP)
    assert len(prog) == 6
    bne = prog[4]
    assert bne.is_branch and bne.target == 2 and bne.label == "loop" and bne.rd is None
    assert not bne.uses_cdb
    assert prog[3].op == "addi" and prog[3].imm == -1 and prog[3].sources == [2]


def test_label_on_same_line_and_at_end():
    prog = parse_program("start: addi x1, x0, 1\nbeq x0, x0, end\nadd x2, x2, x2\nend:")
    assert prog[0].op == "addi"
    assert prog[1].target == 3            # past the last instruction: exit


@pytest.mark.parametrize("op,a,b,expected", [
    ("div", 7, 2, 3), ("div", -7, 2, -3), ("div", 5, 0, -1),
    ("and", 6, 3, 2), ("or", 6, 3, 7), ("xor", 6, 3, 5), ("slt", 2, 3, 1), ("slt", 3, 2, 0),
])
def test_alu_semantics(op, a, b, expected):
    assert alu(op, a, b) == expected


@pytest.mark.parametrize("cls", ALL_SIMS)
def test_loop_gives_correct_result(cls):
    sim = cls(parse_program(LOOP), Config()).run()
    assert sim.regs[1] == 10 and sim.regs[2] == 0 and sim.memory == {0: 10}
    assert sim.committed == 2 + 4 * 3 + 1            # every iteration counts
    assert sim.metrics()["branches"]["branches"] == 4


@pytest.mark.parametrize("path", PROGRAMS, ids=lambda p: p.stem)
@pytest.mark.parametrize("predictor", ["2bit", "taken", "not_taken"])
def test_all_three_machines_agree(path, predictor):
    prog = parse_file(str(path))
    cfg = Config(branch_predictor=predictor)
    sims = [cls(prog, cfg).run() for cls in ALL_SIMS]
    for s in sims[1:]:
        assert s.regs == sims[0].regs, f"{type(s).__name__} registers differ"
        assert s.memory == sims[0].memory, f"{type(s).__name__} memory differs"
        assert s.committed == sims[0].committed


def test_mispredicted_branch_flushes_wrong_path():
    # predict not taken: the wrong-path addi x5 is issued, then thrown away
    sim = TomasuloSim(parse_program(SKIP), Config(branch_predictor="not_taken")).run()
    texts = [i.text for i in sim.trace]
    assert "addi x5, x0, 99" in texts
    wrong = sim.timing[texts.index("addi x5, x0, 99")]
    branch = sim.timing[1]
    assert wrong.squashed == branch.commit and wrong.commit is None
    assert sim.regs[5] == 5                  # never committed
    assert sim.regs[6] == 6
    assert sim.branch_stats == {"branches": 1, "mispredicted": 1, "flushed": 2}


def test_correct_prediction_does_not_flush():
    sim = TomasuloSim(parse_program(SKIP), Config(branch_predictor="taken")).run()
    assert all(t.squashed is None for t in sim.timing)
    assert [i.text for i in sim.trace] == ["addi x1, x0, 3", "beq  x1, x1, skip", "add  x6, x1, x1"]
    assert sim.branch_stats["mispredicted"] == 0


def test_flushed_store_never_reaches_memory():
    src = "addi x1, x0, 1\nbeq x1, x1, done\nsw x1, 0(x0)\ndone:"
    sim = TomasuloSim(parse_program(src), Config(branch_predictor="not_taken")).run()
    assert sim.memory == {}
    assert sim.branch_stats["flushed"] == 1


def test_two_bit_predictor_learns_the_loop():
    prog = parse_program(LOOP)
    sim = TomasuloSim(prog, Config(branch_predictor="2bit")).run()
    # starts weakly not taken: wrong on the first iteration, then wrong once more on the exit
    assert sim.branch_stats["mispredicted"] == 2
    assert sim.bht[4] < 3


def test_no_rob_stops_issue_at_branches():
    sim = NoROBSim(parse_program(SKIP), Config()).run()
    branch, after = sim.timing[1], sim.timing[2]
    assert after.issue > branch.exec_end          # nothing issues past an unresolved branch
    assert all(t.squashed is None for t in sim.timing)
    assert sim.stalls["branch"] > 0


def test_no_rob_finishes_out_of_order():
    # Without a ROB the add is done (written to the register file) before the older mul
    sim = NoROBSim(parse_program("mul x1, x2, x3\nadd x4, x5, x6"), Config(issue_width=1)).run()
    mul, add = sim.timing
    assert add.commit < mul.commit
    assert add.commit == add.write                # no separate commit stage


def test_no_rob_keeps_the_newest_write_on_waw():
    # The slow mul finishes last, but the add is newer, so x1 must end up as the add's result
    sim = NoROBSim(parse_program("mul x1, x2, x3\nadd x1, x4, x5"), Config()).run()
    assert sim.regs[1] == 9


def test_no_rob_load_waits_for_store_to_write_memory():
    src = "add x5, x1, x2\nsw x5, 0(x10)\nlw x6, 0(x10)"
    sim = NoROBSim(parse_program(src), Config()).run()
    sw, lw = sim.timing[1], sim.timing[2]
    assert lw.exec_start > sw.exec_end
    assert sim.regs[6] == 3


def test_infinite_loop_reports_an_error():
    with pytest.raises(RuntimeError, match="infinite loop"):
        TomasuloSim(parse_program("loop:\nbeq x0, x0, loop"), Config()).run(max_cycles=200)
