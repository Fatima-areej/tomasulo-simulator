# Tomasulo Simulator with Reorder Buffer

A cycle accurate Python simulator of Tomasulo's algorithm with a Reorder Buffer (ROB), branch prediction and speculative execution. It shows what every instruction does in every cycle, and compares three processors on the same program:

| Mode | What it is |
|---|---|
| `tomasulo` | Tomasulo + ROB. Speculates past branches with a predictor, flushes the wrong path on a mispredict, commits in order. |
| `norob` | The original Tomasulo (IBM 360/91) with no ROB. Results go from the CDB straight to the register file, so instructions finish out of order. With nothing to undo a guess, issue stops at every branch until it resolves. |
| `inorder` | In-order superscalar baseline: no renaming, stalls on RAW, WAW and WAR hazards, waits at branches. |

Supported RISC-V instructions: `add sub mul div and or xor slt`, `addi`, `lw sw`, and the branches `beq bne blt` with labels (`loop:`). `div` follows RISC-V: it rounds toward zero, and dividing by zero gives -1.

## Setup

Needs Python 3.10 or newer.

```
python -m venv .venv
.venv\Scripts\activate          (Windows)
source .venv/bin/activate       (Mac or Linux)
pip install -r requirements.txt
pytest                          (all tests should pass)
```

## Running it

Command line, prints the cycle table and metrics:

```
python -m tomasulo.run programs/mixed.s
python -m tomasulo.run programs/mixed.s --width 4 --trace
python -m tomasulo.run programs/mixed.s --config configs/wide4.json
python -m tomasulo.run programs/loop.s --mode norob
python -m tomasulo.run programs/branch.s --predictor not_taken --trace
python -m tomasulo.compare              (all programs, all three modes)
python -m tomasulo.compare --charts-dir charts    (also saves PNG charts)
```

Web interface, with step and play controls, at http://localhost:5000:

```
python -m tomasulo.server
```

## Project layout

| Path | What it holds |
|---|---|
| `tomasulo/isa.py` | Parser: turns a program file into instructions |
| `tomasulo/config.py` | Hardware settings, their defaults and validation |
| `tomasulo/engine.py` | The simulator: reservation stations, renaming, CDB, ROB, branch prediction and flush (`TomasuloSim`), and the no-ROB variant (`NoROBSim`) |
| `tomasulo/inorder.py` | The in-order baseline (`InOrderSim`) |
| `tomasulo/compare.py` | Runs all three modes across programs, plus the two experiments: Experiment 1 changes only issue width (1, 2, 4), Experiment 2 scales issue width, commit width, CDBs and ALUs together |
| `tomasulo/run.py` | Command line tool |
| `tomasulo/server.py`, `tomasulo/static/` | Web interface (Flask server and page) |
| `programs/` | Example programs. Any `.s` file here also shows up in the web page |
| `configs/` | Hardware configs in JSON. List only what you change, the rest stays default |
| `tests/` | Tests for the parser, config and engine |

The engine runs one cycle at a time in `TomasuloSim.step()`. The stages run backwards (commit, write result, execute, issue) so an instruction can't pass through two stages in one cycle. After each cycle it saves a snapshot in `sim.history`, which is what the command line tool and the web page display. `sim.trace` lists every instruction run in fetch order (a loop body appears once per iteration, and wrong-path instructions appear too), and `sim.timing` has one row per trace entry, with `squashed` set for flushed instructions. Stall counts are in `sim.stalls`, and branch counts in `sim.branch_stats`.

## Default hardware

| Setting | Default | | Instruction | Latency | Unit |
|---|---:|---|---|---:|---|
| Issue width | 2 | | add, sub, addi, and, or, xor, slt | 1 | ALU |
| Commit width | 2 | | beq, bne, blt | 1 | ALU |
| CDBs | 1 | | mul | 4 | Multiplier |
| ROB entries | 16 | | div | 10 | Multiplier |
| Stations (ALU, MUL, MEM) | 4, 2, 3 | | lw | 3 | Memory |
| Units (ALU, MUL, MEM) | 2, 1, 1 | | sw | 2 | Memory |
| Branch predictor | 2-bit | | | | |

Everything is configurable. Units are not pipelined by default (one instruction at a time), and memory has a fixed latency with no cache. Registers start as x5 = 5 and so on, and memory starts empty (reads as 0). The predictor can be `2bit` (one saturating counter per branch, starting weakly not taken), `not_taken` or `taken`. A run that takes more than 3000 cycles is stopped as a probable infinite loop.

## Execution rules

The engine follows these rules, and comments in the code refer to them by number.

1. An instruction needs a free reservation station and ROB entry to issue.
2. Execution starts the cycle after all operands are available, if a unit is free.
3. When several results are ready, the oldest instruction gets the CDB first.
4. Stores don't use the CDB. They are ready in the ROB once they finish executing.
5. Stores write memory only when they commit.
6. A load waits while any older store's address is still unknown. A store works out its address as soon as its base register is ready, without waiting for its data.
7. If an older store has the same address, the load takes the value from that store (forwarding), and waits if the store's data isn't ready yet.
8. If several older stores match, the load uses the youngest one.
9. Forwarding doesn't shorten the normal load latency.
10. Register x0 is always zero, and writes to it are ignored.
11. Instructions always commit in program order, even when they execute out of order.
12. Each stall cycle is counted under one cause, in this order: ROB full, RS full, branch, RAW dependency, memory dependency, unit busy, CDB busy.
13. Branches run on the ALU and don't use the CDB. With a ROB, the predicted path is fetched straight away; the branch resolves when it finishes executing.
14. A mispredicted branch flushes when it commits: every younger instruction is squashed, the stations and rename table are cleared, and fetch restarts on the correct path the next cycle. Flushed instructions never change registers or memory. The predictor is updated at commit.
15. Without a ROB (`norob`): tags are reservation station names; a result is written to the register file on its CDB cycle unless a younger instruction has renamed that register; a store writes memory when it finishes executing; a load waits until every older store to the same address has written memory (no forwarding); and issue stops at a branch until the cycle it resolves.
16. The in-order baseline also stops issuing at a branch until it has executed.
