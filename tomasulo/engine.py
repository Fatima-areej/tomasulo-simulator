from dataclasses import dataclass
from typing import Optional

from .config import Config, OP_UNIT
from .isa import Instruction, alu, branch_taken


# Hardware structures

@dataclass
class Timing:
    """When each stage happened for one instruction (the cycle table row)."""
    issue: Optional[int] = None
    exec_start: Optional[int] = None
    exec_end: Optional[int] = None
    write: Optional[int] = None
    commit: Optional[int] = None        # without a ROB: the cycle the instruction completed
    squashed: Optional[int] = None      # cycle it was thrown away (wrong path after a mispredicted branch)


@dataclass(eq=False)
class DynInstr:
    """One run of a program instruction. In a loop the same instruction runs many times,
    so the engine works with these. `index` is the order instructions were fetched in;
    everything else (op, registers, text, ...) comes from the program instruction."""
    index: int
    static: Instruction

    @property
    def pc(self) -> int:
        return self.static.index

    def __getattr__(self, name):
        if name == "static":
            raise AttributeError(name)
        return getattr(self.static, name)

    def __str__(self) -> str:
        return self.static.text


@dataclass(eq=False)
class ROBEntry:
    instr: DynInstr
    dest: Optional[int]                 # register written at commit (None for sw, branches and x0)
    tag: str = ""                       # the name others wait for: ROB3 (or the station name without a ROB)
    slot: int = 0                       # position in the circular ROB
    value: Optional[int] = None         # result (or the data to store, for sw)
    address: Optional[int] = None       # memory address, for lw and sw
    ready_cycle: Optional[int] = None   # cycle the result became ready
    predicted_taken: Optional[bool] = None   # branches: the guess made at issue
    taken: Optional[bool] = None             # branches: the real outcome, once executed

    @property
    def mispredicted(self) -> bool:
        return self.taken is not None and self.taken != self.predicted_taken


@dataclass(eq=False)
class RSEntry:
    instr: DynInstr
    rob: ROBEntry                # the ROB entry this instruction will fill
    vj: Optional[int] = None     # operand values, once known
    vk: Optional[int] = None
    qj: Optional[ROBEntry] = None   # otherwise the ROB entry that will produce them
    qk: Optional[ROBEntry] = None
    ready_since: Optional[int] = None   # cycle the last operand arrived
    j_ready_since: Optional[int] = None # cycle the first operand (base register for lw and sw) arrived
    result: Optional[int] = None
    written: bool = False

    @property
    def operands_ready(self) -> bool:
        return self.qj is None and self.qk is None


# The simulator

# README rule 12: each stall cycle is charged to one cause, checked in this order
STALL_PRIORITY = ("rob_full", "rs_full", "branch", "raw", "memory", "unit_busy", "cdb")


class TomasuloSim:
    """Tomasulo's algorithm with a reorder buffer: speculative, in-order commit."""
    use_rob = True

    def __init__(self, program: list[Instruction], config: Config = None,
                 regs: dict = None, memory: dict = None):
        self.program = program
        self.cfg = config or Config()
        self.regs = dict(regs) if regs else {r: r for r in range(32)}   # x5 starts as 5, and so on
        self.regs[0] = 0
        self.memory = dict(memory or {})

        self.cycle = 0
        self.pc = 0                                         # next program instruction to fetch
        self.trace: list[DynInstr] = []                     # every instruction fetched, wrong-path ones too
        self.rob: list[ROBEntry] = []                       # in flight, oldest first
        self.rob_tail = 0                                   # ROB slot the next instruction gets
        self.rs = {u: [None] * n for u, n in self.cfg.rs_count.items()}
        self.unit_free_at = {u: [1] * n for u, n in self.cfg.unit_count.items()}
        self.reg_status: dict[int, ROBEntry] = {}           # register mapped to the entry that will write it
        self.timing: list[Timing] = []                      # one row per entry in self.trace
        self.history = []                                   # one snapshot per cycle
        self.events = []                                    # what happened this cycle
        self.stalls = {cause: 0 for cause in STALL_PRIORITY}
        self.fetch_blocked_until = 0                        # after a branch, fetch restarts from this cycle
        self.waiting_branch: Optional[ROBEntry] = None      # without a ROB: the branch that stops issue
        self.bht: dict[int, int] = {}                       # 2-bit counter per branch (by PC), 0-3
        self.branch_stats = {"branches": 0, "mispredicted": 0, "flushed": 0}

    def run(self, max_cycles: int = 3000):
        while not self.done():
            self.step()
            if self.cycle >= max_cycles:
                raise RuntimeError(f"The program did not finish within {max_cycles} cycles. "
                                   f"Does it have an infinite loop?")
        return self

    def done(self) -> bool:
        return self.pc >= len(self.program) and not self.rob and self.waiting_branch is None

    def step(self):
        """Simulate one clock cycle. The stages run backwards (commit first, issue last)
        so an instruction can't pass through two stages in the same cycle."""
        self.cycle += 1
        self.events = []
        self.committed_now = 0
        self.stall_causes = set()                           # what held something up this cycle
        if self.use_rob:
            self.commit()
        self.write_result()
        self.execute()
        self.issue()
        self.free_finished_stations()
        self.count_stall()
        self.history.append(self.snapshot())

    # Stage 1: issue
    def issue(self):
        for _ in range(self.cfg.issue_width):
            if self.pc >= len(self.program):
                return
            if self.waiting_branch is not None or self.cycle < self.fetch_blocked_until:
                self.stall_causes.add("branch")
                if self.waiting_branch is not None:
                    self.events.append(f"Issue stall: waiting for branch {self.waiting_branch.instr} to resolve")
                return
            static = self.program[self.pc]
            unit = OP_UNIT[static.op]

            # ROB slots freed by commit this cycle only become usable next cycle
            if self.use_rob and len(self.rob) + self.committed_now >= self.cfg.rob_size:
                self.stall_causes.add("rob_full")
                self.events.append(f"Issue stall: ROB full ({static})")
                return
            slots = self.rs[unit]
            if None not in slots:
                self.stall_causes.add("rs_full")
                self.events.append(f"Issue stall: no free {unit.upper()} station ({static})")
                return

            instr = DynInstr(len(self.trace), static)
            self.trace.append(instr)
            self.timing.append(Timing(issue=self.cycle))
            slot = slots.index(None)
            station = f"{unit.upper()}{slot}"

            dest = static.rd if static.rd not in (None, 0) else None
            rob = ROBEntry(instr, dest)
            if self.use_rob:
                rob.slot, rob.tag = self.rob_tail, f"ROB{self.rob_tail}"
                self.rob_tail = (self.rob_tail + 1) % self.cfg.rob_size
            else:
                rob.tag = station                            # the original design tags results by station
            entry = RSEntry(instr, rob, ready_since=self.cycle, j_ready_since=self.cycle)
            entry.vj, entry.qj = self.read_operand(static.rs1)
            entry.vk, entry.qk = self.read_operand(static.rs2)

            slots[slot] = entry
            self.rob.append(rob)
            if dest is not None:
                self.reg_status[dest] = rob                  # register renaming
            self.events.append(f"Issue {instr} -> {station}, {rob.tag}" if self.use_rob
                               else f"Issue {instr} -> {station}")

            # Where to fetch next
            if not static.is_branch:
                self.pc += 1
            elif self.use_rob:
                rob.predicted_taken = self.predict(static)
                self.pc = static.target if rob.predicted_taken else static.index + 1
                self.events.append(f"Predict {instr}: {'taken' if rob.predicted_taken else 'not taken'}, "
                                   f"fetch continues at {self.describe_pc(self.pc)}")
            else:
                self.waiting_branch = rob                    # no speculation: wait for the outcome
                return

    def predict(self, branch: Instruction) -> bool:
        p = self.cfg.branch_predictor
        if p == "taken":
            return True
        if p == "not_taken":
            return False
        return self.bht.get(branch.index, 1) >= 2           # 2-bit counter, starts weakly not taken

    def describe_pc(self, pc: int) -> str:
        return f"'{self.program[pc].text}'" if pc < len(self.program) else "the end of the program"

    def read_operand(self, reg):
        """Return (value, None) if the value is available, else (None, producer)."""
        if reg is None:
            return None, None
        producer = self.reg_status.get(reg)
        if producer is None:
            return self.regs[reg], None                   # value is in the register file
        if producer.ready_cycle is not None:
            return producer.value, None                   # finished, waiting to commit
        return None, producer                             # not computed yet, so wait for its tag

    # Stage 2: execute
    def execute(self):
        # A store's address is computed as soon as its base register is ready,
        # without waiting for the data, so later loads aren't held up needlessly.
        for e in self.rs["mem"]:
            if e is not None and e.instr.op == "sw" and e.rob.address is None \
                    and e.qj is None and e.j_ready_since < self.cycle:
                e.rob.address = e.vj + e.instr.imm
                self.events.append(f"Address of {e.instr} = {e.rob.address}")

        waiting = [e for slots in self.rs.values() for e in slots
                   if e is not None and self.timing[e.instr.index].exec_start is None]
        for e in sorted(waiting, key=lambda e: e.instr.index):     # oldest first
            t = self.timing[e.instr.index]
            if not e.operands_ready or e.ready_since >= self.cycle:
                self.stall_causes.add("raw")
                continue                     # operands not here yet (or arrived this cycle)
            if e.instr.op == "lw" and not self.load_can_go(e):
                self.stall_causes.add("memory")
                continue
            unit = OP_UNIT[e.instr.op]
            free = [i for i, f in enumerate(self.unit_free_at[unit]) if f <= self.cycle]
            if not free:
                self.stall_causes.add("unit_busy")
                continue                     # structural hazard: unit busy
            lat = self.cfg.latency[e.instr.op]
            self.unit_free_at[unit][free[0]] = self.cycle + (1 if self.cfg.pipelined_units else lat)
            t.exec_start, t.exec_end = self.cycle, self.cycle + lat - 1
            self.compute(e)
            self.events.append(f"Execute {e.instr} on {unit.upper()} unit {free[0]} "
                               f"(cycles {t.exec_start}-{t.exec_end})")

    def compute(self, e: RSEntry):
        op = e.instr.op
        if op == "sw":
            e.rob.address = e.vj + e.instr.imm
            e.rob.value = e.vk
        elif op == "lw":
            e.rob.address = e.vj + e.instr.imm
            store = self.youngest_older_store(e)
            if store is not None:
                e.result = store.value
                self.events.append(f"Forward {store.tag} -> {e.instr} (addr {e.rob.address})")
            else:
                e.result = self.memory.get(e.rob.address, 0)
        elif e.instr.is_branch:
            e.rob.taken = branch_taken(op, e.vj, e.vk)
        else:
            e.result = alu(op, e.vj, e.vk if e.vk is not None else 0, e.instr.imm)

    # Memory dependencies
    def older_stores(self, e: RSEntry):
        return [r for r in self.rob
                if r.instr.op == "sw" and r.instr.index < e.instr.index]

    def load_can_go(self, e: RSEntry) -> bool:
        for s in self.older_stores(e):
            if s.address is None:
                self.events.append(f"{e.instr} waits: older store {s.tag} address unknown")
                return False
        store = self.youngest_older_store(e)
        if store is not None and not self.use_rob:
            # no ROB, no store buffer to forward from: wait until the store has written memory
            self.events.append(f"{e.instr} waits: older store {store.tag} to the same address hasn't written memory")
            return False
        if store is not None and store.value is None:       # README rule 7
            self.events.append(f"{e.instr} waits: store {store.tag} data not ready")
            return False
        return True

    def youngest_older_store(self, e: RSEntry):
        addr = e.vj + e.instr.imm
        matches = [s for s in self.older_stores(e) if s.address == addr]
        return matches[-1] if matches else None

    # Stage 3: write the result on the CDB
    def write_result(self):
        finished = [e for slots in self.rs.values() for e in slots
                    if e is not None and not e.written and e.instr.uses_cdb
                    and self.timing[e.instr.index].exec_end is not None
                    and self.timing[e.instr.index].exec_end < self.cycle]
        finished.sort(key=lambda e: e.instr.index)                 # oldest gets the CDB
        for e in finished[:self.cfg.cdb_count]:
            self.broadcast(e)
        for e in finished[self.cfg.cdb_count:]:
            self.stall_causes.add("cdb")
            self.events.append(f"{e.instr} waits for CDB")

        # stores and branches don't use the CDB: they are done once execution ends
        for r in list(self.rob):
            t = self.timing[r.instr.index]
            if not r.instr.uses_cdb and r.ready_cycle is None \
                    and t.exec_end is not None and t.exec_end < self.cycle:
                r.ready_cycle = t.exec_end
                if r.instr.is_branch:
                    self.resolve_branch(r)
                elif not self.use_rob:
                    self.memory[r.address] = r.value      # no ROB: the store writes memory now
                    self.events.append(f"Store {r.instr} writes mem[{r.address}] = {r.value}")
                    self.complete(r)

    def broadcast(self, e: RSEntry):
        rob = e.rob
        rob.value, rob.ready_cycle = e.result, self.cycle
        e.written = True
        self.timing[e.instr.index].write = self.cycle
        name = f"x{rob.dest}" if rob.dest is not None else "-"
        if self.use_rob:
            self.events.append(f"CDB: {rob.tag} broadcasts {name} = {e.result}")
        else:
            self.events.append(f"CDB: {rob.tag} broadcasts {name} = {e.result} for {e.instr}")
        for slots in self.rs.values():                    # wake up waiting stations
            for w in slots:
                if w is None:
                    continue
                if w.qj is rob:
                    w.vj, w.qj, w.ready_since = e.result, None, self.cycle
                    w.j_ready_since = self.cycle
                if w.qk is rob:
                    w.vk, w.qk, w.ready_since = e.result, None, self.cycle
        if not self.use_rob:
            # No ROB: the register file is written straight from the CDB, unless a
            # younger instruction has already claimed the register (WAW).
            if rob.dest is not None and self.reg_status.get(rob.dest) is rob:
                self.regs[rob.dest] = e.result
                del self.reg_status[rob.dest]
            self.complete(rob)

    def resolve_branch(self, r: ROBEntry):
        instr = r.instr
        outcome = "taken" if r.taken else "not taken"
        if self.use_rob:
            if r.mispredicted:
                self.events.append(f"Branch {instr} resolved: {outcome}, MISPREDICTED "
                                   f"(younger instructions will be flushed when it commits)")
            else:
                self.events.append(f"Branch {instr} resolved: {outcome}, predicted correctly")
            return
        self.branch_stats["branches"] += 1
        self.pc = instr.target if r.taken else instr.pc + 1
        self.waiting_branch = None              # issue resumes this same cycle (like the in-order baseline)
        self.events.append(f"Branch {instr} resolved: {outcome}, issue continues at {self.describe_pc(self.pc)}")
        self.complete(r)

    def complete(self, r: ROBEntry):
        """Without a ROB an instruction is finished as soon as its result is out."""
        self.timing[r.instr.index].commit = self.cycle
        self.rob.remove(r)

    # Stage 4: commit (only with a ROB)
    def commit(self):
        while self.rob and self.committed_now < self.cfg.commit_width:
            head = self.rob[0]
            if head.ready_cycle is None or head.ready_cycle >= self.cycle:
                return
            instr = head.instr
            if instr.op == "sw":
                self.memory[head.address] = head.value
                self.events.append(f"Commit {instr}: mem[{head.address}] = {head.value}")
            else:
                if head.dest is not None:
                    self.regs[head.dest] = head.value
                    if self.reg_status.get(head.dest) is head:
                        del self.reg_status[head.dest]
                self.events.append(f"Commit {instr}")
            self.timing[instr.index].commit = self.cycle
            self.rob.pop(0)
            self.committed_now += 1
            if instr.is_branch:
                self.branch_stats["branches"] += 1
                c = self.bht.get(instr.pc, 1)
                self.bht[instr.pc] = min(3, c + 1) if head.taken else max(0, c - 1)
                if head.mispredicted:
                    self.flush(head)
                    return

    def flush(self, branch: ROBEntry):
        """A mispredicted branch reached the head: everything younger is on the wrong path."""
        wrong = list(self.rob)
        for r in wrong:
            self.timing[r.instr.index].squashed = self.cycle
        self.rob.clear()
        self.rs = {u: [None] * n for u, n in self.cfg.rs_count.items()}
        self.reg_status.clear()                 # every remaining mapping pointed at a flushed entry
        for u, frees in self.unit_free_at.items():
            self.unit_free_at[u] = [min(f, self.cycle + 1) for f in frees]
        self.rob_tail = (branch.slot + 1) % self.cfg.rob_size
        self.pc = branch.instr.target if branch.taken else branch.instr.pc + 1
        self.fetch_blocked_until = self.cycle + 1
        self.branch_stats["mispredicted"] += 1
        self.branch_stats["flushed"] += len(wrong)
        self.events.append(f"Flush {len(wrong)} wrong-path instruction{'s' if len(wrong) != 1 else ''}; "
                           f"fetch restarts at {self.describe_pc(self.pc)}")

    def free_finished_stations(self):
        """Free stations at the end of the cycle, so they can be reused next cycle."""
        for slots in self.rs.values():
            for i, e in enumerate(slots):
                if e is None:
                    continue
                t = self.timing[e.instr.index]
                no_cdb_done = not e.instr.uses_cdb and t.exec_end is not None and t.exec_end <= self.cycle
                if e.written or no_cdb_done:
                    slots[i] = None

    def count_stall(self):
        for cause in STALL_PRIORITY:
            if cause in self.stall_causes:
                self.stalls[cause] += 1
                return

    def snapshot(self) -> dict:
        """Everything a viewer needs to draw this cycle."""
        def operand(v, q):
            return q.tag if q is not None else v

        def rob_dest(r):
            if r.dest is not None:
                return f"x{r.dest}"
            if r.instr.op == "sw":
                return f"mem[{r.address if r.address is not None else '?'}]"
            if r.instr.is_branch:
                return "branch"
            return "-"

        def rob_item(r):
            item = {"tag": r.tag, "instr": r.instr.text, "seq": r.instr.index, "dest": rob_dest(r),
                    "value": r.value, "ready": r.ready_cycle is not None}
            if r.instr.is_branch:
                item["branch"] = {"predicted": r.predicted_taken, "taken": r.taken,
                                  "mispredicted": r.mispredicted}
            return item

        return {
            "cycle": self.cycle,
            "events": list(self.events),
            "rs": {u: [None if e is None else {
                        "instr": e.instr.text, "op": e.instr.op, "seq": e.instr.index,
                        "vj": operand(e.vj, e.qj), "vk": operand(e.vk, e.qk),
                        "dest": e.rob.tag,
                        "executing": self.timing[e.instr.index].exec_start is not None}
                       for e in slots] for u, slots in self.rs.items()},
            "rob": [rob_item(r) for r in self.rob] if self.use_rob else [],
            "reg_status": {f"x{reg}": rob.tag for reg, rob in sorted(self.reg_status.items())},
            "regs": dict(self.regs),
            "memory": dict(self.memory),
        }

    # Results
    @property
    def total_cycles(self) -> int:
        return max(t.commit for t in self.timing if t.commit is not None)

    @property
    def committed(self) -> int:
        return sum(1 for t in self.timing if t.commit is not None)

    @property
    def ipc(self) -> float:
        return self.committed / self.total_cycles

    def metrics(self) -> dict:
        """Compute summary metrics including functional-unit and CDB utilization."""
        return compute_metrics(self)


class NoROBSim(TomasuloSim):
    """The original Tomasulo design (IBM 360/91, 1967), without a reorder buffer.

    Results go from the CDB straight into the register file, so there is no commit
    stage and instructions finish out of order. With no ROB there is nothing to undo
    a wrong guess, so issue stops at every branch until it is resolved, and an
    exception could not be precise.
    """
    use_rob = False


def compute_metrics(sim) -> dict:
    """Shared metrics calculation for every simulator."""
    cycles = sim.total_cycles
    busy = {u: 0 for u in sim.cfg.unit_count}
    for instr, t in zip(sim.trace, sim.timing):
        if t.exec_start is not None:        # wrong-path work kept the unit busy too
            # a pipelined unit is only blocked for 1 cycle per instruction
            busy[OP_UNIT[instr.op]] += 1 if sim.cfg.pipelined_units else sim.cfg.latency[instr.op]
    writes = sum(1 for t in sim.timing if t.write is not None)
    return {
        "cycles": cycles,
        "instructions": sim.committed,
        "ipc": round(sim.ipc, 2),
        "cpi": round(1 / sim.ipc, 2),
        "stalls": dict(sim.stalls),
        "unit_utilization": {u: round(busy[u] / (cycles * sim.cfg.unit_count[u]), 2) for u in busy},
        "cdb_utilization": round(writes / (cycles * sim.cfg.cdb_count), 2),
        "branches": dict(sim.branch_stats),
    }
