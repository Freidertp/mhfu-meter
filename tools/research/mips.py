import struct
from pathlib import Path

B = 0x08000000
R = [
    "zero",
    "at",
    "v0",
    "v1",
    "a0",
    "a1",
    "a2",
    "a3",
    "t0",
    "t1",
    "t2",
    "t3",
    "t4",
    "t5",
    "t6",
    "t7",
    "s0",
    "s1",
    "s2",
    "s3",
    "s4",
    "s5",
    "s6",
    "s7",
    "t8",
    "t9",
    "k0",
    "k1",
    "gp",
    "sp",
    "fp",
    "ra",
]
I = {
    0x08: "addi",
    0x09: "addiu",
    0x0A: "slti",
    0x0B: "sltiu",
    0x0C: "andi",
    0x0D: "ori",
    0x0E: "xori",
    0x0F: "lui",
    0x20: "lb",
    0x21: "lh",
    0x23: "lw",
    0x24: "lbu",
    0x25: "lhu",
    0x28: "sb",
    0x29: "sh",
    0x2B: "sw",
    0x31: "lwc1",
    0x39: "swc1",
}
F = {
    0x00: "sll",
    0x02: "srl",
    0x03: "sra",
    0x04: "sllv",
    0x06: "srlv",
    0x08: "jr",
    0x09: "jalr",
    0x0A: "movz",
    0x0B: "movn",
    0x10: "mfhi",
    0x12: "mflo",
    0x18: "mult",
    0x19: "multu",
    0x1A: "div",
    0x1B: "divu",
    0x20: "add",
    0x21: "addu",
    0x22: "sub",
    0x23: "subu",
    0x24: "and",
    0x25: "or",
    0x26: "xor",
    0x27: "nor",
    0x2A: "slt",
    0x2B: "sltu",
    0x2C: "max",
    0x2D: "min",
}


def s16(x):
    return x - 0x10000 if x & 0x8000 else x


def dis(w, pc):
    op = w >> 26
    rs = (w >> 21) & 31
    rt = (w >> 16) & 31
    rd = (w >> 11) & 31
    sh = (w >> 6) & 31
    imm = w & 0xFFFF
    if w == 0:
        return "nop"
    if op == 0:
        f = w & 63
        n = F.get(f, f"sp{f:02x}")
        if f in (0, 2, 3):
            return f"{n} {R[rd]},{R[rt]},{sh}"
        if f == 8:
            return f"jr {R[rs]}"
        if f in (0x18, 0x19, 0x1A, 0x1B):
            return f"{n} {R[rs]},{R[rt]}"
        if f in (0x10, 0x12):
            return f"{n} {R[rd]}"
        return f"{n} {R[rd]},{R[rs]},{R[rt]}"
    if op in (2, 3):
        return ("j " if op == 2 else "jal ") + hex((pc & 0xF0000000) | ((w & 0x3FFFFFF) << 2))
    if op in (4, 5, 0x14, 0x15):
        return f"{['beq', 'bne'][op & 1]}{'l' if op > 5 else ''} {R[rs]},{R[rt]},{hex(pc + 4 + s16(imm) * 4)}"
    if op in (6, 7):
        return f"{['blez', 'bgtz'][op - 6]} {R[rs]},{hex(pc + 4 + s16(imm) * 4)}"
    if op == 1:
        return f"{['bltz', 'bgez'][rt & 1]}{'l' if rt & 2 else ''} {R[rs]},{hex(pc + 4 + s16(imm) * 4)}"
    if op == 0x0F:
        return f"lui {R[rt]},{hex(imm)}"
    if op in I:
        n = I[op]
        if op >= 0x20:
            return f"{n} {R[rt] if op < 0x30 else f'f{rt}'},{s16(imm)}({R[rs]})"
        if op in (0x0C, 0x0D, 0x0E):
            return f"{n} {R[rt]},{R[rs]},{hex(imm)}"
        return f"{n} {R[rt]},{R[rs]},{s16(imm)}"
    return f".word {w:08x}"


class Mem:
    def __init__(self, path):
        self.d = Path(path).read_bytes()

    def u32(self, a):
        return struct.unpack_from("<I", self.d, a - B)[0]

    def listing(self, a, n):
        return "\n".join(f"{a + 4 * i:08x}: {dis(self.u32(a + 4 * i), a + 4 * i)}" for i in range(n))

    def abs_refs(self, lo, hi, code_lo, code_hi):
        out = []
        for a in range(code_lo, code_hi, 4):
            w = self.u32(a)
            if w >> 26 != 0x0F:
                continue
            rt = (w >> 16) & 31
            hi16 = w & 0xFFFF
            for k in range(1, 12):
                w2 = self.u32(a + 4 * k)
                op = w2 >> 26
                if op in (0x09, 0x20, 0x21, 0x23, 0x24, 0x25, 0x28, 0x29, 0x2B, 0x31, 0x39) and (w2 >> 21) & 31 == rt:
                    v = ((hi16 << 16) + s16(w2 & 0xFFFF)) & 0xFFFFFFFF
                    if lo <= v < hi:
                        out.append((a + 4 * k, v))
        return out
