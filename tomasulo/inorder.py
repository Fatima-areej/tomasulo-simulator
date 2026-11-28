from .config import Config, OP_UNIT
from .engine import Timing, compute_metrics
from .isa import Instruction


class InOrderSim:
    """In-order superscalar baseline (no register renaming, no reservation stations).

    Uses the same cycle conventions as TomasuloSim:
      - An instruction issued in cycle c starts executing in cycle c + 1.
      - Execution takes latency[op] cycles (exec_start .. exec_end).
      - Non-store instructions write back on the CDB at exec_end + 1 at the earliest.
      - Instructions commit in program order at write + 1 (or exec_end + 1 for sw).
    """

    def __init__(self, program: list[Instruction], config: Config = None,
                 regs: dict = None, memory: dict = None):
        self.program = program
        self.cfg = config or Config()
        self.regs = dict(regs) if regs else {r: r for r in range(32)}
        self.regs[0] = 0
        self.memory = dict(memory or {})

        self.cycle = 0
        self.next_to_issue = 0
        self.in_flight: list[Instruction] = []
        self.values: dict[int, int] = {}
        self.addresses: dict[int, int] = {}
        self.unit_free_at = {u: [1] * n for u, n in self.cfg.unit_count.items()}
        self.timing = [Timing() for _ in program]
        self.history = []
        self.events = []
        self.stalls = {"raw": 0, "waw": 0, "war": 0, "memory": 0, "unit_busy": 0, "cdb": 0}

    def run(self, max_cycles: int = 10_000):
        while not self.done():
            self.step()
            if self.cycle > max_cycles:
                raise RuntimeError("simulation did not finish, possibly a deadlock")
        return self

    def done(self) -> bool:
        return self.next_to_issue == len(self.program) and not self.in_flight

    def step(self):
        self.cycle += 1
        self.events = []
        self.stall_causes = set()
        self.commit()
        self.write_result()
        self.issue()
        for cause in ("raw", "waw", "war", "memory", "unit_busy", "cdb"):
            if cause in self.stall_causes:
                self.stalls[cause] += 1
                break
        self.history.append(self.snapshot())

    def _hazard_for(self, instr: Instruction) -> str | None:
        # Pending writes from older instructions that have not written back yet
        pending_writes = {
            older.rd for older in self.in_flight
            if older.rd not in (None, 0) and self.timing[older.index].write is None
        }
        for src in instr.sources:
            if src != 0 and src in pending_writes:
                return "raw"

        if instr.rd not in (None, 0):
            if instr.rd in pending_writes:
                return "waw"
            for older in self.in_flight:
                t = self.timing[older.index]
                if instr.rd in older.sources and (t.exec_start is None or t.exec_start > self.cycle):
                    return "war"

        if instr.op == "lw":
            if any(older.op == "sw" for older in self.in_flight):
                return "memory"
        elif instr.op == "sw":
            if any(older.op in ("lw", "sw") for older in self.in_flight):
                return "memory"

        return None

    def issue(self):
        for _ in range(self.cfg.issue_width):
            if self.next_to_issue == len(self.program):
                return
            instr = self.program[self.next_to_issue]

            hazard = self._hazard_for(instr)
            if hazard is not None:
                self.stall_causes.add(hazard)
                self.events.append(f"In-order stall ({hazard.upper()}): {instr}")
                return

            unit = OP_UNIT[instr.op]
            exec_cycle = self.cycle + 1
            free = [i for i, f in enumerate(self.unit_free_at[unit]) if f <= exec_cycle]
            if not free:
                self.stall_causes.add("unit_busy")
                self.events.append(f"In-order stall (unit busy): {instr}")
                return

            lat = self.cfg.latency[instr.op]
            self.unit_free_at[unit][free[0]] = exec_cycle + (1 if self.cfg.pipelined_units else lat)

            t = self.timing[instr.index]
            t.issue = self.cycle
            t.exec_start = exec_cycle
            t.exec_end = exec_cycle + lat - 1

            self._compute(instr)
            self.in_flight.append(instr)
            self.next_to_issue += 1
            self.events.append(
                f"Issue {instr} -> {unit.upper()} unit {free[0]} (exec {t.exec_start}-{t.exec_end})"
            )

    def _compute(self, instr: Instruction):
        v1 = self.regs[instr.rs1] if instr.rs1 is not None else 0
        v2 = self.regs[instr.rs2] if instr.rs2 is not None else 0
        if instr.op == "add":
            self.values[instr.index] = v1 + v2
        elif instr.op == "sub":
            self.values[instr.index] = v1 - v2
        elif instr.op == "mul":
            self.values[instr.index] = v1 * v2
        elif instr.op == "sw":
            self.addresses[instr.index] = v1 + instr.imm
            self.values[instr.index] = v2
        elif instr.op == "lw":
            addr = v1 + instr.imm
            self.addresses[instr.index] = addr
            self.values[instr.index] = self.memory.get(addr, 0)

    def write_result(self):
        finished = [
            instr for instr in self.in_flight
            if instr.op != "sw"
            and self.timing[instr.index].write is None
            and self.timing[instr.index].exec_end < self.cycle
        ]
        for instr in finished[:self.cfg.cdb_count]:
            self.timing[instr.index].write = self.cycle
            if instr.rd not in (None, 0):
                self.regs[instr.rd] = self.values[instr.index]
                self.events.append(f"CDB: {instr} writes x{instr.rd} = {self.values[instr.index]}")
            else:
                self.events.append(f"CDB: {instr} writes -")
        for instr in finished[self.cfg.cdb_count:]:
            self.stall_causes.add("cdb")
            self.events.append(f"{instr} waits for CDB")

    def commit(self):
        committed = 0
        while self.in_flight and committed < self.cfg.commit_width:
            head = self.in_flight[0]
            t = self.timing[head.index]
            ready_at = t.exec_end if head.op == "sw" else t.write
            if ready_at is None or ready_at >= self.cycle:
                return
            if head.op == "sw":
                addr = self.addresses[head.index]
                val = self.values[head.index]
                self.memory[addr] = val
                self.events.append(f"Commit {head}: mem[{addr}] = {val}")
            else:
                self.events.append(f"Commit {head}")
            t.commit = self.cycle
            self.in_flight.pop(0)
            committed += 1

    def snapshot(self) -> dict:
        return {
            "cycle": self.cycle,
            "events": list(self.events),
            "rs": {u: [None] * n for u, n in self.cfg.rs_count.items()},
            "rob": [],
            "reg_status": {},
            "regs": dict(self.regs),
            "memory": dict(self.memory),
        }

    @property
    def total_cycles(self) -> int:
        return max(t.commit for t in self.timing)

    @property
    def ipc(self) -> float:
        return len(self.program) / self.total_cycles

    def metrics(self) -> dict:
        return compute_metrics(self)
