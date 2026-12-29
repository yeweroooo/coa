/*
 * Frida hooks for Curse of Aros, APK build 1.60.2 (package com.bitgate.curseofaros).
 * Class and member names are R8-obfuscated and are valid ONLY for this build; re-derive them from
 * the decompiled sources for any other version. NOT run against a device by the author.
 *
 * Usage (device needs frida-server or an embedded frida-gadget):
 *   frida -U -f com.bitgate.curseofaros -l aros_hooks.js
 *
 * What it does
 *   1. net.g.g(host, port, world)   logs the real server host/port; optionally redirects to a proxy
 *   2. net.g.N0(net.k)              logs every outgoing packet (opcode + payload) before cipher/framing
 *   3. net.a.channelRead(ctx, obj)  logs every incoming packet after the cipher/inflate step
 *   4. entity dump                  periodically lists player/NPC positions from net.m
 */
'use strict';

const CFG = {
  PROXY_HOST: null,          // e.g. "192.168.1.10" to send the game connection to proxy.py; null = do not redirect
  PROXY_PORT: 21539,
  LOG_PACKETS: true,
  PAYLOAD_PREVIEW_BYTES: 48,
  ENTITY_DUMP_MS: 0,         // 0 = off; e.g. 2000 to dump entities every 2 s
  TILE_SIZE: 16.0,           // actors.j.Q1() uses getX()/16 for NPC tiles (confirmed in source)
};

const P = 'com.bitgate.curseofaros.';

function hex(buf, max) {
  const n = Math.min(buf.readableBytes(), max);
  const base = buf.readerIndex();
  let s = '';
  for (let i = 0; i < n; i++) {
    const b = buf.getByte(base + i) & 0xff;
    s += (b < 16 ? '0' : '') + b.toString(16);
  }
  return s + (buf.readableBytes() > max ? '...' : '');
}

function tryHook(label, fn) {
  try { fn(); console.log('[hook ok] ' + label); }
  catch (e) { console.log('[hook FAILED] ' + label + ' -> ' + e + '  (name mismatch? check the build is 1.60.2)'); }
}

Java.perform(function () {
  const NetG = Java.use(P + 'net.g');

  tryHook('net.g.g(String,int,int)', function () {
    const m = NetG.g.overload('java.lang.String', 'int', 'int');
    m.implementation = function (host, port, world) {
      console.log('[connect] host=' + host + ' port=' + port + ' world=' + world);
      send({ type: 'connect', host: '' + host, port: port, world: world });
      if (CFG.PROXY_HOST) {
        console.log('[connect] redirecting to ' + CFG.PROXY_HOST + ':' + CFG.PROXY_PORT);
        return m.call(this, CFG.PROXY_HOST, CFG.PROXY_PORT, world);
      }
      return m.call(this, host, port, world);
    };
  });

  tryHook('net.g.N0(net.k)  [outgoing]', function () {
    if (!CFG.LOG_PACKETS) return;
    NetG.N0.overload(P + 'net.k').implementation = function (k) {
      try {
        const id = k.b();
        const buf = k.a();
        console.log('C2S op=' + id + ' len=' + buf.writerIndex() + ' ' + (function () {
          const n = Math.min(buf.writerIndex(), CFG.PAYLOAD_PREVIEW_BYTES); let s = '';
          for (let i = 0; i < n; i++) { const b = buf.getByte(i) & 0xff; s += (b < 16 ? '0' : '') + b.toString(16); }
          return s;
        })());
      } catch (e) { console.log('C2S log error: ' + e); }
      return this.N0(k);
    };
  });

  tryHook('net.a.channelRead  [incoming]', function () {
    if (!CFG.LOG_PACKETS) return;
    const A = Java.use(P + 'net.a');
    A.channelRead.overload('io.netty.channel.ChannelHandlerContext', 'java.lang.Object').implementation = function (ctx, obj) {
      try {
        const K = Java.use(P + 'net.k');
        const k = Java.cast(obj, K);
        if (k.c() !== null) {
          const buf = k.a();
          console.log('S2C op=' + k.b() + ' len=' + buf.readableBytes() + ' ' + hex(buf, CFG.PAYLOAD_PREVIEW_BYTES));
        }
      } catch (e) { /* not a net.k, or unknown opcode: ignore for logging */ }
      return this.channelRead(ctx, obj);
    };
  });

  // ---- entity dump -------------------------------------------------------
  let screen = null;
  function findScreen() {
    if (screen) return screen;
    Java.choose(P + 'engine.screens.c', {
      onMatch: function (inst) { if (!screen) screen = inst; },
      onComplete: function () {}
    });
    return screen;
  }

  function dumpEntities() {
    const s = findScreen();
    if (!s) { console.log('[entities] game screen instance not found yet'); return; }
    try {
      const m = s.t();                       // net.m entity manager
      if (m === null) return;
      const out = { players: [], npcs: [] };
      const Lcls = Java.use(P + 'actors.l');
      const Jcls = Java.use(P + 'actors.j');

      const me = Lcls.f15420l1.value;        // local player
      if (me !== null) {
        out.me = { id: me.S1(), name: '' + me.Q1(), x: me.I1(), y: me.J1() };
        out.me.tile = [Math.floor(out.me.x / CFG.TILE_SIZE), Math.floor(out.me.y / CFG.TILE_SIZE)];
      }

      const plist = m.f16780a.value;         // java.util.List<actors.l>
      for (let i = 0; i < plist.size(); i++) {
        const p = Java.cast(plist.get(i), Lcls);
        out.players.push({ id: p.S1(), name: '' + p.Q1(), x: p.I1(), y: p.J1() });
      }

      const arr = m.f16781b.value;           // libGDX Array<actors.j>
      const items = arr.f14618a.value;       // backing array (null-padded)
      for (let i = 0; i < items.length; i++) {
        const n = items[i];
        if (n === null) continue;
        const e = Java.cast(n, Jcls);
        out.npcs.push({ id: e.Y.value, type: e.F0.value, x: e.D1(), y: e.E1(), tile: [e.Q1(), e.R1()] });
      }
      send({ type: 'entities', data: out });
      console.log('[entities] players=' + out.players.length + ' npcs=' + out.npcs.length +
                  (out.me ? ' me=(' + out.me.tile + ')' : ''));
    } catch (e) {
      console.log('[entities] error (list mutated mid-read, or name mismatch): ' + e);
    }
  }
  if (CFG.ENTITY_DUMP_MS > 0) setInterval(function () { Java.perform(dumpEntities); }, CFG.ENTITY_DUMP_MS);
  rpc.exports = { dump: function () { Java.perform(dumpEntities); } };   // call from the frida REPL: rpc.exports.dump()
});
