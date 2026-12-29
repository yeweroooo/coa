"""Passive decoding TCP proxy for the Curse of Aros game connection (build 1.60.2 protocol).

    python proxy.py --listen 127.0.0.1:21539 --upstream HOST:PORT --log session.jsonl

Bytes are forwarded unchanged in both directions; frames are decoded only for logging.
Point the client at --listen (e.g. with frida/aros_hooks.js, which redirects net.g.g(host, port, world)).
Wire format and cipher: NET_PROTOCOL.md. NOT tested against the live server.
"""
import argparse, asyncio, json, time

from codec import FrameBuffer, Session, decode_payload, opcode_table


def hexcap(b, n=96):
    h = b[:n].hex()
    return h + ("..." if len(b) > n else "")


class Conn:
    def __init__(self, log, cid):
        self.session = Session()
        self.log = log
        self.cid = cid
        self.fb = {"C2S": FrameBuffer(), "S2C": FrameBuffer()}

    def on_frame(self, direction, body):
        try:
            if direction == "S2C":
                op, payload, comp = self.session.decode_s2c(body)
            else:
                op, payload, comp = self.session.decode_c2s(body)
        except Exception as e:
            rec = dict(t=time.time(), conn=self.cid, dir=direction, error=str(e), raw=hexcap(body))
            self._emit(rec, "ERR %s %s" % (direction, e))
            return
        info = opcode_table().get(op)
        rec = dict(t=time.time(), conn=self.cid, dir=direction, op=op, len=len(payload),
                   compressed=comp, cipher=self.session.active,
                   group=info and info["group"], hint=info and info.get("hint"),
                   known_dir=info and info["dir"], payload=hexcap(payload))
        if info and info["dir"] != direction:
            rec["warn"] = "opcode registered for %s but seen as %s (cipher desync or unknown build?)" % (info["dir"], direction)
        dec = decode_payload(op, payload) if direction == "S2C" else None
        if dec is not None:
            rec["decoded"] = dec
        label = (info and info.get("hint") and info["hint"].split(" ")[0]) or (info and "grp-" + info["group"]) or "?"
        self._emit(rec, "%s op=%-5d %-22s len=%d%s" % (direction, op, label, len(payload), " [z]" if comp else ""))

    def _emit(self, rec, line):
        print(line)
        self.log.write(json.dumps(rec, default=str) + "\n")
        self.log.flush()

    def feed(self, direction, data):
        for body in self.fb[direction].feed(data):
            self.on_frame(direction, body)


async def pipe(reader, writer, conn, direction):
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            conn.feed(direction, data)      # decode first so LOGIN_OK re-keys before later frames
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", default="127.0.0.1:21539")
    ap.add_argument("--upstream", required=True, help="host:port of the real game server")
    ap.add_argument("--log", default="session.jsonl")
    a = ap.parse_args()
    lh, lp = a.listen.rsplit(":", 1)
    uh, up = a.upstream.rsplit(":", 1)
    log = open(a.log, "a", encoding="utf-8")
    counter = [0]

    async def handle(cr, cw):
        counter[0] += 1
        conn = Conn(log, counter[0])
        try:
            ur, uw = await asyncio.open_connection(uh, int(up))
        except OSError as e:
            print("upstream connect failed:", e)
            cw.close()
            return
        print("connection %d: client <-> %s:%s" % (conn.cid, uh, up))
        await asyncio.gather(pipe(cr, uw, conn, "C2S"), pipe(ur, cw, conn, "S2C"))
        print("connection %d closed" % conn.cid)

    srv = await asyncio.start_server(handle, lh, int(lp))
    print("listening on %s, upstream %s:%s, log %s" % (a.listen, uh, up, a.log))
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
