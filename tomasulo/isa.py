import re
import sys
from dataclasses import dataclass
from typing import Optional

R_TYPE = {"add", "sub", "mul"}      # op rd, rs1, rs2
MEM_TYPE = {"lw", "sw"}             # lw rd, imm(rs1)  and  sw rs2, imm(rs1)

class ParseError(Exception):
    def __init__(self, line_no: int, line: str, msg: str):
        super().__init__(f"Line {line_no}: {msg}\n    {line}")


@dataclass(frozen=True)
class Instruction:
    index: int               # position in the program
    op: str                  # "add", "sub", "mul", "lw", "sw"
    rd: Optional[int]        # destination register (None for sw)
    rs1: Optional[int]       # first source (base register for lw and sw)
    rs2: Optional[int]       # second source (data register for sw)
    imm: int                 # offset for lw and sw, 0 otherwise
    text: str                # original text, for display in tables

    @property
    def sources(self) -> list[int]:
        """Registers this instruction reads."""
        return [r for r in (self.rs1, self.rs2) if r is not None]

    def __str__(self) -> str:
        return self.text


def parse_register(token: str, line_no: int, line: str) -> int:
    m = re.fullmatch(r"x(\d+)", token)
    if not m or not 0 <= int(m.group(1)) <= 31:
        raise ParseError(line_no, line, f"bad register '{token}' (expected x0-x31)")
    return int(m.group(1))


def parse_line(index: int, line_no: int, line: str) -> Instruction:
    parts = line.replace(",", " ").split()
    op, args = parts[0].lower(), parts[1:]

    if op in R_TYPE:
        if len(args) != 3:
            raise ParseError(line_no, line, f"'{op}' needs 3 registers")
        rd, rs1, rs2 = (parse_register(a, line_no, line) for a in args)
        return Instruction(index, op, rd, rs1, rs2, 0, line)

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
        else:  # sw: reg is the value to store
            return Instruction(index, op, None, base, reg, imm, line)

    raise ParseError(line_no, line, f"unknown instruction '{op}'")


def parse_program(source: str) -> list[Instruction]:
    program = []
    for line_no, raw in enumerate(source.splitlines(), start=1):
        line = raw.split("#")[0].strip()        # drop comments and blank lines
        if line:
            program.append(parse_line(len(program), line_no, line))
    return program


def parse_file(path: str) -> list[Instruction]:
    with open(path) as f:
        return parse_program(f.read())


if __name__ == "__main__":
    for instr in parse_file(sys.argv[1]):
        print(f"{instr.index:>2}: {instr.op:<4} rd={instr.rd} rs1={instr.rs1} "
              f"rs2={instr.rs2} imm={instr.imm}   sources={instr.sources}")