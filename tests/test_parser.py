import pytest
from tomasulo.isa import parse_program, ParseError

def test_r_type():
    [i] = parse_program("add x1, x2, x3")
    assert (i.op, i.rd, i.rs1, i.rs2) == ("add", 1, 2, 3)

def test_store_has_no_destination():
    [i] = parse_program("sw x5, 8(x2)")
    assert i.rd is None and i.rs1 == 2 and i.rs2 == 5 and i.imm == 8
    assert sorted(i.sources) == [2, 5]

def test_comments_and_blank_lines_ignored():
    prog = parse_program("# header\n\nadd x1, x2, x3  # note\n\nlw x4, -4(x1)")
    assert [i.index for i in prog] == [0, 1]
    assert prog[1].imm == -4

@pytest.mark.parametrize("bad", ["add x1, x2", "mul x40, x1, x2", "mod x1, x2, x3", "lw x1, x2",
                                 "beq x1, x2, nowhere", "a: add x1, x2, x3\na: sub x1, x2, x3"])
def test_bad_input_raises(bad):
    with pytest.raises(ParseError):
        parse_program(bad)