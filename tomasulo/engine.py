from dataclasses import dataclass
from typing import Optional

from .config import Config, OP_UNIT
from .isa import Instruction


# ---------- the hardware structures ----------

@dataclass
class Timing:
    """When each stage happened for one instruction (the cycle table row)."""
    issue: Optional[int] = None
    exec_start: Optional[int] = None
    exec_end: Optional[int] = None
    write: Optional[int] = None
    commit: Optional[int] = None


@dataclass
class ROBEntry:
    instr: Instruction
    dest: Optional[int]                 # register written at commit (None for sw / x0)
    value: Optional[int] = None         # result (or the data to store, for sw)
    address: Optional[int] = None       # memory address, for lw / sw
    ready_cycle: Optional[int] = None   # cycle the result became ready

    @property
    def tag(self) -> str:
        return f"ROB{self.instr.index}"


@dataclass
class RSEntry:
    instr: Instruction
    rob: ROBEntry                # the ROB entry this instruction will fill
    vj: Optional[int] = None     # operand values...
    vk: Optional[int] = None
    qj: Optional[ROBEntry] = None   # ...or the ROB entry that will produce them
    qk: Optional[ROBEntry] = None
    ready_since: Optional[int] = None   # cycle the last operand arrived
    result: Optional[int] = None
    written: bool = False

    @property
    def operands_ready(self) -> bool:
        return self.qj is None and self.qk is None

# ---------- the simulator ----------

class TomasuloSim:
    def __init__(self, program: list[Instruction], config: Config = None,
                 regs: dict = None, memory: dict = None):
        self.program = program
        self.cfg = config or Config()
        self.regs = regs or {r: r for r in range(32)}      # x_i starts with value i
        self.regs[0] = 0
        self.memory = dict(memory or {})

        self.cycle = 0
        self.next_to_issue = 0
        self.rob: list[ROBEntry] = []                       # oldest first
        self.rs = {u: [None] * n for u, n in self.cfg.rs_count.items()}
        self.unit_free_at = {u: [1] * n for u, n in self.cfg.unit_count.items()}
        self.reg_status: dict[int, ROBEntry] = {}           # reg -> ROB entry that will write it
        self.timing = [Timing() for _ in program]
        self.history = []                                   # one snapshot per cycle
        self.events = []                                    # what happened this cycle
        self.stalls = {"rob_full": 0, "rs_full": 0}

    # ----- main loop -----
    def run(self, max_cycles: int = 10_000):
        while not self.done():
            self.step()
            if self.cycle > max_cycles:
                raise RuntimeError("simulation did not finish - possible deadlock")
        return self

    def done(self) -> bool:
        return self.next_to_issue == len(self.program) and not self.rob

    def step(self):
        """Simulate one clock cycle. Stages run in REVERSE pipeline order so an
        instruction can't move through two stages in the same cycle."""
        self.cycle += 1
        self.events = []
        self.committed_now = 0
        self.commit()
        self.write_result()
        self.execute()
        self.issue()
        self.free_finished_stations()
        self.history.append(self.snapshot())

        # ----- stage 1: issue -----
    def issue(self):
        for _ in range(self.cfg.issue_width):
            if self.next_to_issue == len(self.program):
                return
            instr = self.program[self.next_to_issue]
            unit = OP_UNIT[instr.op]

            # ROB slots freed by commit this cycle only become usable next cycle
            if len(self.rob) + self.committed_now >= self.cfg.rob_size:
                self.stalls["rob_full"] += 1
                self.events.append(f"Issue stall: ROB full ({instr})")
                return
            slots = self.rs[unit]
            if None not in slots:
                self.stalls["rs_full"] += 1
                self.events.append(f"Issue stall: no free {unit.upper()} station ({instr})")
                return

            dest = instr.rd if instr.rd not in (None, 0) else None
            rob = ROBEntry(instr, dest)
            entry = RSEntry(instr, rob, ready_since=self.cycle)
            entry.vj, entry.qj = self.read_operand(instr.rs1)
            entry.vk, entry.qk = self.read_operand(instr.rs2)

            slot = slots.index(None)
            slots[slot] = entry
            self.rob.append(rob)
            if dest is not None:
                self.reg_status[dest] = rob          # register renaming
            self.timing[instr.index].issue = self.cycle
            self.events.append(f"Issue {instr} -> {unit.upper()}{slot}, {rob.tag}")
            self.next_to_issue += 1

    def read_operand(self, reg):
        """Return (value, None) if the value is available, else (None, producer)."""
        if reg is None:
            return None, None
        producer = self.reg_status.get(reg)
        if producer is None:
            return self.regs[reg], None                   # value is in the register file
        if producer.ready_cycle is not None:
            return producer.value, None                   # finished, waiting to commit
        return None, producer                             # not computed yet -> wait for tag

        # ----- stage 2: execute -----
    def execute(self):
        waiting = [e for slots in self.rs.values() for e in slots
                   if e is not None and self.timing[e.instr.index].exec_start is None]
        for e in sorted(waiting, key=lambda e: e.instr.index):     # oldest first
            t = self.timing[e.instr.index]
            if not e.operands_ready or e.ready_since >= self.cycle:
                continue                     # operands not here yet (or arrived this cycle)
            if e.instr.op == "lw" and not self.load_can_go(e):
                continue
            unit = OP_UNIT[e.instr.op]
            free = [i for i, f in enumerate(self.unit_free_at[unit]) if f <= self.cycle]
            if not free:
                continue                     # structural hazard: unit busy
            lat = self.cfg.latency[e.instr.op]
            self.unit_free_at[unit][free[0]] = self.cycle + (1 if self.cfg.pipelined_units else lat)
            t.exec_start, t.exec_end = self.cycle, self.cycle + lat - 1
            self.compute(e)
            self.events.append(f"Execute {e.instr} on {unit.upper()} unit {free[0]} "
                               f"(cycles {t.exec_start}-{t.exec_end})")

    def compute(self, e: RSEntry):
        op = e.instr.op
        if op == "add":
            e.result = e.vj + e.vk
        elif op == "sub":
            e.result = e.vj - e.vk
        elif op == "mul":
            e.result = e.vj * e.vk
        elif op == "sw":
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

    # ----- memory dependencies -----
    def older_stores(self, e: RSEntry):
        return [r for r in self.rob
                if r.instr.op == "sw" and r.instr.index < e.instr.index]

    def load_can_go(self, e: RSEntry) -> bool:
        for s in self.older_stores(e):
            if s.address is None:
                self.events.append(f"{e.instr} waits: older store {s.tag} address unknown")
                return False
        return True

    def youngest_older_store(self, e: RSEntry):
        addr = e.vj + e.instr.imm
        matches = [s for s in self.older_stores(e) if s.address == addr]
        return matches[-1] if matches else None


        # ----- stage 3: write result (CDB) -----
    def write_result(self):
        finished = [e for slots in self.rs.values() for e in slots
                    if e is not None and not e.written and e.instr.op != "sw"
                    and self.timing[e.instr.index].exec_end is not None
                    and self.timing[e.instr.index].exec_end < self.cycle]
        finished.sort(key=lambda e: e.instr.index)                 # oldest gets the CDB
        for e in finished[:self.cfg.cdb_count]:
            self.broadcast(e)
        for e in finished[self.cfg.cdb_count:]:
            self.events.append(f"{e.instr} waits for CDB")

        # stores don't use the CDB: they are ready once execution ends
        for r in self.rob:
            t = self.timing[r.instr.index]
            if r.instr.op == "sw" and r.ready_cycle is None \
                    and t.exec_end is not None and t.exec_end < self.cycle:
                r.ready_cycle = t.exec_end

    def broadcast(self, e: RSEntry):
        rob = e.rob
        rob.value, rob.ready_cycle = e.result, self.cycle
        e.written = True
        self.timing[e.instr.index].write = self.cycle
        name = f"x{rob.dest}" if rob.dest is not None else "-"
        self.events.append(f"CDB: {rob.tag} broadcasts {name} = {e.result}")
        for slots in self.rs.values():                    # wake up waiting stations
            for w in slots:
                if w is None:
                    continue
                if w.qj is rob:
                    w.vj, w.qj, w.ready_since = e.result, None, self.cycle
                if w.qk is rob:
                    w.vk, w.qk, w.ready_since = e.result, None, self.cycle

    # ----- stage 4: commit -----
    def commit(self):
        while self.rob and self.committed_now < self.cfg.commit_width:
            head = self.rob[0]
            if head.ready_cycle is None or head.ready_cycle >= self.cycle:
                return
            if head.instr.op == "sw":
                self.memory[head.address] = head.value
                self.events.append(f"Commit {head.instr}: mem[{head.address}] = {head.value}")
            else:
                if head.dest is not None:
                    self.regs[head.dest] = head.value
                    if self.reg_status.get(head.dest) is head:
                        del self.reg_status[head.dest]
                self.events.append(f"Commit {head.instr}")
            self.timing[head.instr.index].commit = self.cycle
            self.rob.pop(0)
            self.committed_now += 1

        # ----- housekeeping -----
    def free_finished_stations(self):
        """Free stations at the END of the cycle, so they are reusable next cycle."""
        for slots in self.rs.values():
            for i, e in enumerate(slots):
                if e is None:
                    continue
                t = self.timing[e.instr.index]
                store_done = e.instr.op == "sw" and t.exec_end is not None and t.exec_end <= self.cycle
                if e.written or store_done:
                    slots[i] = None

    def snapshot(self) -> dict:
        """Everything a viewer needs to draw this cycle."""
        def operand(v, q):
            return q.tag if q is not None else v
        return {
            "cycle": self.cycle,
            "events": list(self.events),
            "rs": {u: [None if e is None else {
                        "instr": e.instr.text, "op": e.instr.op,
                        "vj": operand(e.vj, e.qj), "vk": operand(e.vk, e.qk),
                        "dest": e.rob.tag,
                        "executing": self.timing[e.instr.index].exec_start is not None}
                       for e in slots] for u, slots in self.rs.items()},
            "rob": [{"tag": r.tag, "instr": r.instr.text,
                     "dest": f"x{r.dest}" if r.dest is not None else
                             (f"mem[{r.address}]" if r.instr.op == "sw" else "-"),
                     "value": r.value, "ready": r.ready_cycle is not None}
                    for r in self.rob],
            "reg_status": {f"x{reg}": rob.tag for reg, rob in sorted(self.reg_status.items())},
            "regs": dict(self.regs),
            "memory": dict(self.memory),
        }

    # ----- results -----
    @property
    def total_cycles(self) -> int:
        return max(t.commit for t in self.timing)

    @property
    def ipc(self) -> float:
        return len(self.program) / self.total_cycles