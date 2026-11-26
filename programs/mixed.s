# mixed dependency example
mul x1, x2, x3
add x4, x1, x5     # RAW on x1
sub x6, x7, x8     # independent
add x1, x9, x10    # WAW with mul, WAR with the add
sw  x4,  0(x10)
lw  x11, 4(x2)