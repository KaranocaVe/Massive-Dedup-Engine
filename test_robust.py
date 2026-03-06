import math
import numpy as np
thresh = 0.8
for M in range(1, 100):
    val_int = int((1.0 - thresh) * M + 1e-9)
    if M == 10:
        # 1.0 - 0.8 is 0.19999999999999996
        # 0.19999999999999996 * 10 = 1.9999999999999996
        # + 1e-9 = 2.0000000009999995
        # int() -> 2
        print(f"M={M}, val_int={val_int}, exact={0.2 * M}")
    elif M == 15:
        print(f"M={M}, val_int={val_int}, exact={0.2 * M}")
