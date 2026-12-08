import argparse
import sys

from .config import Config
from .engine import NoROBSim, TomasuloSim
from .inorder import InOrderSim
from .isa import parse_file


SIMULATORS = {
    "tomasulo": (TomasuloSim, "Tomasulo + ROB"),
    "norob": (NoROBSim, "Tomasulo without a ROB"),
    "inorder": (InOrderSim, "In-Order Baseline"),
}


def fmt_exec(t):
    if t.exec_start is None:
        return "-"
    return str(t.exec_start) if t.exec_start == t.exec_end else f"{t.exec_start}-{t.exec_end}"


def print_table(sim):
    last = "Done" if getattr(sim, "use_rob", True) is False else "Commit"
    print(f"\n{'Instruction':<22}{'Issue':>6}{'Execute':>10}{'Write':>7}{last:>12}")
    print("-" * 57)
    for instr, t in zip(sim.trace, sim.timing):
        write = "-" if t.write is None else t.write
        if t.squashed is not None:
            end = f"flushed {t.squashed}"
        else:
            end = str(t.commit)
        print(f"{instr.text:<22}{t.issue:>6}{fmt_exec(t):>10}{write:>7}{end:>12}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")   # Windows consoles default to cp1252
    p = argparse.ArgumentParser(description="Tomasulo + ROB simulator")
    p.add_argument("program")
    p.add_argument("--width", type=int, help="issue width")
    p.add_argument("--cdb", type=int, help="number of CDBs")
    p.add_argument("--commit", type=int, help="commit width")
    p.add_argument("--rob", type=int, help="ROB size")
    p.add_argument("--pipelined", action="store_true", default=None, help="pipelined functional units")
    p.add_argument("--predictor", choices=["2bit", "not_taken", "taken"], help="branch predictor")
    p.add_argument("--mode", choices=list(SIMULATORS), default="tomasulo",
                   help="scheduler mode (default: tomasulo)")
    p.add_argument("--trace", action="store_true", help="print what happens every cycle")
    p.add_argument("--config", help="JSON config file (flags override it)")
    a = p.parse_args()

    overrides = {k: v for k, v in {
        "issue_width": a.width,
        "cdb_count": a.cdb,
        "commit_width": a.commit,
        "rob_size": a.rob,
        "pipelined_units": a.pipelined,
        "branch_predictor": a.predictor,
    }.items() if v is not None}

    base = Config.from_file(a.config).to_dict() if a.config else {}
    base.update(overrides)
    cfg = Config.from_dict(base)

    program = parse_file(a.program)
    if not program:
        print("Error: program is empty.", file=sys.stderr)
        sys.exit(1)

    try:
        sim = SIMULATORS[a.mode][0](program, cfg).run()
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if a.trace:
        for snap in sim.history:
            print(f"\n=== Cycle {snap['cycle']} ===")
            for ev in snap["events"]:
                print("  " + ev)
            if a.mode == "tomasulo":
                print("  ROB:", ", ".join(f"{r['tag']}{'*' if r['ready'] else ''}" for r in snap["rob"]) or "empty")

    m = sim.metrics()
    util = ", ".join(f"{u.upper()} {v:.0%}" for u, v in m["unit_utilization"].items())
    mode_label = SIMULATORS[a.mode][1]
    print(f"\nMode: {mode_label}   Config: {cfg.summary()}")
    print_table(sim)
    print(f"\nTotal cycles: {m['cycles']}   IPC: {m['ipc']:.2f}   CPI: {m['cpi']:.2f}")
    if a.mode != "inorder":
        baseline = InOrderSim(program, cfg).run()
        speedup = baseline.total_cycles / sim.total_cycles
        print(f"Baseline (in-order): {baseline.total_cycles} cycles   Speedup: {speedup:.2f}x")
    print(f"Unit utilization: {util}   CDB utilization: {m['cdb_utilization']:.0%}")
    print(f"Stall cycles by cause: {sim.stalls}")
    b = m["branches"]
    if b["branches"]:
        print(f"Branches: {b['branches']}   Mispredicted: {b['mispredicted']}   "
              f"Instructions flushed: {b['flushed']}")
    changed = {f"x{r}": v for r, v in sim.regs.items() if v != r}
    print(f"Registers changed: {changed}")
    print(f"Memory: {sim.memory}")


if __name__ == "__main__":
    main()