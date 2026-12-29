"""Internal consistency checks only: proves the codec round-trips against itself, NOT against the real server."""
import struct, zlib
from codec import Session, FrameBuffer, make_frame, OP_LOGIN_OK, SEED_ADD, parse_login_ok_seed
from isaac import Isaac

# 1. frame reassembly across arbitrary splits
fb = FrameBuffer()
stream = make_frame(b"abc") + make_frame(b"") + make_frame(b"xyz" * 10)
got = []
for i in range(0, len(stream), 3):
    got += fb.feed(stream[i:i + 3])
assert got == [b"abc", b"", b"xyz" * 10], got

# 2. build a LOGIN_OK like the server would, run client+proxy sessions over a conversation
seed = [0x11111111, 0x22222222, 0x33333333, 0xFFFFFFF0]
name = "Hero".encode()
login_ok = struct.pack(">i", 7) + struct.pack(">H", len(name)) + name + struct.pack(">2f", 10.5, 20.25) \
    + struct.pack(">i", 0x00FF00FF) + struct.pack(">i", 5) + struct.pack(">4i", *[s - (1 << 32) if s >= 1 << 31 else s for s in seed])
assert parse_login_ok_seed(login_ok) == seed

server_in = Isaac(seed)                               # what the server uses to obfuscate s2c opcodes
client_out = Isaac([(seed[i] + SEED_ADD[i]) & 0xFFFFFFFF for i in range(4)])

obs = Session()                                       # a passive observer (proxy)
op, pl, _ = obs.decode_s2c(struct.pack(">H", OP_LOGIN_OK) + login_ok)   # LOGIN_OK is plain
assert op == OP_LOGIN_OK and obs.active

for opcode, payload in [(16, b"\x00\x01"), (300, b""), (0x7FFF, b"abc")]:
    wire = (opcode + server_in.next()) & 0xFFFF
    o, p, _ = obs.decode_s2c(struct.pack(">H", wire) + payload)
    assert (o, p) == (opcode, payload), (o, p)
    # client side
    wire = (opcode + client_out.next()) & 0xFFFF
    o, p, _ = obs.decode_c2s(struct.pack(">H", wire) + payload)
    assert (o, p) == (opcode, payload)

# 3. compressed s2c frame (flag 0x8000, raw deflate)
data = b"hello world" * 20
co = zlib.compressobj(wbits=-15)
z = co.compress(data) + co.flush()
wire = ((9 | 0x8000) + server_in.next()) & 0xFFFF
o, p, c = obs.decode_s2c(struct.pack(">H", wire) + z)
assert (o, p, c) == (9, data, True)

# 4. encode path of Session mirrors the client
cli = Session(); cli._rekey(seed)
srv_view = Session(); srv_view._rekey(seed)
f = cli.encode_c2s(42, b"\x01\x02")
body = f[4:]
o, p, _ = srv_view.decode_c2s(body)
assert (o, p) == (42, b"\x01\x02")
print("selftest OK (internal consistency only)")
