import sys

B = 0x08000000
D = (sys.argv[1] if len(sys.argv) > 1 else "captures/kitchen").rstrip("/") + "/"
N = ["k1", "menu1", "menu2", "ate1", "ate2"]
d = {n: open(D + n + ".bin", "rb").read() for n in N}
k1, m1, m2, a1, a2 = (d[n] for n in N)
out = []
for o in range(len(k1)):
    if k1[o] == a2[o] and m1[o] == m2[o] and k1[o] != m1[o]:
        out.append(o)
print(len(out))
runs = []
for o in out:
    if runs and o - runs[-1][1] <= 4:
        runs[-1][1] = o
    else:
        runs.append([o, o])
for s, e in runs:
    a = s + B
    if a >= 0x09F00000:
        continue
    print(hex(a), e - s + 1, *[d[n][s : e + 1][:16].hex() for n in N])
