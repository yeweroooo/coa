"""Loopback self-test for mitm_proxy.py.

Starts the SOCKS5+control servers in-process, a mock game server that speaks the
1.60.2 framing/ISAAC protocol, and a mock client that connects through SOCKS5.
Verifies: handshake, LOGIN_OK rekey, relay in both directions, C2S injection (op420
target) while client traffic keeps decrypting on the server, S2C injection, control
status/frames.
"""
import asyncio
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mitm_proxy as mp  # noqa: E402
from codec import FrameBuffer, make_frame  # noqa: E402
from isaac import Isaac  # noqa: E402

SEED = [111, 222, 333, 444]


def login_ok_payload():
    body = struct.pack(">i", 4700052)
    name = b"Tester"
    body += struct.pack(">H", len(name)) + name
    body += struct.pack(">2f", 100.0, 200.0)
    body += struct.pack(">2i", 7, 0)
    body += struct.pack(">4i", *SEED)
    body += struct.pack(">?", True)
    body += struct.pack(">H", 0)
    return body


async def main():
    results = {"server_ops": [], "client_ops": []}
    server_io = {}
    server_got = asyncio.Queue()

    async def game_server(reader, writer):
        s2c_gen = Isaac(list(SEED))
        c2s_gen = Isaac([(SEED[i] + mp.SEED_ADD[i]) & mp.M for i in range(4)])
        server_io["w"] = writer
        server_io["s2c_gen"] = s2c_gen
        fb = FrameBuffer()
        hello_seen = False
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                for body in fb.feed(data):
                    (enc,) = struct.unpack(">H", body[:2])
                    if not hello_seen:
                        assert enc == 1, "expected plaintext HELLO, got %r" % enc
                        hello_seen = True
                        payload = login_ok_payload()
                        writer.write(make_frame(struct.pack(">H", 2) + payload))
                        await writer.drain()
                        continue
                    raw = (enc - c2s_gen.next()) & 0xFFFF
                    op = raw & 0x7FFF
                    payload = body[2:]
                    results["server_ops"].append((op, payload))
                    await server_got.put((op, payload))
        except Exception as e:
            results["server_error"] = repr(e)
        finally:
            writer.close()

    srv = await asyncio.start_server(game_server, "127.0.0.1", 0)
    gport = srv.sockets[0].getsockname()[1]

    mstate = mp.MitmState(None)
    socks_srv = await asyncio.start_server(
        lambda r, w: mp.handle_socks(r, w, mstate), "127.0.0.1", 0)
    sport = socks_srv.sockets[0].getsockname()[1]
    ctl_srv = await asyncio.start_server(
        lambda r, w: mp.handle_ctl(r, w, mstate), "127.0.0.1", 0)
    cport = ctl_srv.sockets[0].getsockname()[1]

    async def ctl(cmd):
        r, w = await asyncio.open_connection("127.0.0.1", cport)
        w.write((json.dumps(cmd) + "\n").encode())
        await w.drain()
        line = await r.readline()
        w.close()
        return json.loads(line)

    async def socks_connect():
        r, w = await asyncio.open_connection("127.0.0.1", sport)
        w.write(b"\x05\x01\x00")
        await w.drain()
        assert await r.readexactly(2) == b"\x05\x00"
        w.write(b"\x05\x01\x00\x01" + b"\x7f\x00\x00\x01" + struct.pack(">H", gport))
        await w.drain()
        rep = await r.readexactly(10)
        assert rep[:2] == b"\x05\x00", rep
        return r, w

    r, w = await socks_connect()
    # HELLO plaintext
    w.write(make_frame(struct.pack(">H", 1) + b"\xde\xad\xbe\xef"))
    await w.drain()
    # read LOGIN_OK plaintext
    cfb = FrameBuffer()
    body = None
    while body is None:
        chunk = await asyncio.wait_for(r.read(4096), 3)
        frames = cfb.feed(chunk)
        if frames:
            body = frames[0]
    (enc,) = struct.unpack(">H", body[:2])
    assert enc == 2, "LOGIN_OK should be plaintext op2, got %r" % enc
    seed = mp.parse_login_ok_seed(body[2:])
    assert seed == SEED, seed

    cli_c2s = Isaac([(SEED[i] + mp.SEED_ADD[i]) & mp.M for i in range(4)])
    cli_s2c = Isaac(list(SEED))

    def enc_c2s(op, payload):
        wire = (op + cli_c2s.next()) & 0xFFFF
        w.write(make_frame(struct.pack(">H", wire) + payload))
        return op

    async def expect_server(op, payload):
        got = await asyncio.wait_for(server_got.get(), 3)
        assert got == (op, payload), "server got %r expected %r" % (got, (op, payload))

    # 1. client op 605 through the relay
    chat = mp.str_payload("halo")
    enc_c2s(605, chat)
    await w.drain()
    await expect_server(605, chat)

    # 2. inject C2S target op420 via control
    resp = await ctl({"cmd": "target", "id": 12345, "type": "npc", "conn": "latest"})
    assert resp.get("ok"), resp
    await expect_server(420, b"\x01" + struct.pack(">i", 12345))

    # 3. client sends op 9001 AFTER injection -> server must still decrypt it
    cmd_payload = mp.str_payload("tele 10 20")
    enc_c2s(9001, cmd_payload)
    await w.drain()
    await expect_server(9001, cmd_payload)

    # 4a. server sends S2C op 305 directly -> proxy re-encrypts to client -> client decodes
    def read_client_frames(data):
        out = []
        for b in cfb.feed(data):
            (e,) = struct.unpack(">H", b[:2])
            out.append(((e - cli_s2c.next()) & 0xFFFF, b[2:]))
        return out

    async def read_client_one():
        while True:
            chunk = await asyncio.wait_for(r.read(4096), 3)
            frames = read_client_frames(chunk)
            if frames:
                return frames[0]

    s2c_gen = server_io["s2c_gen"]
    srv_w = server_io["w"]
    wire = (305 + s2c_gen.next()) & 0xFFFF
    srv_w.write(make_frame(struct.pack(">H", wire) + struct.pack(">i", 99)))
    await srv_w.drain()
    assert await read_client_one() == (305, struct.pack(">i", 99))

    # 4b. S2C inject op 999 via control -> client decodes with its next generator value
    resp = await ctl({"cmd": "inject", "dir": "s2c", "op": 999, "payload": "deadbeef", "conn": "latest"})
    assert resp.get("ok"), resp
    assert await read_client_one() == (999, b"\xde\xad\xbe\xef")

    # 5. status/frames
    st = await ctl({"cmd": "status"})
    assert len(st["conns"]) == 1 and st["conns"][0]["active"] is True, st
    assert st["conns"][0]["seed"] == SEED, st
    fr = await ctl({"cmd": "frames", "n": 50, "conn": "latest"})
    ops = [(f["dir"], f["op"]) for f in fr["frames"]]
    assert ("C2S", 605) in ops and ("C2S-INJECT", 420) in ops and ("S2C-INJECT", 999) in ops, ops
    assert ("C2S", 9001) in ops, ops

    # 6. client frame after S2C injection still decodes on server (C2S unaffected), then another inject + client frame
    enc_c2s(8, b"")
    await w.drain()
    await expect_server(8, b"")
    resp = await ctl({"cmd": "claim", "conn": "latest"})
    assert resp.get("ok"), resp
    await expect_server(8, b"")
    enc_c2s(605, mp.str_payload("done"))
    await w.drain()
    await expect_server(605, mp.str_payload("done"))

    print("PASS: handshake, rekey, C2S/S2C relay+inject, control")
    print("server_ops:", [(op, len(p)) for op, p in results["server_ops"]])
    w.close()
    srv.close()
    socks_srv.close()
    ctl_srv.close()
    await asyncio.sleep(0.1)


if __name__ == "__main__":
    asyncio.run(main())
