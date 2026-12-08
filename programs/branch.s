# A slow divide decides a branch. Tomasulo + ROB guesses the outcome and keeps going;
# a wrong guess means the instructions it started are flushed.
addi x1, x0, 40
addi x2, x0, 8
div  x3, x1, x2      # x3 = 5, takes 10 cycles
addi x4, x0, 5
beq  x3, x4, skip    # taken, but the predictor first guesses "not taken"
addi x5, x0, 99      # wrong path: flushed
mul  x6, x5, x5      # wrong path: flushed
skip:
add  x7, x3, x4      # x7 = 10
sw   x7, 0(x0)       # mem[0] = 10
