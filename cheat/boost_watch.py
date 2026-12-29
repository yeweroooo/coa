#!/usr/bin/env python3
"""World-keyed World Boost state from S2C traffic (607/920/940/417).

Each S2C 940 ns8 key11 label "Lm" at server time t bounds that world's expiry E:
    t + L*60 <= E < t + (L+1)*60          (server floors remaining minutes)
The state is keyed by World (from "playing on World N" logins), so switching
worlds never reuses another world's expiry.

    python3 boost_watch.py                # watch live log
    python3 boost_watch.py --from-log 0   # replay whole log first, then watch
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


def parse_kv(data, off):
    if len(data) >= off + 2:
        n = struct.unpack_from(">H", data, off)[0]
        s = data[off + 2:off + 2 + n]
        if 0 < n <= 512 and len(s) == n:
            try:
                return s.decode("utf-8")
            except Exception:
                pass
    return data[off:].hex()


def label_minutes(label):
    m = re.search(r"Time left:\s*\[[^\]]*\](.*?)\[", label or "")
    if not m:
        return None
    secs = 0
    for num, unit in re.findall(r"(\d+)\s*([dhms])", m.group(1)):
        secs += int(num) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
    return secs // 60 if secs % 60 == 0 else secs / 60.0


def fresh_state():
    return {"skew": 0.0, "conn_world": {}, "worlds": {}}


def load():
    try:
        st = json.load(open(STATE))
        if "worlds" in st and "conn_world" in st:
            return st
    except Exception:
        pass
    return fresh_state()


def world_state(st, world):
    return st["worlds"].setdefault(world, {
        "low": 0.0, "high": 0.0, "label": None, "giver": None,
        "last_label_t": None, "seen": {}, "announce": None})


def apply(st, row):
    """Feed one log row. Returns observation dict when a key11 label was applied."""
    if row.get("dir") != "S2C":
        return None
    conn = row.get("conn")
    h = row.get("payload", "")
    if h.endswith("..."):
        return None
    try:
        b = bytes.fromhex(h)
    except Exception:
        return None
    op = row.get("op")
    if op == 607:
        if b"playing on World" in b:
            m = re.search(rb"playing on (World \d+)", b)
            if m:
                st["conn_world"][str(conn)] = m.group(1).decode()
        if b"XP boost active" in b or b"World Boost" in b:
            world = st["conn_world"].get(str(conn)) or ("conn%s" % conn)
            w = world_state(st, world)
            w["announce"] = b.decode("utf8", "replace")
            w["announce_t"] = row["t"] + st.get("skew", 0.0)
            w["_obs"] = True
        return None
    if op == 417 and len(b) >= 16:
        cli, srv = struct.unpack_from(">QQ", b, 0)
        if cli > 0 and srv > 0:
            st["skew"] = (srv / 1000.0) - row["t"]
        return None
    if op != 940 or len(b) < 6:
        return None
    ns, key = struct.unpack_from(">HH", b, 0)
    if ns != 8:
        return None
    world = st["conn_world"].get(str(conn)) or ("conn%s" % conn)
    w = world_state(st, world)
    if key == 1:
        w["giver"] = parse_kv(b, 4)
        return None
    if key != 11:
        return None
    n = struct.unpack_from(">H", b, 4)[0]
    label = b[6:6 + n].decode("utf8", "replace")
    srv_t = row["t"] + st.get("skew", 0.0)
    if w.get("label") != label:
        w["label_changed_at"] = time.strftime("%H:%M:%S", time.localtime(srv_t))
    w["label"] = label
    w["last_label_t"] = srv_t
    mins = label_minutes(label)
    if mins is None:
        return None
    lo = srv_t + mins * 60.0
    hi = srv_t + (mins + 1) * 60.0
    if w["low"] == 0 or lo > w["low"]:
        w["low"] = lo
    if w["high"] == 0 or hi < w["high"]:
        w["high"] = hi
    w["seen"][time.strftime("%H:%M:%S", time.localtime(srv_t))] = [label, mins, round(srv_t, 2)]
    return {"world": world, "t": srv_t, "label": label, "mins": mins, "low": w["low"], "high": w["high"]}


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


def report(st, world):
    w = st["worlds"].get(world)
    if not w:
        print("world %s: tidak ada data boost" % world)
        return
    now = time.time() + st.get("skew", 0.0)
    print("world        :", world)
    if w.get("announce"):
        print("announce     :", w["announce"][:120])
    if w.get("label"):
        print("label        :", w["label"].replace("\n", " | "))
    if w.get("giver"):
        print("giver        :", w["giver"])
    lo, hi = w.get("low"), w.get("high")
    if lo and hi and hi >= lo:
        est = (lo + hi) / 2
        print("expiry window: %s .. %s (width %.2fs)" % (
            time.strftime("%H:%M:%S", time.localtime(lo)),
            time.strftime("%H:%M:%S", time.localtime(hi)), hi - lo))
        print("expiry est   : %s.%03d" % (time.strftime("%H:%M:%S", time.localtime(est)),
                                         int((est % 1) * 1000)))
        rem = est - now
        if rem > 0:
            h, r = divmod(int(rem), 3600)
            m, s = divmod(r, 60)
            print("remaining    : %s%02dm%02ds" % (("%dh " % h) if h else "", m, s))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-log", type=float, default=0.0,
                    help="replay last N seconds of log first (0 = whole file)")
    ap.add_argument("--timeout", type=float, default=240.0)
    ap.add_argument("--width", type=float, default=2.0)
    a = ap.parse_args()
    st = load()
    if a.from_log >= 0 and "--from-log" in os.sys.argv:
        t0 = time.time() - a.from_log if a.from_log else 0
        with open(LOG, "rb") as f:
            for line in f:
                if (b'"op": 940' not in line and b'"op": 417' not in line
                        and b'"op": 607' not in line):
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("t", 0) >= t0:
                    apply(st, r)
        json.dump(st, open(STATE, "w"))
        report(st, st["conn_world"].get(str(latest_conn()), "?"))
    pos = os.path.getsize(LOG)
    t_start = time.time()
    print("watching log for 940 ns8 key11 / 607 / 417... Ctrl-C to stop", flush=True)
    try:
        while time.time() - t_start < a.timeout:
            if os.path.getsize(LOG) > pos:
                with open(LOG, "rb") as f:
                    f.seek(pos)
                    for line in f:
                        if (b'"op": 940' not in line and b'"op": 417' not in line
                                and b'"op": 607' not in line):
                            continue
                        try:
                            r = json.loads(line)
                        except Exception:
                            continue
                        obs = apply(st, r)
                        if obs:
                            json.dump(st, open(STATE, "w"))
                            print("[%s] %s label=%s window %s..%s width %.1fs" % (
                                time.strftime("%H:%M:%S", time.localtime(obs["t"])),
                                obs["world"], obs["label"].replace("\n", " | "),
                                time.strftime("%H:%M:%S", time.localtime(obs["low"])),
                                time.strftime("%H:%M:%S", time.localtime(obs["high"])),
                                obs["high"] - obs["low"]), flush=True)
                    json.dump(st, open(STATE, "w"))
                pos = os.path.getsize(LOG)
            w = st["worlds"].get(st["conn_world"].get(str(latest_conn()), ""))
            if w and w.get("high") and w["high"] - w["low"] <= a.width:
                report(st, st["conn_world"].get(str(latest_conn()), "?"))
                break
            time.sleep(0.15)
    except KeyboardInterrupt:
        pass
    report(st, st["conn_world"].get(str(latest_conn()), "?"))


if __name__ == "__main__":
    main()
