# Tomasulo Simulator with Reorder Buffer

A cycle accurate Python simulator of Tomasulo's algorithm with a Reorder Buffer (ROB). It runs RISC V `add`, `sub`, `mul`, `lw` and `sw` and shows what every instruction does in every cycle.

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
| `tomasulo/engine.py` | The simulator: reservation stations, renaming, CDB, ROB |
| `tomasulo/run.py` | Command line tool |
| `tomasulo/server.py`, `tomasulo/static/` | Web interface (Flask server and page) |
| `programs/` | Example programs. Any `.s` file here also shows up in the web page |
| `configs/` | Hardware configs in JSON. List only what you change, the rest stays default |
| `tests/` | Tests for the parser, config and engine |

The engine runs one cycle at a time in `TomasuloSim.step()`. The stages run backwards (commit, write result, execute, issue) so an instruction can't pass through two stages in one cycle. After each cycle it saves a snapshot in `sim.history`, which is what the command line tool and the web page display. Per instruction timing is in `sim.timing`, and stall counts are in `sim.stalls`.

## Default hardware

| Setting | Default | | Instruction | Latency | Unit |
|---|---:|---|---|---:|---|
| Issue width | 2 | | add | 1 | ALU |
| Commit width | 2 | | sub | 1 | ALU |
| CDBs | 1 | | mul | 4 | Multiplier |
| ROB entries | 16 | | lw | 3 | Memory |
| Stations (ALU, MUL, MEM) | 4, 2, 3 | | sw | 2 | Memory |
| Units (ALU, MUL, MEM) | 2, 1, 1 | | | | |

Everything is configurable. Units are not pipelined by default (one instruction at a time), and memory has a fixed latency with no cache. Registers start as x5 = 5 and so on, and memory starts empty (reads as 0).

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
12. Each stall cycle is counted under one cause, in this order: ROB full, RS full, RAW dependency, memory dependency, unit busy, CDB busy.

## Status

Done: parser, config, Tomasulo engine with ROB, issue width of 1, 2 or 4, forwarding, stall breakdown, command line tool, web interface and engine tests.

Still to do:

* In order baseline (single issue, stalls on RAW and structural hazards), so we can report speedup
* Two more test programs: a RAW dependency chain and a long latency `mul` followed by independent instructions
* Experiments and charts. Experiment 1: issue width 1, 2 and 4 with 1 CDB and commit width 2. Experiment 2: scale issue width, CDBs, commit width and ALUs together
* Final report and demo

When you change the engine, add a small test to `tests/test_engine.py` that checks the cycle numbers you worked out by hand.
