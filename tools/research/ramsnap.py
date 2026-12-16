import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from mhfu_meter.mem import PSPMemory

m = PSPMemory()
m.attach()
data = bytearray()
for a in range(0x08000000, 0x0A000000, 0x100000):
    data += m.read(a, 0x100000)
open(sys.argv[1], "wb").write(data)
print(sys.argv[1], len(data))
