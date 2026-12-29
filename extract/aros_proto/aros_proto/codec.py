"""Framing + opcode cipher for the Curse of Aros client protocol, build 1.60.2.

Derived by static analysis of the APK (see NET_PROTOCOL.md). Not tested against a live server.
"""
import json
import os
import struct
import zlib

from isaac import Isaac

MAX_FRAME = 65535
OP_HELLO = 1          # client -> server, sent before the cipher is active
OP_LOGIN_OK = 2       # server -> client, carries the 4 ISAAC seed ints
SEED_ADD = (1559, 3643, 5821, 7919)   # client->server generator = seed + these (32-bit wrap)
M = 0xFFFFFFFF

_OPS = None


def opcode_table():
    global _OPS
    if _OPS is None:
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "opcodes.json"), "r", encoding="utf-8") as f:
            _OPS = {int(k): v for k, v in json.load(f).items()}
    return _OPS


class FrameBuffer:
    """Reassembles u32-length-prefixed frames from a TCP byte stream."""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            if len(self.buf) < 4:
                break
            (n,) = struct.unpack(">I", self.buf[:4])
            if n > MAX_FRAME:
                raise ValueError("frame length %d exceeds %d" % (n, MAX_FRAME))
            if len(self.buf) < 4 + n:
                break
            out.append(bytes(self.buf[4:4 + n]))
            del self.buf[:4 + n]
        return out


def make_frame(body):
    if len(body) > MAX_FRAME:
        raise ValueError("body too large")
    return struct.pack(">I", len(body)) + body


class Session:
    """Tracks cipher state for ONE TCP connection (both directions).

    Feed frames in wire order. s2c frames are decoded with isaac_in, c2s frames with isaac_out
    (the generator the client uses when it writes). The cipher turns on when an opcode-2 frame
    is seen in the server->client direction; the client re-keys on every opcode-2 it receives.
    """

    def __init__(self):
        self.isaac_in = None    # server -> client
        self.isaac_out = None   # client -> server
        self.active = False

    # -- helpers -----------------------------------------------------------
    @staticmethod
    def _seed_out(seed):
        return [(seed[i] + SEED_ADD[i]) & M for i in range(4)]

    def _rekey(self, seed):
        self.isaac_in = Isaac(list(seed))
        self.isaac_out = Isaac(self._seed_out(seed))
        self.active = True

    # -- decode ------------------------------------------------------------
    def decode_s2c(self, body):
        """Returns (opcode, payload, compressed_flag)."""
        if len(body) < 2:
            raise ValueError("short frame")
        (raw,) = struct.unpack(">H", body[:2])
        if self.active:
            raw = (raw - self.isaac_in.next()) & 0xFFFF
        compressed = bool(raw & 0x8000)
        op = raw & 0x7FFF
        payload = body[2:]
        if compressed:
            payload = zlib.decompress(payload, -15)
        if op == OP_LOGIN_OK:
            self._maybe_rekey(payload)
        return op, payload, compressed

    def decode_c2s(self, body):
        if len(body) < 2:
            raise ValueError("short frame")
        (raw,) = struct.unpack(">H", body[:2])
        if self.active:
            raw = (raw - self.isaac_out.next()) & 0xFFFF
        return raw, body[2:], False

    def _maybe_rekey(self, payload):
        seed = parse_login_ok_seed(payload)
        if seed is not None:
            self._rekey(seed)

    # -- encode (for a custom client) -------------------------------------
    def encode_c2s(self, opcode, payload):
        wire = opcode
        if self.active:
            wire = (opcode + self.isaac_out.next()) & 0xFFFF
        return make_frame(struct.pack(">H", wire & 0xFFFF) + payload)


def parse_login_ok_seed(p):
    """LOGIN_OK payload: i32 id, str name, f32 x, f32 y, i32 color, i32 (net.g.f16761n), 4 x i32 seed, ..."""
    try:
        o = 4
        (n,) = struct.unpack_from(">H", p, o)
        o += 2 + n
        o += 8   # vec2
        o += 4   # color
        o += 4   # net.g.f16761n
        seed = struct.unpack_from(">4i", p, o)
        return [s & M for s in seed]
    except struct.error:
        return None


# ---- payload pretty printer using the extracted layouts ------------------
_SIZES = {"i8": ">b", "u8": ">B", "i16": ">h", "u16": ">H", "i32": ">i", "i64": ">q",
          "f32": ">f", "f64": ">d", "bool": ">?", "i24": None, "u24": None}


def decode_payload(op, payload):
    """Best effort decode using fields[] extracted from the handler. Returns list or None.

    Only trusted when the layout has no loop/cond/switch/delegate notes and consumes the payload exactly.
    """
    info = opcode_table().get(op)
    if not info or info["dir"] != "S2C" or info["fields"] is None:
        return None
    if info["notes"]:
        return None
    vals, o = [], 0
    try:
        for t in info["fields"]:
            if t == "str":
                (n,) = struct.unpack_from(">H", payload, o)
                o += 2
                vals.append(payload[o:o + n].decode("utf-8", "replace"))
                o += n
            elif t == "vec2":
                vals.append(struct.unpack_from(">2f", payload, o))
                o += 8
            elif t == "bytes":
                return None
            elif _SIZES.get(t):
                f = _SIZES[t]
                vals.append(struct.unpack_from(f, payload, o)[0])
                o += struct.calcsize(f)
            else:
                return None
    except struct.error:
        return None
    return vals if o == len(payload) else None


def describe(op, direction):
    info = opcode_table().get(op)
    if not info:
        return "op%d(unknown)" % op
    return "op%d[%s%s]" % (op, info["group"], (":" + info["hint"].split(" ")[0]) if info.get("hint") else "")
