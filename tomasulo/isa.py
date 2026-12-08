import re
import sys
from dataclasses import dataclass
from typing import Optional

R_TYPE = {"add", "sub", "mul", "div", "and", "or", "xor", "slt"}   # op rd, rs1, rs2
I_TYPE = {"addi"}                                                  # op rd, rs1, imm
MEM_TYPE = {"lw", "sw"}                 # lw rd, imm(rs1)  and  sw rs2, imm(rs1)
BRANCH_TYPE = {"beq", "bne", "blt"}     # op rs1, rs2, label

ALL_OPS = R_TYPE | I_TYPE | MEM_TYPE | BRANCH_TYPE
LABEL_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class ParseError(Exception):
    def __init__(self, line_no: int, line: str, msg: str):
        super().__init__(f"Line {line_no}: {msg}\n    {line}")


@dataclass(frozen=True)
class Instruction:
    index: int               # position in the program (its "PC")
    op: str
    rd: Optional[int]        # destination register (None for sw and branches)
    rs1: Optional[int]       # first source (base register for lw and sw)
    rs2: Optional[int]       # second source (data register for sw)
    imm: int                 # offset for lw/sw, immediate for addi, 0 otherwise
    text: str                # original text, for display in tables
    target: Optional[int] = None   # branch target (an instruction index), for branches
    label: Optional[str] = None    # the label name the branch jumps to

    @property
    def sources(self) -> list[int]:
        """Registers this instruction reads."""
        return [r for r in (self.rs1, self.rs2) if r is not None]

    @property
    def is_branch(self) -> bool:
        return self.op in BRANCH_TYPE

    @property
    def uses_cdb(self) -> bool:
        """Stores and branches produce no register value, so they never use the CDB."""
        return self.op != "sw" and not self.is_branch

    def __str__(self) -> str:
        return self.text


def alu(op: str, a: int, b: int, imm: int = 0) -> int:
    """The value an arithmetic instruction produces (RISC-V semantics)."""
    if op == "add":
        return a + b
    if op == "addi":
        return a + imm
    if op == "sub":
        return a - b
    if op == "mul":
        return a * b
    if op == "div":
        if b == 0:
            return -1                          # RISC-V: division by zero gives -1
        q = abs(a) // abs(b)                   # rounds toward zero
        return q if (a < 0) == (b < 0) else -q
    if op == "and":
        return a & b
    if op == "or":
        return a | b
    if op == "xor":
        return a ^ b
    if op == "slt":
        return 1 if a < b else 0
    raise ValueError(f"not an arithmetic instruction: {op}")


def branch_taken(op: str, a: int, b: int) -> bool:
    if op == "beq":
        return a == b
    if op == "bne":
        return a != b
    if op == "blt":
        return a < b
    raise ValueError(f"not a branch: {op}")


def parse_register(token: str, line_no: int, line: str) -> int:
    m = re.fullmatch(r"x(\d+)", token)
    if not m or not 0 <= int(m.group(1)) <= 31:
        raise ParseError(line_no, line, f"bad register '{token}' (expected x0-x31)")
    return int(m.group(1))


def parse_int(token: str, line_no: int, line: str) -> int:
    try:
        return int(token, 0)
    except ValueError:
        raise ParseError(line_no, line, f"bad number '{token}'") from None


def parse_line(index: int, line_no: int, line: str, labels: dict[str, int]) -> Instruction:
    parts = line.replace(",", " ").split()
    op, args = parts[0].lower(), parts[1:]

    if op in R_TYPE:
        if len(args) != 3:
            raise ParseError(line_no, line, f"'{op}' needs 3 registers")
        rd, rs1, rs2 = (parse_register(a, line_no, line) for a in args)
        return Instruction(index, op, rd, rs1, rs2, 0, line)

    if op in I_TYPE:
        if len(args) != 3:
            raise ParseError(line_no, line, f"'{op}' needs 'rd, rs1, number'")
        rd, rs1 = (parse_register(a, line_no, line) for a in args[:2])
        return Instruction(index, op, rd, rs1, None, parse_int(args[2], line_no, line), line)

    if op in MEM_TYPE:
        if len(args) != 2:
            raise ParseError(line_no, line, f"'{op}' needs 'reg, offset(reg)'")
        m = re.fullmatch(r"(-?\d+)\((x\d+)\)", args[1])
        if not m:
            raise ParseError(line_no, line, f"bad memory operand '{args[1]}'")
        imm = int(m.group(1))
        base = parse_register(m.group(2), line_no, line)
        reg = parse_register(args[0], line_no, line)
        if op == "lw":
            return Instruction(index, op, reg, base, None, imm, line)
        return Instruction(index, op, None, base, reg, imm, line)   # sw: reg is the value to store

    if op in BRANCH_TYPE:
        if len(args) != 3:
            raise ParseError(line_no, line, f"'{op}' needs 'rs1, rs2, label'")
        rs1, rs2 = (parse_register(a, line_no, line) for a in args[:2])
        if args[2] not in labels:
            raise ParseError(line_no, line, f"unknown label '{args[2]}'")
        return Instruction(index, op, None, rs1, rs2, 0, line, target=labels[args[2]], label=args[2])

    raise ParseError(line_no, line, f"unknown instruction '{op}'")


def split_labels(line: str, line_no: int) -> tuple[list[str], str]:
    """'loop: add x1, x2, x3' -> (['loop'], 'add x1, x2, x3')."""
    found = []
    while ":" in line:
        name, rest = line.split(":", 1)
        name = name.strip()
        if not LABEL_RE.fullmatch(name):
            raise ParseError(line_no, line, f"bad label '{name}'")
        found.append(name)
        line = rest.strip()
    return found, line


def parse_program(source: str) -> list[Instruction]:
    # Pass 1: find where every label points, so branches can jump forward.
    lines, labels = [], {}
    for line_no, raw in enumerate(source.splitlines(), start=1):
        line = raw.split("#")[0].strip()        # drop comments and blank lines
        if not line:
            continue
        names, line = split_labels(line, line_no)
        for name in names:
            if name in labels:
                raise ParseError(line_no, raw.strip(), f"label '{name}' is defined twice")
            labels[name] = len(lines)           # a label at the very end means "exit"
        if line:
            lines.append((line_no, line))
    # Pass 2: parse the instructions.
    return [parse_line(i, line_no, line, labels) for i, (line_no, line) in enumerate(lines)]


def parse_file(path: str) -> list[Instruction]:
    with open(path) as f:
        return parse_program(f.read())


if __name__ == "__main__":
    for instr in parse_file(sys.argv[1]):
        print(f"{instr.index:>2}: {instr.op:<4} rd={instr.rd} rs1={instr.rs1} "
              f"rs2={instr.rs2} imm={instr.imm} target={instr.target}   sources={instr.sources}")
