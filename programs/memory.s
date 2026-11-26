add x5, x1, x2      # x5 = 3
sw  x5, 0(x10)      # mem[10] = 3
lw  x6, 0(x10)      # must get 3 (forwarded)
lw  x7, 4(x10)      # different address, so it reads memory (0)