import argparse
import json
import math
import random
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


def mdir(dx, dy):
    deg = math.degrees(math.atan2(dy, dx))
    if deg < 0:
        deg += 360.0
    if 135.0 <= deg <= 225.0:
        return 3
    if deg <= 35.0 or deg >= 315.0:
        return 1
    if 35.0 <= deg <= 135.0:
        return 0
    if 225.0 <= deg <= 315.0:
        return 2
    return 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctl", default="127.0.0.1:8061")
    ap.add_argument("--conn", default="latest")
    ap.add_argument("x", type=float)
    ap.add_argument("y", type=float)
    ap.add_argument("--speed", type=float, default=55.0)
    ap.add_argument("--interval", type=float, default=0.05)
    ap.add_argument("--jitter", type=float, default=0.10)
    ap.add_argument("--s2c", action="store_true", default=True)
    ap.add_argument("--no-s2c", dest="s2c", action="store_false")
    ap.add_argument("--no-c2s-op100", dest="c2s100", action="store_false", default=True)
    ap.add_argument("--dir", type=int, default=None)
    a = ap.parse_args()

    w = ctl(a.ctl, {"cmd": "where", "conn": a.conn})
    if not w.get("ok"):
        raise SystemExit("no conn: %s" % w)
    sid = w["self_id"]
    sx, sy = w["self_pos"]
    print("start self_id=%d pos=(%.2f, %.2f)" % (sid, sx, sy))

    x, y = sx, sy
    sent_x, sent_y = sx, sy
    last_dir = None
    n = 0
    sent = 0
    while math.hypot(a.x - x, a.y - y) > 1e-4:
        dt = max(0.02, a.interval * (1.0 + random.uniform(-a.jitter, a.jitter)))
        spd = a.speed * (1.0 + random.uniform(-0.12, 0.12))
        d = math.hypot(a.x - x, a.y - y)
        step = spd * dt
        k = min(1.0, step / d)
        nx = x + (a.x - x) * k
        ny = y + (a.y - y) * k
        dirv = a.dir if a.dir is not None else mdir(nx - x, ny - y)
        if dirv != last_dir:
            ctl(a.ctl, {"cmd": "inject", "conn": a.conn, "dir": "c2s", "op": 105,
                        "payload": struct.pack(">B", dirv).hex()})
            last_dir = dirv
        if a.c2s100 and (abs(nx - sent_x) > 2.0 or abs(ny - sent_y) > 2.0):
            r = ctl(a.ctl, {"cmd": "inject", "conn": a.conn, "dir": "c2s", "op": 100,
                            "payload": struct.pack(">2f", nx, ny).hex()})
            if not r.get("ok"):
                raise SystemExit("inject failed: %s" % r)
            sent_x, sent_y = nx, ny
            sent += 1
        if a.s2c:
            ctl(a.ctl, {"cmd": "inject", "conn": a.conn, "dir": "s2c", "op": 102,
                        "payload": struct.pack(">iffh", sid, nx, ny, 0).hex()})
        x, y = nx, ny
        n += 1
        time.sleep(dt)
    print("ticks %d, c2s100 sent %d, last_server_pos=(%.2f, %.2f), target=(%.2f, %.2f)" % (
        n, sent, sent_x, sent_y, a.x, a.y))


if __name__ == "__main__":
    main()
