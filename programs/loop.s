# A loop: add 8 + 7 + ... + 1, then store the sum.
# The branch at the bottom runs 8 times: taken 7 times, then not taken.
addi x1, x0, 0       # sum = 0
addi x2, x0, 8       # i = 8
loop:
add  x1, x1, x2      # sum = sum + i
addi x2, x2, -1      # i = i - 1
bne  x2, x0, loop    # go back while i is not 0
sw   x1, 0(x0)       # mem[0] = 36
