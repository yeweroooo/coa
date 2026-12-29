"""ISAAC as implemented by com.bitgate.curseofaros (class m1.b in APK 1.60.2).

Ported from the decompiled class (a() = step, b() = init, c() = mix, d() = next).
Outputs are consumed from the END of the result array (rsl[--count]), like the
RuneScape-style variant, and are 32-bit signed in Java. We return unsigned 32-bit.
"""
M = 0xFFFFFFFF


class Isaac:
    def __init__(self, seed):
        if len(seed) > 256:
            raise ValueError("seed too long")
        self.rsl = [0] * 256
        for i, v in enumerate(seed):
            self.rsl[i] = v & M
        self.mem = [0] * 256
        self.a = self.b = self.c = 0
        self.count = 0
        self._init()

    @staticmethod
    def _mix(h):
        a, b, c, d, e, f, g, hh = h
        a ^= (b << 11) & M; d = (d + a) & M; b = (b + c) & M
        b ^= c >> 2;        e = (e + b) & M; c = (c + d) & M
        c ^= (d << 8) & M;  f = (f + c) & M; d = (d + e) & M
        d ^= e >> 16;       g = (g + d) & M; e = (e + f) & M
        e ^= (f << 10) & M; hh = (hh + e) & M; f = (f + g) & M
        f ^= g >> 4;        a = (a + f) & M; g = (g + hh) & M
        g ^= (hh << 8) & M; b = (b + g) & M; hh = (hh + a) & M
        hh ^= a >> 9;       c = (c + hh) & M; a = (a + b) & M
        h[:] = [a, b, c, d, e, f, g, hh]

    def _step(self):
        mem, rsl = self.mem, self.rsl
        self.c = (self.c + 1) & M
        self.b = (self.b + self.c) & M
        for i in range(256):
            x = mem[i]
            k = i & 3
            if k == 0:
                self.a ^= (self.a << 13) & M
            elif k == 1:
                self.a ^= self.a >> 6
            elif k == 2:
                self.a ^= (self.a << 2) & M
            else:
                self.a ^= self.a >> 16
            self.a = (mem[i ^ 128] + self.a) & M
            y = (mem[(x >> 2) & 255] + self.a + self.b) & M
            mem[i] = y
            self.b = (mem[(y >> 10) & 255] + x) & M
            rsl[i] = self.b

    def _init(self):
        self.a = self.b = self.c = 0
        h = [0x9E3779B9] * 8
        for _ in range(4):
            self._mix(h)
        for i in range(0, 256, 8):
            for j in range(8):
                h[j] = (h[j] + self.rsl[i + j]) & M
            self._mix(h)
            for j in range(8):
                self.mem[i + j] = h[j]
        for i in range(0, 256, 8):
            for j in range(8):
                h[j] = (h[j] + self.mem[i + j]) & M
            self._mix(h)
            for j in range(8):
                self.mem[i + j] = h[j]
        self._step()
        self.count = 256

    def next(self):
        if self.count == 0:
            self._step()
            self.count = 256
        self.count -= 1
        return self.rsl[self.count]


if __name__ == "__main__":
    z = Isaac([0] * 4)
    # rsl[0] is returned on the 256th call of next(); reference ISAAC (zero seed) first word:
    vals = [z.next() for _ in range(256)]
    print("rsl[0] with zero seed = 0x%08x (reference ISAAC first word is 0xf650e4c8)" % vals[-1])
