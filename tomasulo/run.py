import argparse
import sys

from .config import Config
from .engine import TomasuloSim
from .isa import parse_file


def fmt_exec(t):
    if t.exec_start is None:
        return "-"
    return str(t.exec_start) if t.exec_start == t.exec_end else f"{t.exec_start}-{t.exec_end}"


def print_table(sim):
    print(f"\n{'Instruction':<22}{'Issue':>6}{'Execute':>10}{'Write':>7}{'Commit':>8}")
    print("-" * 53)
    for instr, t in zip(sim.program, sim.timing):
        write = "-" if t.write is None else t.write
        print(f"{instr.text:<22}{t.issue:>6}{fmt_exec(t):>10}{write:>7}{t.commit:>8}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")   # Windows consoles default to cp1252
    p =argparse.ArgumentParser(description="Tomasulo + ROB simulator")
    p.add_argument("program")
    p.add_argument("--width", type=int, help="issue width")
    p.add_argument("--cdb", type=int, help="number of CDBs")
    p.add_argument("--commit", type=int, help="commit width")
    p.add_argument("--trace", action="store_true", help="print what happens every cycle")
    p.add_argument("--config", help="JSON config file (flags override it)")
    a = p.parse_args()

    overrides = {k: v for k, v in
                 {"issue_width": a.width, "cdb_count": a.cdb, "commit_width": a.commit}.items()
                 if v is not None}
    
    base = Config.from_file(a.config).to_dict() if a.config else {}
    base.update(overrides)
    cfg = Config.from_dict(base)
    
    sim = TomasuloSim(parse_file(a.program), cfg).run()

    if a.trace:
        for snap in sim.history:
            print(f"\n=== Cycle {snap['cycle']} ===")
            for ev in snap["events"]:
                print("  " + ev)
            print("  ROB:", ", ".join(f"{r['tag']}{'*' if r['ready'] else ''}" for r in snap["rob"]) or "empty")

    print(f"\nConfig: {cfg.summary()}")
    print_table(sim)
    print(f"\nTotal cycles: {sim.total_cycles}   IPC: {sim.ipc:.2f}   CPI: {1 / sim.ipc:.2f}")
    print(f"Stall cycles by cause: {sim.stalls}")
    changed = {f"x{r}": v for r, v in sim.regs.items() if v != r}
    print(f"Registers changed: {changed}")
    print(f"Memory: {sim.memory}")


if __name__ == "__main__":
    main()