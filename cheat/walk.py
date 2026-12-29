import argparse
import json
import math
import socket
import struct
import time


def ctl(addr, obj):
    host, port = addr.rsplit(":", 1)
    s = socket.create_connection((host, int(port)), timeout=10)
    try:
        s.sendall((json.dumps(obj) + "\n").encode())
        buf = b""
        while True:
            d = s.recv(65536)
            if not d:
                break
            buf += d
            if b"\n" in d:
                break
        return json.loads(buf.decode())
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctl", default="127.0.0.1:8061")
    ap.add_argument("--conn", default="latest")
    ap.add_argument("x", type=float)
    ap.add_argument("y", type=float)
    ap.add_argument("--step", type=float, default=2.7)
    ap.add_argument("--interval", type=float, default=0.05)
    a = ap.parse_args()

    w = ctl(a.ctl, {"cmd": "where", "conn": a.conn})
    if not w.get("ok"):
        raise SystemExit("no conn: %s" % w)
    sid = w["self_id"]
    sx, sy = w["self_pos"]
    print("start self_id=%d pos=(%.2f, %.2f) srv_pos=%s" % (sid, sx, sy, w.get("self_srv_pos")))

    x, y = sx, sy
    n = 0
    while math.hypot(a.x - x, a.y - y) > 1e-4:
        d = math.hypot(a.x - x, a.y - y)
        k = min(1.0, a.step / d)
        x += (a.x - x) * k
        y += (a.y - y) * k
        r = ctl(a.ctl, {"cmd": "inject", "conn": a.conn, "dir": "c2s", "op": 100,
                        "payload": struct.pack(">2f", x, y).hex()})
        if not r.get("ok"):
            raise SystemExit("inject failed: %s" % r)
        n += 1
        time.sleep(a.interval)
    r = ctl(a.ctl, {"cmd": "inject", "conn": a.conn, "dir": "c2s", "op": 100,
                    "payload": struct.pack(">2f", a.x, a.y).hex()})
    n += 1
    print("sent %d op100 steps to (%.2f, %.2f)" % (n, a.x, a.y))
    time.sleep(0.8)
    f = ctl(a.ctl, {"cmd": "frames", "conn": a.conn, "n": 80})
    sb = struct.pack(">i", sid).hex()
    s2c = [fr for fr in f["frames"] if fr["dir"] == "S2C" and fr["op"] == 102 and (fr.get("payload") or "").startswith(sb)]
    for fr in s2c:
        p = bytes.fromhex(fr["payload"].replace("...", ""))
        if len(p) >= 12:
            ex, ey = struct.unpack_from(">ff", p, 4)
            print("S2C102 self at (%.2f, %.2f) t=%.2f" % (ex, ey, fr["t"]))
    if not s2c:
        print("no S2C 102 for self in last 80 frames")
    w2 = ctl(a.ctl, {"cmd": "where", "conn": a.conn})
    print("now:", json.dumps({k: w2.get(k) for k in ("self_pos", "self_srv_pos", "walk_info")}))


if __name__ == "__main__":
    main()
