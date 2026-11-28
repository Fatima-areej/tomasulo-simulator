# long-latency mul: independent work vs. multiplier contention
mul x1, x2, x3
mul x4, x5, x6
add x7, x8, x9
sub x10, x11, x12
add x13, x1, x4
mul x14, x13, x2
