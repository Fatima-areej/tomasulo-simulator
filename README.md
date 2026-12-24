<div align="center">

# Tomasulo Simulator

### Watch a processor run out of order, one clock cycle at a time.

A cycle accurate simulator of **Tomasulo's algorithm with a Reorder Buffer**, with branch prediction, speculative execution and an interactive web interface that explains every cycle in plain language.

![Python](https://img.shields.io/badge/python-3.10%2B-111111?style=flat-square&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/web-Flask-111111?style=flat-square&logo=flask&logoColor=white)
![Tests](https://img.shields.io/badge/tests-88%20passing-00875a?style=flat-square)
![ISA](https://img.shields.io/badge/ISA-RISC--V%20subset-e3000f?style=flat-square)

![Home screen](docs/images/home.png)

</div>

## Overview

When an instruction waits for a slow result, a modern processor lets later independent instructions run ahead, then puts the results back in program order. This project builds that machinery from scratch and makes it visible, running the same RISC V program on three processors:

| Processor | Schedules | At a branch |
| --- | --- | --- |
| **In order** | One after another | Waits |
| **Tomasulo, no ROB** | Out of order (IBM 360/91 style) | Waits |
| **Tomasulo + ROB** | Out of order, commits in order | Predicts and speculates |

## Highlights

- **Cycle accurate engine** with reservation stations, register renaming, a Common Data Bus and a reorder buffer.
- **Speculative execution** with a 2 bit branch predictor and full flush on a misprediction.
- **Store to load forwarding** and memory disambiguation.
- **Fully configurable** issue width, CDBs, units, stations, latencies and ROB size.
- **88 tests** that check exact cycle timing against hand traced examples.

## The interface

<table>
<tr>
<td width="50%"><b>Set up a run</b><br>Pick one of seven example programs or write your own, choose a processor and tune the hardware.<br><br><img src="docs/images/setup.png" alt="Setup screen"></td>
<td width="50%"><b>Watch it cycle by cycle</b><br>A headline explains each cycle, and every instruction shows its progress through Enter, Wait, Compute, Share and Finish.<br><br><img src="docs/images/watch.png" alt="Watch screen"></td>
</tr>
<tr>
<td width="50%"><b>Look inside the processor</b><br>Live reservation stations, the reorder buffer, pending register writes and memory at the selected cycle.<br><br><img src="docs/images/inside.png" alt="Inside screen"></td>
<td width="50%"><b>Race two processors</b><br>Run the same program on two designs side by side. Here Tomasulo has finished at cycle 12 while in order is still computing.<br><br><img src="docs/images/compare.png" alt="Side by side comparison"></td>
</tr>
</table>

<p align="center"><b>Results</b>: total cycles, speedup, IPC, CPI, where the time went and how busy the hardware was.</p>

![Results screen](docs/images/results.png)

## Results

With the default hardware (issue width 2, one CDB, 16 ROB entries), Tomasulo with a ROB is up to **1.33x faster** than the in order baseline.

| Program | What it tests | In order | No ROB | Tomasulo + ROB | Speedup |
| --- | --- | ---: | ---: | ---: | ---: |
| mixed | Renaming and out of order execution on a typical mix | 16 | 11 | 12 | **1.33x** |
| long_mul | Independent work slipping past a slow multiply | 15 | 11 | 12 | **1.25x** |
| loop | Branch prediction across 8 iterations | 47 | 47 | 40 | **1.18x** |
| memory | Store to load forwarding | 14 | 11 | 12 | **1.17x** |
| dependent | A pure dependency chain | 17 | 16 | 17 | 1.00x |
| independent | No dependencies at all | 11 | 10 | 11 | 1.00x |
| branch | A branch the predictor guesses wrong | 22 | 22 | 25 | 0.88x |

Cycle counts, lower is better. Speedup is in order cycles divided by Tomasulo + ROB cycles.

Out of order execution wins whenever independent work sits behind a stall, but no scheduler can shorten a true dependency chain, and a wrong branch guess has a real cost. Widening issue alone barely helps with a single CDB; scaling the CDBs, commit width and ALUs with it lifts IPC from 0.73 to 1.14:

<p align="center"><img src="docs/images/ipc_scaled.png" alt="IPC as the whole machine is scaled" width="720"></p>

## Getting started

Requires Python 3.10 or newer.

```bash
git clone https://github.com/Fatima-areej/tomasulo-simulator.git
cd tomasulo-simulator
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest                           # 88 tests should pass
```

### Web interface

```bash
python -m tomasulo.server
```

Open [http://localhost:5000](http://localhost:5000) and press **Start learning**. Use the player at the bottom, or the arrow keys and the space bar, to move through the cycles.

### Command line

```bash
python -m tomasulo.run programs/mixed.s --trace    # cycle table, every event, metrics
python -m tomasulo.compare --charts-dir charts     # all programs, both experiments, charts
```

Use `--mode inorder` or `--mode norob` to switch processor, and `--config configs/wide4.json` to change the hardware.

## Reference

<details>
<summary><b>Writing programs</b></summary>

Programs are plain text files of RISC V instructions. Any `.s` file in `programs/` also appears in the web interface.

```asm
# Sum 8 + 7 + ... + 1, then store it
addi x1, x0, 0       # sum = 0
addi x2, x0, 8       # i = 8
loop:
add  x1, x1, x2      # sum = sum + i
addi x2, x2, -1      # i = i - 1
bne  x2, x0, loop    # repeat while i is not 0
sw   x1, 0(x0)       # mem[0] = 36
```

| Category | Instructions |
| --- | --- |
| Arithmetic and logic | `add` `sub` `mul` `div` `and` `or` `xor` `slt` `addi` |
| Memory | `lw` `sw` |
| Branches | `beq` `bne` `blt`, with labels |

Registers start with their own number (x5 = 5), x0 is always zero, and memory starts at zero. `div` follows RISC V: it rounds toward zero, and dividing by zero gives -1.

</details>

<details>
<summary><b>Configuration</b></summary>

Every hardware parameter can be changed in the web interface, on the command line, or in a JSON file that lists only the values to change:

```json
{
  "issue_width": 4,
  "commit_width": 4,
  "cdb_count": 4,
  "unit_count": { "alu": 4 }
}
```

| Setting | Default | Latency | Cycles | Unit |
| --- | ---: | --- | ---: | --- |
| Issue width | 2 | add, sub, addi, and, or, xor, slt | 1 | ALU |
| Commit width | 2 | beq, bne, blt | 1 | ALU |
| CDBs | 1 | mul | 4 | Multiplier |
| ROB entries | 16 | div | 10 | Multiplier |
| Stations (ALU, MUL, MEM) | 4, 2, 3 | lw | 3 | Memory |
| Units (ALU, MUL, MEM) | 2, 1, 1 | sw | 2 | Memory |
| Branch predictor | 2 bit | | | |

Units are not pipelined by default, and memory has a fixed latency with no cache. The predictor can be `2bit`, `not_taken` or `taken`. A run longer than 3,000 cycles is stopped as a probable infinite loop.

</details>

<details>
<summary><b>Architecture</b></summary>

```
tomasulo/
├── isa.py        Parser: program text to instructions, with line numbered errors
├── config.py     Hardware parameters, defaults and validation
├── engine.py     TomasuloSim (with ROB) and NoROBSim (original design)
├── inorder.py    InOrderSim, the baseline
├── compare.py    Cross program comparison, both experiments and charts
├── run.py        Command line interface
├── server.py     Flask API behind the web interface
└── static/       The web interface (HTML, CSS, JavaScript, no build step)
programs/         Seven example programs
configs/          Example hardware configurations
tests/            88 tests: parser, config, engine timing, branches, comparisons
```

Each simulator advances one cycle at a time. Within a cycle the stages run in reverse order (commit, write result, execute, issue), so no instruction passes through two stages in a single cycle. After every cycle the engine records a complete snapshot of its state. The command line tool, the web interface and the experiments all read from that same history, so what you see is exactly what was simulated.

</details>

<details>
<summary><b>Execution rules</b> (referred to by number in the code)</summary>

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
16. The in order baseline also stops issuing at a branch until it has executed.

</details>

## Team

Built by **Rudaina Aamir**, **Areej Fatima** and **Hamna Siddiqui** as a semester project in Computer Architecture.
