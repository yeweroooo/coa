#!/usr/bin/env python3
"""Extract player detail records (S2C 101 spawn block = k1/b$a) from mitm_session.jsonl."""
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from mitm_proxy import parse_player_packet  # noqa: E402

LOG = os.path.join(HERE, "mitm_session.jsonl")


def hexc(v):
    return None if v is None else "#%06x" % (v & 0xFFFFFF)


def main():
    players = {}
    self_id = None
    self_pos = None
    perr = 0
    with open(LOG) as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("injected"):
                continue
            op = r.get("op")
            d = r.get("dir")
            try:
                b = bytes.fromhex(r.get("payload", ""))
            except Exception:
                continue
            if d == "S2C" and op == 101:
                try:
                    parse_player_packet(players, b)
                except Exception:
                    perr += 1
            elif d == "S2C" and op == 102 and len(b) >= 12:
                eid = struct.unpack_from(">i", b)[0]
                x, y = struct.unpack_from(">ff", b, 4)
                if eid in players:
                    players[eid]["x"], players[eid]["y"] = round(x, 2), round(y, 2)
            elif d == "C2S" and op == 100 and len(b) >= 8:
                x, y = struct.unpack_from(">2f", b)
                self_pos = (round(x, 2), round(y, 2))
            if self_id is None and r.get("self_id"):
                self_id = r["self_id"]

    rows = []
    for e in players.values():
        if e.get("name") is None:
            continue
        dist = None
        if self_pos and "x" in e:
            dist = round(((e["x"] - self_pos[0]) ** 2 + (e["y"] - self_pos[1]) ** 2) ** 0.5, 1)
        rows.append((dist, e))
    rows.sort(key=lambda z: (z[0] is None, z[0] or 0))

    print("players with detail: %d / %d  parse_err=%d  self_pos=%s" % (len(rows), len(players), perr, self_pos))
    for dist, e in rows[:30]:
        gear = {str(k): v for k, v in (e.get("gear") or {}).items() if v}
        gear2 = {str(k): v for k, v in (e.get("gear2") or {}).items() if v} if e.get("gear2") else {}
        print("- id=%s name=%r tag=%s model=%s state=%s vis=%s colors=%s/%s flags=%s dist=%s pos=(%s,%s)" % (
            e["id"], e.get("name"), e.get("tag"), e.get("model"), e.get("state"), e.get("vis"),
            hexc(e.get("c1")), hexc(e.get("c2")), e.get("flags"), dist, e.get("x"), e.get("y")))
        print("    gear=%s gear2=%s badges=%s" % (gear, gear2 or "-", e.get("badges") or "-"))


if __name__ == "__main__":
    main()
