## Processor Configuration and Timing

The project simulates an out-of-order processor using Tomasulo's algorithm and a Reorder Buffer (ROB), and compares it with a basic in-order processor. The configuration can be changed through a JSON file to test how different resources affect performance.

### Processor Configuration

| Component | Default | Options |
|---|---:|---|
| Issue Width | 2 | 1, 2, 4 |
| Commit Width | 2 | 1, 2, 4 |
| CDB Count | 1 | 1, 2, 4 |
| ROB Size | 16 | 8, 16, 32 |
| ALU Reservation Stations | 4 | Configurable |
| MUL Reservation Stations | 2 | Configurable |
| Memory Reservation Stations | 3 | Configurable |
| ALU Units | 2 | Configurable |
| Multiplier Units | 1 | Configurable |
| Memory Units | 1 | Configurable |

### Instruction Latency

| Instruction | Latency | Unit |
|---|---:|---|
| ADD | 1 cycle | ALU |
| SUB | 1 cycle | ALU |
| MUL | 4 cycles | Multiplier |
| LW | 3 cycles | Memory |
| SW | 2 cycles | Memory |

All latencies are configurable. Functional units are non-pipelined, meaning they must finish one instruction before starting another. Memory uses fixed latency with no cache hierarchy. The simulator supports `add`, `sub`, `mul`, `lw` and `sw`, with no branches or branch prediction.

### Execution Modes

- **In-order:** Instructions issue and execute in program order. A waiting instruction blocks those behind it.
- **Tomasulo with ROB:** Instructions issue in order but can execute out of order. Register renaming handles false dependencies, while the ROB ensures they commit in order.
- **Superscalar (N-way):** The Tomasulo processor with an issue width of 1, 2 or 4.

### Execution Rules

1. Instructions need a free reservation station and ROB entry before issuing.
2. Execution starts one cycle after all operands are available, if the required unit is free.
3. When multiple results are ready, the oldest instruction gets priority for the CDB.
4. Stores do not use the CDB and become ready in the ROB after execution.
5. Stores update memory only when they commit.
6. Loads wait if an older store has an unknown address.
7. If an older store targets the same address, the load uses forwarding. It waits if the store's data is not ready.
8. If multiple older stores match, the load uses the youngest one.
9. Forwarding does not reduce the normal load latency.
10. Register `x0` always contains zero, and writes to it are ignored.
11. Instructions always commit in program order, even when they execute out of order.
12. Each stall cycle is assigned one main cause, using this priority: ROB full, RS full, RAW dependency, memory dependency, unit busy, then CDB contention.

### Performance Experiments

**Experiment 1: Fixed Resources**

Test issue widths of 1, 2 and 4 while keeping the CDB at 1 and commit width at 2. This helps identify bottlenecks when issue width increases.

**Experiment 2: Scaled Resources**

Increase issue width, CDB count, commit width and ALU count together (1, 2 and 4). This shows how performance changes when more resources are available to handle instructions in parallel.

### Performance Metrics

The simulator will track:

- Total execution cycles
- CPI and IPC
- Speedup over the in-order processor
- Functional unit and CDB utilization
- Average ROB occupancy
- Stall breakdown: RAW, structural, ROB full, RS full, memory dependency and CDB contention

These results will help explain not just which configuration is faster, but also what affects its performance.