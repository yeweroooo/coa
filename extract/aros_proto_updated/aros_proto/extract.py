import re, json, os, sys
SRC = '/home/claude/jout2/sources'
NET = SRC + '/com/bitgate/curseofaros/net'
MSG = NET + '/messages'

# ---------- opcode registry (net/d.java) ----------
d_src = open(NET + '/d.java').read()
group = None
ops = {}   # id -> dict
for line in d_src.splitlines():
    m = re.match(r'\s+public static class (\w+) \{', line)
    if m:
        g = m.group(1)
        group = 'd' if g == 'C0195d' else g
        continue
    m = re.search(r'public static final com\.bitgate\.curseofaros\.net\.d (\w+) = com\.bitgate\.curseofaros\.net\.d\.k\((\d+), (true|false), (null|new com\.bitgate\.curseofaros\.net\.messages\.(\w+)\(\))\)(\.d\(\))?;', line)
    if m and group:
        field, oid, to_server, _, handler, quiet = m.groups()
        oid = int(oid)
        ops[oid] = dict(id=oid, group=group, field=field,
                        to_server=(to_server == 'true'),
                        handler=handler, quiet=bool(quiet))
print('opcodes parsed:', len(ops), file=sys.stderr)
by_ref = {(o['group'], o['field']): o for o in ops.values()}

READ = [
 (r'\.readInt\(\)', 'i32'), (r'\.readUnsignedShort\(\)', 'u16'), (r'\.readShort\(\)', 'i16'),
 (r'\.readUnsignedByte\(\)', 'u8'), (r'\.readByte\(\)', 'i8'), (r'\.readBoolean\(\)', 'bool'),
 (r'\.readFloat\(\)', 'f32'), (r'\.readLong\(\)', 'i64'), (r'\.readDouble\(\)', 'f64'),
 (r'net\.c\.a\(\w+\)', 'str'), (r'net\.c\.b\(\w+\)', 'vec2'), (r'net\.c\.c\(\w+, ', 'vec2'),
 (r'\.readBytes\(', 'bytes'), (r'\.readUnsignedMedium\(\)', 'u24'), (r'\.readMedium\(\)', 'i24'),
]
WRITE = [
 (r'\.writeInt\(', 'i32'), (r'\.writeShort\(', 'i16'), (r'\.writeByte\(', 'i8'),
 (r'\.writeBoolean\(', 'bool'), (r'\.writeFloat\(', 'f32'), (r'\.writeLong\(', 'i64'),
 (r'\.writeDouble\(', 'f64'), (r'net\.c\.d\(', 'str'), (r'net\.c\.e\(', 'vec2'),
 (r'net\.c\.f\(', 'vec2'), (r'\.writeBytes\(', 'bytes'),
]

def tokens(text, table):
    hits = []
    for pat, name in table:
        for m in re.finditer(pat, text):
            hits.append((m.start(), name))
    hits.sort()
    return [n for _, n in hits]

def method_body(src, sig_regex):
    m = re.search(sig_regex, src)
    if not m:
        return None
    i = src.index('{', m.end() - 1)
    depth = 0
    for j in range(i, len(src)):
        if src[j] == '{': depth += 1
        elif src[j] == '}':
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    return None

# ---------- handlers ----------
for o in ops.values():
    o['fields'] = None
    o['handler_notes'] = []
    if not o['handler']:
        continue
    p = f"{MSG}/{o['handler']}.java"
    if not os.path.exists(p):
        o['handler_notes'].append('handler source missing'); continue
    src = open(p).read()
    body = method_body(src, r'public void n\(io\.netty\.buffer\.ByteBuf \w+\)')
    if body is None:
        o['handler_notes'].append('no n(ByteBuf) found'); continue
    o['fields'] = tokens(body, READ)
    if re.search(r'\b(for|while) \(', body): o['handler_notes'].append('contains loop')
    if re.search(r'\bif \(', body): o['handler_notes'].append('contains conditional')
    if re.search(r'\bswitch \(', body): o['handler_notes'].append('contains switch')
    if re.search(r'(?<!net\.c\.)\b\w+\.\w+\(\s*byteBuf\w*\s*\)', body.replace('net.c.a(', 'X(')): o['handler_notes'].append('delegates parsing to another method')
    touched = sorted(set(re.findall(r'com\.bitgate\.curseofaros\.((?:engine|ui|actors|data|shop|dev)\.[\w.]+)', src)))
    o['touches'] = [t for t in touched if '$' not in t][:6]

# ---------- senders ----------
senders = {}  # id -> list
sig_re = re.compile(r'^\s{4}(?:public |private |protected )?(?:static )?(?:final )?([\w.<>\[\], ?]+?) (\w+)\(([^)]*)\)\s*(?:throws [\w., ]+)?\s*\{\s*$')
for root, _, files in os.walk(SRC + '/com/bitgate'):
    for fn in files:
        if not fn.endswith('.java'): continue
        path = os.path.join(root, fn)
        lines = open(path).read().split('\n')
        for idx, line in enumerate(lines):
            for m in re.finditer(r'new com\.bitgate\.curseofaros\.net\.k\(com\.bitgate\.curseofaros\.net\.d\.(\w+)\.(\w+), ', line):
                g, f = m.groups()
                g = 'd' if g == 'C0195d' else g
                o = by_ref.get((g, f))
                if not o: continue
                # enclosing method
                meth = None
                for k in range(idx, max(0, idx - 80), -1):
                    sm = sig_re.match(lines[k])
                    if sm:
                        meth = f'{sm.group(2)}({sm.group(3)})'; break
                end = idx
                for k in range(idx, min(len(lines), idx + 60)):
                    end = k
                    if re.search(r'N0\(|writeAndFlush\(', lines[k]) or lines[k] == '    }':
                        break
                block = '\n'.join(lines[idx:end + 1])
                rel = os.path.relpath(path, SRC)
                senders.setdefault(o['id'], []).append(dict(file=rel, line=idx + 1, method=meth, writes=tokens(block, WRITE)))
for oid, lst in senders.items():
    ops[oid]['senders'] = lst

json.dump(sorted(ops.values(), key=lambda x: x['id']), open('/home/claude/work/gen/opcodes_raw.json', 'w'), indent=1)
n_h = sum(1 for o in ops.values() if o['handler'])
n_s = sum(1 for o in ops.values() if o['to_server'])
n_send = sum(1 for o in ops.values() if o.get('senders'))
print(f'handlers={n_h} to_server={n_s} to_server_with_sender_found={n_send}', file=sys.stderr)
