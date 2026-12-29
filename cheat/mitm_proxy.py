"""SOCKS5 + ISAAC-decrypting MITM proxy for Curse of Aros (build 1.60.2 protocol).

Runs on the laptop. PCAPdroid's "SOCKS5 proxy" setting forwards the game app's TCP
traffic here (no root, original APK untouched). For connections whose first frame is
opcode 1 (HELLO), the proxy decrypts/re-encrypts both directions with the ISAAC streams
and lets you inject C2S/S2C frames through a local JSON control port. All other
connections (Firebase HTTPS etc.) are relayed unchanged.

    python mitm_proxy.py --socks 0.0.0.0:8050 --ctl 127.0.0.1:8061 --log mitm_session.jsonl

Then on the phone: PCAPdroid -> Settings -> SOCKS5 Proxy -> host <laptop IP>, port 8050,
app filter = Curse of Aros, start. Use mitm_ctl.py to inspect/inject.
"""
import argparse
import asyncio
import json
import math
import os
import re
import socket
import struct
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
PROTO_DIR = os.path.normpath(os.path.join(HERE, "..", "extract", "aros_proto_updated", "aros_proto"))
if not os.path.isdir(PROTO_DIR):
    PROTO_DIR = os.path.normpath(os.path.join(HERE, "..", "extract", "aros_proto", "aros_proto"))
sys.path.insert(0, PROTO_DIR)

from codec import (FrameBuffer, make_frame, parse_login_ok_seed, decode_payload,  # noqa: E402
                   opcode_table, OP_HELLO, OP_LOGIN_OK, SEED_ADD, M)
from isaac import Isaac  # noqa: E402

MAX_FRAME = 65535
A4_B = (0, 1, 2, 3, 4, 5, 6, 13)   # static int[] used by net.messages.a4 (player delta)


class Buf:
    __slots__ = ("b", "o")

    def __init__(self, data):
        self.b = data
        self.o = 0

    def n(self):
        return len(self.b) - self.o

    def u8(self):
        v = self.b[self.o]
        self.o += 1
        return v

    def i8(self):
        v = self.b[self.o]
        self.o += 1
        return v - 256 if v > 127 else v

    def u16(self):
        v = struct.unpack_from(">H", self.b, self.o)[0]
        self.o += 2
        return v

    def i16(self):
        v = struct.unpack_from(">h", self.b, self.o)[0]
        self.o += 2
        return v

    def i32(self):
        v = struct.unpack_from(">i", self.b, self.o)[0]
        self.o += 4
        return v

    def i64(self):
        v = struct.unpack_from(">q", self.b, self.o)[0]
        self.o += 8
        return v

    def f32(self):
        v = struct.unpack_from(">f", self.b, self.o)[0]
        self.o += 4
        return v

    def medium(self):
        v = (self.b[self.o] << 16) | (self.b[self.o + 1] << 8) | self.b[self.o + 2]
        self.o += 3
        return v

    def s16(self):
        n = self.u16()
        v = self.b[self.o:self.o + n].decode("utf-8", "replace")
        self.o += n
        return v


FULL_SKIP = {100, 101, 102, 103, 105, 201, 202, 300, 305, 401, 402, 416, 419, 421, 422,
             606, 607, 629, 801, 807, 808, 809, 920, 930, 940, 950, 953}


def parse_npc_packet(npc, data):
    """S2C 103 (net.m.c / k1.a): NPC spawns + entity deltas."""
    r = Buf(data)
    cnt = r.i8()
    if cnt > 0:
        for _ in range(cnt):
            eid = r.i32()
            etype = r.u16()
            x = r.f32()
            y = r.f32()
            e = npc.setdefault(eid, {"id": eid})
            e["type"] = etype
            e["x"] = round(x, 2)
            e["y"] = round(y, 2)
    while r.n() >= 4:
        eid = r.i32()
        if r.u8():
            npc.pop(eid, None)
            continue
        flags = r.u8()
        upd = {}
        if flags & 1:
            upd["x"] = round(r.f32(), 2)
            upd["y"] = round(r.f32(), 2)
        if flags & 4:
            t = r.u8()
            if t in (1, 2):
                r.i32()
            elif t == 3:
                r.i32()
                r.i32()
            elif t == 4:
                r.u8()
            elif t != 0:
                raise ValueError("npc facing type %d" % t)
        if flags & 0x10:
            g_u16 = r.u16()
            g_b = r.i8()
            upd["hp"] = g_b if g_b <= 0 else int(g_b / 100.0 * g_u16)
        if flags & 0x20:
            upd["name"] = r.s16()
        if flags & 8:
            r.u8()
        if flags & 0x40:
            r.u8()
        e = npc.get(eid)
        if e is None and "x" in upd:
            e = npc.setdefault(eid, {"id": eid})
        if e is not None:
            e.update(upd)


def parse_player_packet(players, data):
    """S2C 101 (net.m.d / k1.b): player spawns + entity deltas."""
    r = Buf(data)
    cnt = r.i8()
    if cnt > 0:
        for _ in range(cnt):
            eid = r.i32()
            x = r.f32()
            y = r.f32()
            e = players.setdefault(eid, {"id": eid})
            e["x"] = round(x, 2)
            e["y"] = round(y, 2)
    while r.n() >= 4:
        eid = r.i32()
        if r.u8():
            players.pop(eid, None)
            continue
        flags = r.u8()
        if flags & 0x80:
            flags |= r.u8() << 8
            if flags & 0x8000:
                flags |= r.u8() << 16
        upd = {}
        if flags & 1:
            upd["x"] = round(r.f32(), 2)
            upd["y"] = round(r.f32(), 2)
        if flags & 4:
            t = r.u8()
            if t in (1, 2):
                r.i32()
            elif t == 3:
                r.i32()
                r.i32()
            elif t == 4:
                r.u8()
            elif t != 0 and not (0x32 <= t <= 0x36):
                raise ValueError("player facing type %d" % t)
        if flags & 8:
            blen = r.u8()
            start = r.o
            upd["tag"] = r.i16()
            upd["name"] = r.s16()
            upd["vis"] = r.u8()
            upd["state"] = r.u8()
            v10 = r.u8()
            upd["c1"] = r.medium()
            upd["c2"] = r.medium()
            upd["model"] = r.u16()
            gear = {}
            for i in A4_B:
                v = r.u16()
                gear[i] = 0 if v == 0xFFFF else v
            upd["gear"] = gear
            if r.u8():
                gear2 = {}
                for i in A4_B:
                    v = r.u16()
                    gear2[i] = 0 if v == 0xFFFF else v
                upd["gear2"] = gear2
            else:
                upd["gear2"] = None
            badges = None
            if v10 & 8:
                n2 = r.u8()
                badges = [r.i32() for _ in range(n2)]
            upd["badges"] = badges
            upd["flags"] = {"l": bool(v10 & 2), "d": bool(v10 & 4)}
            r.o = start + blen
        if flags & 0x40:
            r.u8()
        if flags & 0x100:
            r.f32()
            r.u16()
            r.u16()
        e = players.get(eid)
        if e is None and "x" in upd:
            e = players.setdefault(eid, {"id": eid})
        if e is not None:
            e.update(upd)


def parse_inventory(data):
    """S2C 500 (net.messages.q3): full inventory snapshot."""
    r = Buf(data)
    n = r.u16()
    items = {}
    for slot in range(n):
        iid = r.i16()
        if iid != -1:
            q = r.i64()
            items[slot] = {"item": iid, "amount": q}
    rem = r.n()
    v = r.i64() if rem >= 12 else (r.i32() if rem >= 4 else None)
    c = r.i32() if r.n() >= 4 else None
    return {"slots": n, "items": items, "v": v, "c": c}


def parse_kv_value(data, off):
    """S2C 920/940: (u16 ns, u16 key, u16 strlen, utf8) script/UI state variable."""
    if len(data) >= off + 2:
        n = struct.unpack_from(">H", data, off)[0]
        s = data[off + 2:off + 2 + n]
        if 0 < n <= 512 and len(s) == n:
            try:
                return s.decode("utf-8")
            except Exception:
                pass
    return data[off:].hex()


def parse_boost_label(label):
    out = {"text": label}
    m = re.search(r"\+(\d+)%\s*XP", label)
    if m:
        out["xp_pct"] = int(m.group(1))
    m = re.search(r"Time left:\s*\[[^\]]*\]([^[]+)\[", label)
    if m:
        left = m.group(1).strip()
        out["time_left"] = left
        secs = 0
        for num, unit in re.findall(r"(\d+)\s*([dhms])", left):
            secs += int(num) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
        if secs:
            out["expires_in"] = secs
            out["expires_at"] = round(time.time() + secs)
    return out


class DirState:
    def __init__(self):
        self.sender = None      # generator the SENDER used on the wire (decrypt side)
        self.receiver = None    # generator the RECEIVER expects (encrypt side)
        self.fb = FrameBuffer()
        self.count = 0


class MitmConn:
    def __init__(self, cid, host, port, client_writer, server_writer, mstate):
        self.id = cid
        self.host = host
        self.port = port
        self.cw = client_writer
        self.sw = server_writer
        self.mstate = mstate
        self.c2s = DirState()
        self.s2c = DirState()
        self.active = False
        self.seed = None
        self.frames = []
        self.created = time.time()
        self.closed = False
        self.npcs = {}
        self.players = {}
        self.self_id = None
        self.self_pos = None
        self.self_srv_pos = None
        self.walk_task = None
        self.walk_info = None
        self.inv = None
        self.kv = {}
        self.boost_updates = []
        self.parse_err = 0

    def _track_c2s(self, op, payload):
        if op == 100 and len(payload) >= 8:
            try:
                x, y = struct.unpack(">2f", payload[:8])
                self.self_pos = (round(x, 2), round(y, 2))
            except Exception:
                pass

    def _track_s2c(self, op, payload):
        try:
            if op == OP_LOGIN_OK and len(payload) >= 8:
                r = Buf(payload)
                self.self_id = r.i32()
            elif op == 103:
                parse_npc_packet(self.npcs, payload)
            elif op == 101:
                parse_player_packet(self.players, payload)
            elif op == 500:
                self.inv = parse_inventory(payload)
            elif op == 920 and len(payload) >= 4:
                ns, key = struct.unpack_from(">HH", payload, 0)
                self.kv.setdefault(ns, {})[key] = parse_kv_value(payload, 4)
            elif op == 940 and len(payload) >= 4:
                ns, key = struct.unpack_from(">HH", payload, 0)
                v = parse_kv_value(payload, 4)
                self.kv.setdefault(ns, {})[key] = v
                self.boost_updates.append((time.time(), ns, key, v))
                if len(self.boost_updates) > 200:
                    del self.boost_updates[:100]
            elif op == 102 and len(payload) >= 12:
                eid, x, y = struct.unpack_from(">iff", payload, 0)
                if eid == self.self_id:
                    self.self_srv_pos = (round(x, 2), round(y, 2))
                for d in (self.npcs, self.players):
                    e = d.get(eid)
                    if e is not None:
                        e["x"] = round(x, 2)
                        e["y"] = round(y, 2)
        except Exception:
            self.parse_err += 1

    def _rekey(self, seed):
        self.seed = list(seed)
        self.s2c.sender = Isaac(list(seed))
        self.s2c.receiver = Isaac(list(seed))
        out_seed = [(seed[i] + SEED_ADD[i]) & M for i in range(4)]
        self.c2s.sender = Isaac(list(out_seed))
        self.c2s.receiver = Isaac(list(out_seed))
        self.active = True

    def _record(self, direction, op, payload, raw, injected=False):
        info = opcode_table().get(op)
        full = op == 500 or (direction == "S2C" and op not in FULL_SKIP and len(payload) <= 8000)
        rec = dict(t=time.time(), conn=self.id, dir=direction, op=op, len=len(payload),
                   cipher=self.active, injected=injected,
                   group=info and info.get("group"), hint=info and info.get("hint"),
                   payload=payload.hex() if full else payload[:96].hex() + ("..." if len(payload) > 96 else ""))
        if direction in ("S2C", "S2C-INJECT") and not injected:
            dec = decode_payload(op, payload)
            if dec is not None:
                rec["decoded"] = dec
        self.frames.append(rec)
        if len(self.frames) > 300:
            del self.frames[:100]
        self.mstate.emit(rec)

    # ---- relay -----------------------------------------------------------
    def relay_c2s(self, data):
        out = b""
        for body in self.c2s.fb.feed(data):
            if len(body) < 2:
                continue
            (enc,) = struct.unpack(">H", body[:2])
            if self.active:
                raw = (enc - self.c2s.sender.next()) & 0xFFFF
                wire = (raw + self.c2s.receiver.next()) & 0xFFFF
            else:
                raw = wire = enc
            op = raw & 0x7FFF
            payload = body[2:]
            out += make_frame(struct.pack(">H", wire) + payload)
            self.c2s.count += 1
            self._record("C2S", op, payload, raw)
            self._track_c2s(op, payload)
        return out

    def relay_s2c(self, data):
        out = b""
        for body in self.s2c.fb.feed(data):
            if len(body) < 2:
                continue
            (enc,) = struct.unpack(">H", body[:2])
            if self.active:
                raw = (enc - self.s2c.sender.next()) & 0xFFFF
                wire = (raw + self.s2c.receiver.next()) & 0xFFFF
            else:
                raw = wire = enc
            op = raw & 0x7FFF
            payload = body[2:]
            out += make_frame(struct.pack(">H", wire) + payload)
            self.s2c.count += 1
            plain = payload
            if raw & 0x8000:
                try:
                    plain = zlib.decompress(payload, -15)
                except Exception:
                    plain = payload
            rekey = None
            if op == OP_LOGIN_OK:
                sd = parse_login_ok_seed(plain)
                if sd is not None:
                    rekey = sd
            self._record("S2C", op, plain, raw)
            self._track_s2c(op, plain)
            if rekey is not None:
                self._rekey(rekey)
        return out

    # ---- injection -------------------------------------------------------
    def encode_inject(self, direction, op, payload):
        if direction == "c2s":
            if self.active:
                wire = (op + self.c2s.receiver.next()) & 0xFFFF
            else:
                wire = op
            self.c2s.count += 1
            frame = make_frame(struct.pack(">H", wire) + payload)
            self._record("C2S-INJECT", op & 0x7FFF, payload, op, injected=True)
            return frame, self.sw
        elif direction == "s2c":
            if self.active:
                wire = (op + self.s2c.receiver.next()) & 0xFFFF
            else:
                wire = op
            self.s2c.count += 1
            frame = make_frame(struct.pack(">H", wire) + payload)
            self._record("S2C-INJECT", op & 0x7FFF, payload, op, injected=True)
            return frame, self.cw
        raise ValueError("bad direction %r" % (direction,))

    async def inject(self, direction, op, payload):
        frame, writer = self.encode_inject(direction, op, payload)
        if writer is None or writer.is_closing():
            raise RuntimeError("connection writer is closed")
        writer.write(frame)
        await writer.drain()
        return len(frame)

    async def walk_to(self, tx, ty, step=2.7, interval=0.05, max_seconds=20.0):
        start = self.self_srv_pos or self.self_pos
        if start is None:
            self.walk_err = "unknown position"
            return
        x, y = start
        sent = 0
        t0 = time.time()
        self.walk_err = None
        try:
            while True:
                d = math.hypot(tx - x, ty - y)
                if d <= 1e-4:
                    break
                k = min(1.0, step / d)
                x += (tx - x) * k
                y += (ty - y) * k
                await self.inject("c2s", 100, struct.pack(">2f", x, y))
                sent += 1
                await asyncio.sleep(interval)
                if time.time() - t0 > max_seconds:
                    self.walk_err = "timeout"
                    break
            await self.inject("c2s", 100, struct.pack(">2f", tx, ty))
            sent += 1
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.walk_err = "%s: %s" % (type(e).__name__, e)
        self.walk_info = dict(target=[tx, ty], sent=sent, elapsed=round(time.time() - t0, 2),
                              srv_pos=self.self_srv_pos, err=self.walk_err, done=time.time())

    def status(self):
        return dict(id=self.id, host=self.host, port=self.port, active=self.active,
                    seed=self.seed, c2s_frames=self.c2s.count, s2c_frames=self.s2c.count,
                    age=round(time.time() - self.created, 1), closed=self.closed,
                    self_id=self.self_id, self_pos=self.self_pos, self_srv_pos=self.self_srv_pos,
                    npcs=len(self.npcs), players=len(self.players), parse_err=self.parse_err)


class MitmState:
    def __init__(self, log_path=None):
        self.conns = []
        self.counter = 0
        self.log = open(log_path, "a", encoding="utf-8") if log_path else None
        self.lock = asyncio.Lock()

    def new_conn(self, host, port, cw, sw):
        self.counter += 1
        c = MitmConn(self.counter, host, port, cw, sw, self)
        self.conns.append(c)
        if len(self.conns) > 50:
            self.conns = self.conns[-50:]
        return c

    def emit(self, rec):
        info = opcode_table().get(rec["op"])
        label = (info and info.get("hint") and info["hint"].split(" ")[0]) or (info and "grp-" + str(info.get("group"))) or "?"
        print("%s conn=%d op=%-5d %-24s len=%d%s" % (
            rec["dir"], rec["conn"], rec["op"], label, rec["len"], " [INJECT]" if rec.get("injected") else ""),
            flush=True)
        if self.log:
            self.log.write(json.dumps(rec, default=str) + "\n")
            self.log.flush()

    def pick(self, ref):
        if ref in (None, "latest"):
            for c in reversed(self.conns):
                if not c.closed:
                    return c
            return None
        try:
            cid = int(ref)
        except (TypeError, ValueError):
            return None
        for c in self.conns:
            if c.id == cid:
                return c
        return None


def str_payload(text):
    raw = text.encode("utf-8")
    return struct.pack(">H", len(raw)) + raw


async def dispatch(mstate, cmd):
    name = cmd.get("cmd")
    if name == "status":
        return {"ok": True, "conns": [c.status() for c in mstate.conns], "latest": mstate.pick("latest").id if mstate.pick("latest") else None}
    c = mstate.pick(cmd.get("conn", "latest"))
    if name == "frames":
        out = [c] if c else [x for x in mstate.conns if not x.closed]
        frames = []
        for cc in out:
            frames.extend(cc.frames)
        n = int(cmd.get("n", 20))
        return {"ok": True, "frames": frames[-n:]}
    if c is None:
        return {"ok": False, "error": "no game connection (open the game, log in, enter a world; PCAPdroid started?)"}
    try:
        if name in ("npcs", "players"):
            table = c.npcs if name == "npcs" else c.players
            sx, sy = c.self_pos or (None, None)
            radius = float(cmd["radius"]) if cmd.get("radius") not in (None, "") else None
            limit = int(cmd.get("limit", 30))
            q = str(cmd.get("q") or "").lower()
            out = []
            for e in table.values():
                if "x" not in e:
                    continue
                d = None
                if sx is not None:
                    d = ((e["x"] - sx) ** 2 + (e["y"] - sy) ** 2) ** 0.5
                if radius is not None and d is not None and d > radius:
                    continue
                if q and q not in str(e.get("name", "")).lower():
                    continue
                out.append(dict(id=e["id"], type=e.get("type"), name=e.get("name"),
                                x=e["x"], y=e["y"], hp=e.get("hp"),
                                dist=None if d is None else round(d, 1),
                                detail=({k: e.get(k) for k in ("tag", "vis", "state", "c1", "c2", "model", "gear", "gear2", "badges", "flags")}
                                        if e.get("name") is not None else None)))
            out.sort(key=lambda z: (z["dist"] is None, z["dist"] or 0))
            return {"ok": True, "self": c.self_pos, "total": len(table), "count": len(out), name: out[:limit]}
        if name == "plain":
            import re as _re
            n = int(cmd.get("n", 20))
            out = []
            for r in c.frames[-500:]:
                p = r.get("payload") or ""
                try:
                    b = bytes.fromhex(p.replace("...", ""))
                except Exception:
                    continue
                txt = _re.findall(rb"[\x20-\x7e]{3,}", b)
                if txt:
                    out.append(dict(t=round(r["t"], 2), dir=r["dir"], op=r["op"], len=r["len"],
                                    text=[t.decode("utf-8", "replace") for t in txt]))
            return {"ok": True, "plain": out[-n:]}
        if name == "inv":
            if c.inv is None:
                return {"ok": False, "error": "no S2C 500 received yet"}
            items = [{"slot": s, "item": it["item"], "amount": it["amount"]} for s, it in sorted(c.inv["items"].items())]
            return {"ok": True, "slots": c.inv["slots"], "count": len(items), "items": items,
                    "v": c.inv["v"], "c": c.inv["c"]}
        if name == "boost":
            ns8 = c.kv.get(8, {})
            giver = ns8.get(1)
            label = ns8.get(11)
            disabled = c.kv.get(8, {}).get(2)
            upd = [{"t": round(t, 1), "ns": ns, "key": k, "v": v} for (t, ns, k, v) in c.boost_updates[-10:]]
            return {"ok": True, "conn": c.id, "giver": giver,
                    "boost": parse_boost_label(label) if isinstance(label, str) else None,
                    "boost_disabled": disabled, "kv8": ns8, "updates": upd,
                    "source": "S2C 940 (ns=8, key=11) realtime broadcast"}
        if name == "where":
            return {"ok": True, "conn": c.id, "active": c.active, "self_id": c.self_id,
                    "self_pos": c.self_pos, "self_srv_pos": c.self_srv_pos,
                    "npcs": len(c.npcs), "players": len(c.players),
                    "parse_err": c.parse_err, "walk_info": c.walk_info}
        if name == "target":
            typ = 0 if cmd.get("type") == "player" else 1
            payload = bytes([typ]) + struct.pack(">i", int(cmd["id"]))
            n = await c.inject("c2s", 420, payload)
            return {"ok": True, "sent": n, "what": "op420 target type=%s id=%s" % (cmd.get("type", "npc"), cmd["id"])}
        if name == "clear":
            n = await c.inject("c2s", 420, bytes([0]) + struct.pack(">i", -1))
            return {"ok": True, "sent": n, "what": "op420 clear target"}
        if name in ("tele", "pos"):
            payload = struct.pack(">2f", float(cmd["x"]), float(cmd["y"]))
            n = await c.inject("c2s", 100, payload)
            return {"ok": True, "sent": n, "what": "op100 position (%s, %s)" % (cmd["x"], cmd["y"])}
        if name == "walkto":
            if c.walk_task and not c.walk_task.done():
                c.walk_task.cancel()
            c.walk_info = None
            c.walk_task = asyncio.create_task(c.walk_to(
                float(cmd["x"]), float(cmd["y"]),
                step=float(cmd.get("step", 2.7)), interval=float(cmd.get("interval", 0.05)),
                max_seconds=float(cmd.get("max_seconds", 20.0))))
            return {"ok": True, "what": "walkto (%s, %s) step=%s interval=%s" % (
                cmd["x"], cmd["y"], cmd.get("step", 2.7), cmd.get("interval", 0.05))}
        if name == "move":
            n = await c.inject("c2s", 105, bytes([int(cmd.get("dir", 0))]))
            return {"ok": True, "sent": n, "what": "op105 move dir=%s" % cmd.get("dir", 0)}
        if name == "cmd":
            n = await c.inject("c2s", 9001, str_payload(str(cmd["text"])))
            return {"ok": True, "sent": n, "what": "op9001 cmd %r" % cmd["text"]}
        if name == "say":
            text = str(cmd["text"])[:100]
            n = await c.inject("c2s", 605, str_payload(text))
            return {"ok": True, "sent": n, "what": "op605 chat %r" % text}
        if name == "claim":
            n = await c.inject("c2s", 8, b"")
            return {"ok": True, "sent": n, "what": "op8 claim daily"}
        if name == "inject":
            direction = cmd.get("dir", "c2s")
            op = int(cmd["op"])
            payload = bytes.fromhex(cmd.get("payload", ""))
            n = await c.inject(direction, op, payload)
            return {"ok": True, "sent": n, "what": "%s op%d len=%d" % (direction, op, len(payload))}
        return {"ok": False, "error": "unknown command %r" % (name,)}
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}


# ---- SOCKS5 ---------------------------------------------------------------

async def socks_pipe(reader, writer, transform, direction_tag=None):
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            if transform is not None:
                data = transform(data)
            if data:
                writer.write(data)
                await writer.drain()
    except (ConnectionError, asyncio.CancelledError, OSError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def socks_raw_relay(cr, cw, ur, uw, pre=b""):
    if pre:
        uw.write(pre)
        await uw.drain()
    await asyncio.gather(socks_pipe(cr, uw, None), socks_pipe(ur, cw, None))


async def handle_socks(cr, cw, mstate):
    game_task = None
    try:
        hdr = await asyncio.wait_for(cr.readexactly(2), 10)
        if hdr[0] != 5:
            cw.close()
            return
        await cr.readexactly(hdr[1])
        cw.write(b"\x05\x00")
        await cw.drain()
        req = await asyncio.wait_for(cr.readexactly(4), 10)
        if req[0] != 5:
            cw.close()
            return
        cmd, atyp = req[1], req[3]
        if atyp == 1:
            host = socket.inet_ntoa(await cr.readexactly(4))
        elif atyp == 3:
            ln = (await cr.readexactly(1))[0]
            host = (await cr.readexactly(ln)).decode("utf-8", "replace")
        elif atyp == 4:
            host = socket.inet_ntop(socket.AF_INET6, await cr.readexactly(16))
        else:
            cw.write(b"\x05\x08\x00\x01" + b"\x00" * 6)
            await cw.drain()
            cw.close()
            return
        port = struct.unpack(">H", await cr.readexactly(2))[0]
        if cmd != 1:
            cw.write(b"\x05\x07\x00\x01" + b"\x00" * 6)
            await cw.drain()
            cw.close()
            return
        try:
            ur, uw = await asyncio.open_connection(host, port)
        except OSError as e:
            print("socks upstream fail %s:%s: %s" % (host, port, e), flush=True)
            cw.write(b"\x05\x05\x00\x01" + b"\x00" * 6)
            await cw.drain()
            cw.close()
            return
        cw.write(b"\x05\x00\x00\x01" + b"\x00" * 4 + struct.pack(">H", 0))
        await cw.drain()
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, OSError):
        try:
            cw.close()
        except Exception:
            pass
        return

    pre = b""
    while len(pre) < 6:
        try:
            chunk = await asyncio.wait_for(cr.read(4096), 1.5)
        except asyncio.TimeoutError:
            break
        if not chunk:
            break
        pre += chunk
    is_game = False
    if len(pre) >= 6:
        (flen,) = struct.unpack(">I", pre[:4])
        (fop,) = struct.unpack(">H", pre[4:6])
        if 2 <= flen <= MAX_FRAME and fop == OP_HELLO:
            is_game = True
    if not is_game:
        await socks_raw_relay(cr, cw, ur, uw, pre=pre)
        return

    conn = mstate.new_conn(host, port, cw, uw)
    print("game conn=%d -> %s:%s (MITM)" % (conn.id, host, port), flush=True)

    async def client_to_server():
        try:
            if pre:
                uw.write(conn.relay_c2s(pre))
                await uw.drain()
            while True:
                data = await cr.read(65536)
                if not data:
                    break
                payload = conn.relay_c2s(data)
                if payload:
                    uw.write(payload)
                    await uw.drain()
        except (ConnectionError, OSError, ValueError, asyncio.CancelledError):
            pass
        finally:
            try:
                uw.close()
            except Exception:
                pass

    async def server_to_client():
        try:
            while True:
                data = await ur.read(65536)
                if not data:
                    break
                payload = conn.relay_s2c(data)
                if payload:
                    cw.write(payload)
                    await cw.drain()
        except (ConnectionError, OSError, ValueError, asyncio.CancelledError):
            pass
        finally:
            try:
                cw.close()
            except Exception:
                pass

    game_task = asyncio.gather(client_to_server(), server_to_client())
    try:
        await game_task
    finally:
        conn.closed = True
        print("game conn=%d closed" % conn.id, flush=True)


async def handle_ctl(cr, cw, mstate):
    try:
        line = await asyncio.wait_for(cr.readline(), 10)
        if not line:
            cw.close()
            return
        cmd = json.loads(line.decode("utf-8"))
        resp = await dispatch(mstate, cmd)
        cw.write((json.dumps(resp, default=str) + "\n").encode("utf-8"))
        await cw.drain()
    except Exception as e:
        try:
            cw.write((json.dumps({"ok": False, "error": str(e)}) + "\n").encode("utf-8"))
            await cw.drain()
        except Exception:
            pass
    finally:
        try:
            cw.close()
        except Exception:
            pass


async def amain(args):
    mstate = MitmState(args.log)
    sh, sp = args.socks.rsplit(":", 1)
    ch, cp = args.ctl.rsplit(":", 1)

    async def on_socks(cr, cw):
        await handle_socks(cr, cw, mstate)

    async def on_ctl(cr, cw):
        await handle_ctl(cr, cw, mstate)

    socks_srv = await asyncio.start_server(on_socks, sh, int(sp))
    ctl_srv = await asyncio.start_server(on_ctl, ch, int(cp))
    print("SOCKS5 listening on %s, control on %s, log=%s" % (args.socks, args.ctl, args.log), flush=True)
    async with socks_srv:
        async with ctl_srv:
            await asyncio.gather(socks_srv.serve_forever(), ctl_srv.serve_forever())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socks", default="0.0.0.0:8050", help="SOCKS5 listen address (PCAPdroid points here)")
    ap.add_argument("--ctl", default="127.0.0.1:8061", help="JSON control listen address")
    ap.add_argument("--log", default=os.path.join(HERE, "mitm_session.jsonl"))
    args = ap.parse_args()
    try:
        asyncio.run(amain(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
