import argparse
from dataclasses import replace
from pathlib import Path

from .config import Config
from .engine import NoROBSim, TomasuloSim
from .inorder import InOrderSim
from .isa import Instruction, parse_file, parse_program

PROGRAMS_DIR = Path(__file__).resolve().parent.parent / "programs"


def _with_width(cfg: Config, width: int) -> Config:
    return replace(
        cfg,
        issue_width=width,
        commit_width=max(cfg.commit_width, width),
    )


def compare_pair(program: list[Instruction], cfg: Config) -> dict:
    """Run the in-order baseline, Tomasulo + ROB and Tomasulo without a ROB on the same program."""
    ino = InOrderSim(program, cfg).run()
    tom = TomasuloSim(program, cfg).run()
    norob = NoROBSim(program, cfg).run()
    return {
        "inorder": ino.metrics(),
        "tomasulo": tom.metrics(),
        "norob": norob.metrics(),
        "speedup": round(ino.total_cycles / tom.total_cycles, 2),
        "norob_speedup": round(ino.total_cycles / norob.total_cycles, 2),
    }


def compare_widths(program: list[Instruction], base_cfg: Config,
                   widths: tuple[int, ...] = (1, 2, 4)) -> list[dict]:
    """Compare In-Order vs Tomasulo across multiple issue widths."""
    rows = []
    for w in widths:
        cfg = _with_width(base_cfg, w)
        res = compare_pair(program, cfg)
        rows.append({"width": w, **res})
    return rows


def compare_programs(programs: dict[str, list[Instruction]], base_cfg: Config) -> list[dict]:
    """Compare In-Order vs Tomasulo across multiple named programs."""
    rows = []
    for name, prog in programs.items():
        res = compare_pair(prog, base_cfg)
        rows.append({"name": name, **res})
    return rows


def print_comparison(base_cfg: Config, widths: tuple[int, ...] = (1, 2, 4)):
    programs = {p.stem: parse_file(str(p)) for p in sorted(PROGRAMS_DIR.glob("*.s"))}
    print(f"\nComparison across programs ({base_cfg.summary()})")
    print(f"{'Program':<14}{'In-Order':>10}{'No ROB':>10}{'Tomasulo':>10}{'Speedup':>9}"
          f"{'InO IPC':>10}{'Tom IPC':>10}")
    print("-" * 73)
    prog_rows = compare_programs(programs, base_cfg)
    for r in prog_rows:
        ino, tom, nr = r["inorder"], r["tomasulo"], r["norob"]
        print(f"{r['name']:<14}{ino['cycles']:>10}{nr['cycles']:>10}{tom['cycles']:>10}"
              f"{r['speedup']:>8.2f}x{ino['ipc']:>10.2f}{tom['ipc']:>10.2f}")

    print(f"\nIssue-width scaling (widths {list(widths)})")
    print(f"{'Program':<14}{'Width':>7}{'In-Order':>10}{'Tomasulo':>10}{'Speedup':>9}")
    print("-" * 50)
    width_data = {}
    for name, prog in programs.items():
        w_rows = compare_widths(prog, base_cfg, widths)
        width_data[name] = w_rows
        for r in w_rows:
            print(f"{name:<14}{r['width']:>6}w{r['inorder']['cycles']:>10}"
                  f"{r['tomasulo']['cycles']:>10}{r['speedup']:>8.2f}x")
    return prog_rows, width_data


def save_charts(out_dir: Path, prog_rows: list[dict], width_data: dict[str, list[dict]]):
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("\nNote: matplotlib is not installed in this environment; skipping PNG charts.")
        return

    out_dir.mkdir(parents=True, exist_ok=True)
    names = [r["name"] for r in prog_rows]
    ino_cycles = [r["inorder"]["cycles"] for r in prog_rows]
    tom_cycles = [r["tomasulo"]["cycles"] for r in prog_rows]

    x = list(range(len(names)))
    w = 0.36
    fig, ax = plt.subplots(figsize=(8, 4.5))
    nr_cycles = [r["norob"]["cycles"] for r in prog_rows]
    w = 0.27
    ax.bar([i - w for i in x], ino_cycles, width=w, label="In-Order Baseline")
    ax.bar(x, nr_cycles, width=w, label="Tomasulo, no ROB")
    ax.bar([i + w for i in x], tom_cycles, width=w, label="Tomasulo + ROB")
    ax.set_xticks(x)
    ax.set_xticklabels(names)
    ax.set_ylabel("Total Cycles (lower is better)")
    ax.set_title("Total Cycles: In-Order vs. Tomasulo (with and without a ROB)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "cycles_comparison.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4.5))
    for name, rows in width_data.items():
        ax.plot([r["width"] for r in rows], [r["tomasulo"]["ipc"] for r in rows],
                marker="o", label=f"{name} (Tomasulo)")
    ax.set_xticks([r["width"] for r in next(iter(width_data.values()))])
    ax.set_xlabel("Issue Width (N-way)")
    ax.set_ylabel("IPC (higher is better)")
    ax.set_title("Tomasulo IPC Scaling Across Issue Widths")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_dir / "ipc_scaling.png", dpi=150)
    plt.close(fig)
    print(f"\nSaved charts to {out_dir}")


def main():
    p = argparse.ArgumentParser(description="Compare In-Order vs. Tomasulo + ROB across programs and widths")
    p.add_argument("--config", help="JSON config file")
    p.add_argument("--charts-dir", help="Optional directory to save matplotlib PNG charts")
    a = p.parse_args()

    cfg = Config.from_file(a.config) if a.config else Config()
    prog_rows, width_data = print_comparison(cfg)
    if a.charts_dir:
        save_charts(Path(a.charts_dir), prog_rows, width_data)


if __name__ == "__main__":
    main()
