import json
import math
import struct
import collections

SELF = 4700052


def parse101(p):
    b = bytes.fromhex(p)
    o = 0
    n = b[o]
    o += 1
    views = []
    for _ in range(n):
        if o + 12 > len(b):
            break
        eid, x, y = struct.unpack_from(">iff", b, o)
        o += 12
        views.append((eid, round(x, 1), round(y, 1)))
    ents = []
    while o + 10 <= len(b):
        eid, flag = struct.unpack_from(">iB", b, o)
        o += 5
        t = b[o]
        o += 1
        if t >= 0x80:
            t = (t - 0x80) | (b[o] << 7)
            o += 1
        if o + 8 > len(b):
            break
        x, y = struct.unpack_from(">ff", b, o)
        o += 8
        ents.append((eid, t, round(x, 1), round(y, 1), flag))
    return n, views, ents, o, len(b)


frames = [json.loads(l) for l in open("mitm_session.jsonl") if '"op": 101' in l]
latest = None
for r in reversed(frames):
    p = r["payload"]
    if "..." in p:
        continue
    try:
        n, views, ents, o, ln = parse101(p)
    except Exception:
        continue
    if o == ln and ents:
        latest = (n, views, ents, o, ln)
        break

if latest:
    n, views, ents, o, ln = latest
    print("parsed full frame: views=%d entities=%d len=%d" % (n, len(ents), ln))
    print("views:", views[:5])
    me = [e for e in ents if e[0] == SELF]
    print("self:", me)
    me_x, me_y = (me[0][2], me[0][3]) if me else (4593.5, 4650.4)
    print("types:", collections.Counter(e[1] for e in ents))
    dist = sorted(ents, key=lambda e: (e[2] - me_x) ** 2 + (e[3] - me_y) ** 2)
    print("nearest 20:")
    for e in dist[:20]:
        d = math.hypot(e[2] - me_x, e[3] - me_y)
        print(" id=%d (0x%x) type=%d pos=(%s,%s) flag=%d dist=%.1f" % (
            e[0], e[0], e[1], e[2], e[3], e[4], d))
else:
    print("no full 101 frame parsed")
