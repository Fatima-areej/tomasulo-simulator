# A slow mul, one add that needs its result, then work that doesn't.
# In order, everything waits behind the add. Tomasulo runs the rest during the mul.
mul x1, x2, x3
add x4, x1, x5       # waits for the mul
add x6, x7, x8
sub x9, x10, x11
add x12, x13, x14
sub x15, x16, x17
add x18, x19, x20
sub x21, x22, x23
