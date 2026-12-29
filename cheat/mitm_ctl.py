"""Control CLI for mitm_proxy.py (JSON line over 127.0.0.1:8061)."""
import argparse
import json
import socket
import sys

DEFAULT_CTL = "127.0.0.1:8061"


def send(addr, obj):
    host, port = addr.rsplit(":", 1)
    s = socket.create_connection((host, int(port)), timeout=10)
    try:
        s.sendall((json.dumps(obj) + "\n").encode("utf-8"))
        chunks = []
        while True:
            d = s.recv(65536)
            if not d:
                break
            chunks.append(d)
            if b"\n" in d:
                break
        return json.loads(b"".join(chunks).decode("utf-8"))
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctl", default=DEFAULT_CTL)
    ap.add_argument("--conn", default="latest", help="connection id or 'latest'")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("clear")
    sub.add_parser("claim")
    p = sub.add_parser("target", help="attack NPC/player id (C2S op420)")
    p.add_argument("id", type=int)
    p.add_argument("--player", action="store_true", help="target a player instead of an NPC")
    p = sub.add_parser("tele", help="send C2S op100 position")
    p.add_argument("x", type=float)
    p.add_argument("y", type=float)
    p = sub.add_parser("walk", help="stream op100 steps toward x y (server-accepted walking)")
    p.add_argument("x", type=float)
    p.add_argument("y", type=float)
    p.add_argument("--step", type=float, default=2.7)
    p.add_argument("--interval", type=float, default=0.05)
    p.add_argument("--max-seconds", type=float, default=20.0)
    p = sub.add_parser("cmd", help="send op9001 command string, e.g. 'tele 4600 4500'")
    p.add_argument("text", nargs="+")
    p = sub.add_parser("say", help="send chat op605")
    p.add_argument("text", nargs="+")
    p = sub.add_parser("move", help="send op105 move direction byte")
    p.add_argument("dir", type=int)
    p = sub.add_parser("frames", help="show recent decoded frames")
    p.add_argument("-n", type=int, default=20)
    p = sub.add_parser("plain", help="show raw text frames (chat etc.)")
    p.add_argument("-n", type=int, default=20)
    p = sub.add_parser("npcs", help="list tracked NPCs from S2C op103")
    p.add_argument("--radius", type=float, default=None)
    p.add_argument("--limit", type=int, default=30)
    p.add_argument("--q", default=None)
    p = sub.add_parser("players", help="list tracked players from S2C op101")
    p.add_argument("--radius", type=float, default=None)
    p.add_argument("--limit", type=int, default=30)
    p.add_argument("--q", default=None)
    sub.add_parser("where", help="self id/pos + tracked counts")
    p = sub.add_parser("inject", help="raw inject: dir c2s|s2c, op id, payload hex")
    p.add_argument("dir", choices=["c2s", "s2c"])
    p.add_argument("op", type=int)
    p.add_argument("payload", nargs="?", default="")
    a = ap.parse_args()

    req = {"conn": a.conn}
    name = a.cmd
    if name == "status":
        req["cmd"] = "status"
    elif name in ("clear", "claim"):
        req["cmd"] = name
    elif name == "target":
        req.update(cmd="target", id=a.id, type="player" if a.player else "npc")
    elif name == "tele":
        req.update(cmd="tele", x=a.x, y=a.y)
    elif name == "walk":
        req.update(cmd="walkto", x=a.x, y=a.y, step=a.step, interval=a.interval, max_seconds=a.max_seconds)
    elif name == "cmd":
        req.update(cmd="cmd", text=" ".join(a.text))
    elif name == "say":
        req.update(cmd="say", text=" ".join(a.text))
    elif name == "move":
        req.update(cmd="move", dir=a.dir)
    elif name == "frames":
        req.update(cmd="frames", n=a.n)
    elif name == "plain":
        req.update(cmd="plain", n=a.n)
    elif name in ("npcs", "players"):
        req.update(cmd=name, radius=a.radius, limit=a.limit, q=a.q)
    elif name == "where":
        req["cmd"] = "where"
    elif name == "inject":
        req.update(cmd="inject", dir=a.dir, op=a.op, payload=a.payload)

    print(json.dumps(send(a.ctl, req), indent=2, default=str))


if __name__ == "__main__":
    try:
        main()
    except OSError as e:
        sys.exit("control error (is mitm_proxy.py running?): %s" % e)
