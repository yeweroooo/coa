/*
 * Curse of Aros (com.bitgate.curseofaros) 1.60.2 cheat agent for Frida.
 *
 * Class/method/field names below are the real DEX names (verified against smali
 * from the 1.60.2 APK). NOTE: jadx sources rename fields (f16780a etc.); the real
 * dex names are short (a, b, c ...), which is what Frida needs.
 *
 * NOT yet run on a live device. Static verification: every call below was read
 * out of the disassembled client; live behaviour (server acceptance) is untested.
 *
 * Usage:
 *   frida -U -f com.bitgate.curseofaros -l aros_cheat.js
 *   (or attach with cheat_cli.py, which drives the rpc.exports below)
 *
 * rpc exports:
 *   ping, state, npcs, players, teleport, tpnpc, attack, clear, walk, stop,
 *   speed, claim, chat, cmd, farm, pktlog
 */
'use strict';

const P = 'com.bitgate.curseofaros.';
const TILE = 16.0;

let G = null;          // cached Java class wrappers
let _fields = {};      // cached reflected Field objects, keyed cls#name

let pktOn = false;
let pktHooked = false;

let farm = null;
let farmTimer = null;
let farmWalkActive = false;
let farmWalkId = -1;
let lastTargetId = -1;
let lastTargetAt = 0;
let lastFarmErr = '';

function log(msg) { send({ type: 'log', msg: String(msg) }); }

function init() {
  if (G) return;
  G = {
    NetG: Java.use(P + 'net.g'),
    L: Java.use(P + 'actors.l'),
    J: Java.use(P + 'actors.j'),
    E: Java.use(P + 'actors.e'),
    W: Java.use(P + 'engine.w'),
    V2: Java.use('com.badlogic.gdx.math.Vector2')
  };
}

function getField(clsName, name) {
  const key = clsName + '#' + name;
  let f = _fields[key];
  if (!f) {
    const C = Java.use(clsName);
    f = C.class.getDeclaredField(name);
    f.setAccessible(true);
    _fields[key] = f;
  }
  return f;
}
function fget(obj, clsName, name) { return getField(clsName, name).get(obj); }
function fset(obj, clsName, name, val) { getField(clsName, name).set(obj, val); }

function getScreen() {
  const sc = G.W.c.value;
  if (!sc) throw new Error('game screen singleton is null');
  return sc;
}

function getM() {
  const m = fget(getScreen(), P + 'engine.screens.c', 'g');
  if (!m) throw new Error('entity manager is null (not in a world/map yet)');
  return m;
}

function getMe() {
  const me = G.L.l1.value;
  if (!me) throw new Error('local player is null (not in a world/map yet)');
  return me;
}

function readNpcsRaw() {
  const m = getM();
  const arr = fget(m, P + 'net.m', 'b');
  if (!arr) return [];
  const size = fget(arr, 'com.badlogic.gdx.utils.b', 'b') | 0;
  const items = fget(arr, 'com.badlogic.gdx.utils.b', 'a');
  const out = [];
  for (let i = 0; i < size; i++) {
    const raw = items[i];
    if (raw === null || raw === undefined) continue;
    let n;
    try { n = Java.cast(raw, G.J); } catch (e) { continue; }
    const x = n.getX();
    const y = n.getY();
    out.push({
      id: fget(n, P + 'actors.j', 'Y') | 0,
      type: fget(n, P + 'actors.j', 'F0') | 0,
      x: x,
      y: y,
      tilex: Math.floor(x / TILE),
      tiley: Math.floor(y / TILE),
      range: n.q1()
    });
  }
  return out;
}

function readPlayersRaw() {
  const m = getM();
  const list = fget(m, P + 'net.m', 'a');
  const out = [];
  if (!list) return out;
  const n = list.size();
  for (let i = 0; i < n; i++) {
    const raw = list.get(i);
    if (!raw) continue;
    let p;
    try { p = Java.cast(raw, G.L); } catch (e) { continue; }
    const x = p.getX();
    const y = p.getY();
    out.push({
      id: p.S1() | 0,
      name: '' + p.Q1(),
      x: x,
      y: y,
      tilex: Math.floor(x / TILE),
      tiley: Math.floor(y / TILE)
    });
  }
  return out;
}

function setWalk(me, x, y) {
  if (x === null || x === undefined) {
    fset(me, P + 'actors.l', 'H0', null);
    return;
  }
  fset(me, P + 'actors.l', 'H0', G.V2.$new(x, y));
}

function teleport(x, y) {
  const me = getMe();
  x = +x; y = +y;
  if (!isFinite(x) || !isFinite(y)) throw new Error('bad coordinates');
  me.k2(x, y);          // setPosition + clears walk target & velocity
  G.NetG.K0(x, y);      // send op 100 POSITION right away
  return {
    x: me.getX(), y: me.getY(),
    tilex: Math.floor(me.getX() / TILE), tiley: Math.floor(me.getY() / TILE)
  };
}

function tpnpc(id) {
  id = id | 0;
  const npcs = readNpcsRaw();
  let t = null;
  for (let i = 0; i < npcs.length; i++) if (npcs[i].id === id) { t = npcs[i]; break; }
  if (!t) throw new Error('npc id not found nearby: ' + id);
  const off = Math.max(8.0, (t.range || 0) * 0.6);
  const r = teleport(t.x - off, t.y);
  return { npc: t, teleportedTo: r };
}

function attack(id, kind) {
  id = id | 0;
  const en = (kind === 'player') ? G.E.b.value : G.E.c.value;
  G.NetG.t0(id, en);
  return { sent: 't0', targetId: id, kind: kind === 'player' ? 'player' : 'npc' };
}

function clear() {
  G.NetG.K();
  lastTargetId = -1;
  return { sent: 'K (clear projectile target)' };
}

function stop() {
  const r = farmControl(false, null);
  try { const me = getMe(); setWalk(me, null); } catch (e) {}
  try { G.NetG.K(); } catch (e) {}
  return { stopped: true, farm: r };
}

function speed(mult) {
  const me = getMe();
  mult = +mult;
  if (!isFinite(mult)) throw new Error('bad multiplier');
  me.b2(mult);          // X = 50 * mult, Y = mult
  return { speedMultiplier: mult, X: fget(me, P + 'actors.l', 'X') };
}

function claim() {
  G.NetG.J();           // claim daily reward
  return { sent: 'J (claim daily reward)' };
}

function chat(text) {
  G.NetG.H('' + text);
  return { sent: 'H', chars: ('' + text).length };
}

function cmd(text) {
  G.NetG.N('' + text);  // op 9001 string command channel (e.g. "tele x y")
  return { sent: 'N', command: '' + text };
}

function state() {
  const me = getMe();
  let m = null;
  try { m = getM(); } catch (e) {}
  let npcsN = 0, playersN = 0;
  try { npcsN = readNpcsRaw().length; } catch (e) {}
  try { playersN = readPlayersRaw().length; } catch (e) {}
  return {
    me: {
      id: me.S1() | 0,
      name: '' + me.Q1(),
      x: me.getX(), y: me.getY(),
      tilex: Math.floor(me.getX() / TILE), tiley: Math.floor(me.getY() / TILE),
      speedX: fget(me, P + 'actors.l', 'X')
    },
    npcs: npcsN,
    players: playersN,
    farm: farm ? { on: true, radius: farm.radius, walk: farm.walk, types: farm.types, pad: farm.pad } : { on: false }
  };
}

function npcs(radius) {
  const me = getMe();
  const mx = me.getX(), my = me.getY();
  let list = readNpcsRaw();
  for (let i = 0; i < list.length; i++) {
    const dx = list[i].x - mx, dy = list[i].y - my;
    list[i].dist = Math.sqrt(dx * dx + dy * dy);
  }
  if (radius !== undefined && radius !== null) {
    const r = +radius;
    list = list.filter(function (n) { return n.dist <= r; });
  }
  list.sort(function (a, b) { return a.dist - b.dist; });
  return {
    me: { x: mx, y: my, tilex: Math.floor(mx / TILE), tiley: Math.floor(my / TILE) },
    count: list.length,
    npcs: list
  };
}

function players() {
  const me = getMe();
  const myId = me.S1() | 0;
  const all = readPlayersRaw().filter(function (p) { return p.id !== myId; });
  return { count: all.length, players: all };
}

function farmControl(on, opts) {
  if (farmTimer) { clearInterval(farmTimer); farmTimer = null; }
  farm = null;
  farmWalkActive = false;
  farmWalkId = -1;
  lastTargetId = -1;
  lastFarmErr = '';
  if (!on) return { on: false };
  const o = opts || {};
  farm = {
    radius: +(o.radius || 800),
    walk: o.walk !== false,
    types: Array.isArray(o.types) && o.types.length ? o.types.map(function (v) { return v | 0; }) : null,
    pad: (o.pad === undefined || o.pad === null) ? 6 : +o.pad,
    reassertMs: +(o.reassertMs || 1500),
    intervalMs: Math.max(50, +(o.intervalMs || 200))
  };
  farmTimer = setInterval(function () { Java.perform(tickFarm); }, farm.intervalMs);
  return { on: true, opts: farm };
}

function tickFarm() {
  if (!farm) return;
  try {
    const me = getMe();
    const mx = me.getX(), my = me.getY();
    const list = readNpcsRaw();
    let best = null, bestD = 1e18;
    for (let i = 0; i < list.length; i++) {
      const n = list[i];
      if (farm.types && farm.types.indexOf(n.type) === -1) continue;
      const dx = n.x - mx, dy = n.y - my;
      const d = Math.sqrt(dx * dx + dy * dy);
      if (d < bestD) { best = n; bestD = d; }
    }
    if (!best || bestD > farm.radius) {
      if (farmWalkActive) { setWalk(me, null); farmWalkActive = false; farmWalkId = -1; }
      if (lastTargetId !== -1) { send({ type: 'farm', event: 'idle' }); lastTargetId = -1; }
      return;
    }
    const range = (best.range || 0) + farm.pad;
    if (bestD <= range) {
      if (farmWalkActive) {
        setWalk(me, null);
        farmWalkActive = false;
        farmWalkId = -1;
      }
      const now = Date.now();
      if (best.id !== lastTargetId || now - lastTargetAt >= farm.reassertMs) {
        G.NetG.t0(best.id | 0, G.E.c.value);
        if (best.id !== lastTargetId) {
          send({ type: 'farm', event: 'target', id: best.id, type: best.type, dist: Math.round(bestD) });
        }
        lastTargetId = best.id;
        lastTargetAt = now;
      }
    } else if (farm.walk) {
      if (!farmWalkActive || farmWalkId !== best.id) {
        setWalk(me, best.x, best.y);
        farmWalkActive = true;
        farmWalkId = best.id;
        send({ type: 'farm', event: 'walk', id: best.id, type: best.type, dist: Math.round(bestD) });
      }
    } else if (lastTargetId !== -1) {
      lastTargetId = -1;
      send({ type: 'farm', event: 'idle' });
    }
  } catch (e) {
    const s = String(e);
    if (s !== lastFarmErr) { lastFarmErr = s; log('[farm] ' + s); }
  }
}

function installPktHooks() {
  if (pktHooked) return;
  pktHooked = true;
  try {
    const netK = P + 'net.k';
    G.NetG.N0.overload(netK).implementation = function (k) {
      if (pktOn) {
        try {
          const op = k.b();
          const buf = k.a();
          const len = buf.writerIndex();
          const n = Math.min(len, 64);
          let s = '';
          for (let i = 0; i < n; i++) {
            const b = buf.getByte(i) & 0xff;
            s += (b < 16 ? '0' : '') + b.toString(16);
          }
          send({ type: 'pkt', dir: 'C2S', op: op, len: len, hex: s });
        } catch (e) {}
      }
      return this.N0(k);
    };
  } catch (e) {
    log('[pktlog] outbound hook failed: ' + e);
  }
  try {
    const netK = P + 'net.k';
    const A = Java.use(P + 'net.a');
    A.channelRead.overload('io.netty.channel.ChannelHandlerContext', 'java.lang.Object').implementation = function (ctx, obj) {
      if (pktOn) {
        try {
          const Kcls = Java.use(netK);
          const k = Java.cast(obj, Kcls);   // throws if obj is not a net.k
          if (k.c() !== null) {
            const op = k.b();
            const buf = k.a();
            const len = buf.readableBytes();
            const n = Math.min(len, 64);
            const base = buf.readerIndex();
            let s = '';
            for (let i = 0; i < n; i++) {
              const b = buf.getByte(base + i) & 0xff;
              s += (b < 16 ? '0' : '') + b.toString(16);
            }
            send({ type: 'pkt', dir: 'S2C', op: op, len: len, hex: s });
          }
        } catch (e) {}
      }
      return this.channelRead(ctx, obj);
    };
  } catch (e) {
    log('[pktlog] inbound hook failed: ' + e);
  }
}

function pktlog(on) {
  init();
  installPktHooks();
  pktOn = !!on;
  return { pktlog: pktOn };
}

function run(fn) {
  let result, error;
  Java.perform(function () {
    try {
      init();
      result = fn();
    } catch (e) { error = e; }
  });
  if (error) throw error;
  return result;
}

Java.perform(function () {
  init();
  rpc.exports = {
    ping: function () { return 'pong'; },
    state: function () { return run(state); },
    npcs: function (radius) { return run(function () { return npcs(radius); }); },
    players: function () { return run(players); },
    teleport: function (x, y) { return run(function () { return teleport(x, y); }); },
    tpnpc: function (id) { return run(function () { return tpnpc(id); }); },
    attack: function (id, kind) { return run(function () { return attack(id, kind); }); },
    clear: function () { return run(clear); },
    walk: function (x, y) {
      return run(function () {
        const me = getMe();
        setWalk(me, +x, +y);
        return { walkingTo: { x: +x, y: +y } };
      });
    },
    stop: function () { return run(stop); },
    speed: function (mult) { return run(function () { return speed(mult); }); },
    claim: function () { return run(claim); },
    chat: function (text) { return run(function () { return chat(text); }); },
    cmd: function (text) { return run(function () { return cmd(text); }); },
    farm: function (on, opts) { return run(function () { return farmControl(on, opts); }); },
    pktlog: function (on) { return run(function () { return pktlog(on); }); }
  };
});
