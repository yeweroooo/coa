#!/usr/bin/env python3
"""Exact World Boost status for the CURRENT world/connection.

State is keyed per World (see boost_watch.py). Expiry is bracketed to sub-second
width from S2C 940 ns8 key11 labels and aligned to server clock via S2C 417.

    python3 boost_now.py            # current world status
    python3 boost_now.py --watch    # refresh every second
"""
import argparse
import json
import os
import re
import struct
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "mitm_session.jsonl")
STATE = "/home/adit/.hermes/cache/scratch/boost_watch.json"


def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}


def latest_skew():
    try:
        size = os.path.getsize(LOG)
    except OSError:
        return 0.0
    skew = None
    with open(LOG, "rb") as f:
        f.seek(max(0, size - 40_000_000))
        for line in f:
            if b'"op": 417' not in line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("dir") != "S2C" or r.get("payload", "").endswith("..."):
                continue
            b = bytes.fromhex(r["payload"])
            if len(b) < 16:
                continue
            cli, srv = struct.unpack_from(">QQ", b, 0)
            if srv:
                skew = srv / 1000.0 - r["t"]
    return skew if skew is not None else 0.0


def latest_conn():
    try:
        with open(LOG, "rb") as f:
            f.seek(max(0, os.path.getsize(LOG) - 200000))
            conn = None
            for line in f:
                if b'"conn":' in line:
                    try:
                        conn = json.loads(line).get("conn", conn)
                    except Exception:
                        pass
            return conn
    except Exception:
        return None


def fmt_rem(sec):
    sec = int(sec)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return "%s%02dm%02ds" % (("%dh " % h) if h else "", m, s)


def show():
    st = load_state()
    cur = latest_conn()
    world = (st.get("conn_world") or {}).get(str(cur))
    print("conn %s | %s" % (cur, world or "world belum dikenali"))
    w = (st.get("worlds") or {}).get(world) if world else None
    if not w:
        print("boost    : TIDAK ADA data boost untuk world ini")
        return
    if w.get("announce"):
        print("announce :", w["announce"].strip()[:150])
    if not w.get("label") and not (w.get("low") and w.get("high")):
        print("boost    : tidak ada S2C 940 ns8 key11 / label boost di world ini (klik tombol boost info untuk fetch)")
        return
    label = w.get("label") or ""
    giver = w.get("giver") or "?"
    low, high = w.get("low"), w.get("high")
    skew = latest_skew()
    now_srv = time.time() + skew
    m = re.search(r"\+(\d+)%", label)
    print("boost    : +%s%% XP | giver: %s" % (m.group(1) if m else "?", giver))
    if not (low and high and high >= low):
        print("expiry   : belum diukur (perlu klik saat menit turun)")
        return
    exp = (low + high) / 2
    print("expires  : %s.%03d WIB  (window %s.%03d .. %s.%03d, width %.2fs)" % (
        time.strftime("%H:%M:%S", time.localtime(exp)), int((exp % 1) * 1000),
        time.strftime("%H:%M:%S", time.localtime(low)), int((low % 1) * 1000),
        time.strftime("%H:%M:%S", time.localtime(high)), int((high % 1) * 1000),
        high - low))
    rem = exp - now_srv
    if rem <= 0:
        print("remaining: EXPIRED (server clock %s)" % time.strftime("%H:%M:%S", time.localtime(now_srv)))
    else:
        print("remaining: %s (server clock %s)" % (fmt_rem(rem), time.strftime("%H:%M:%S", time.localtime(now_srv))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", action="store_true")
    a = ap.parse_args()
    while True:
        show()
        if not a.watch:
            break
        print("-" * 50)
        time.sleep(1)


if __name__ == "__main__":
    main()
