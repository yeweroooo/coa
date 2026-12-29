# Curse of Aros 1.60.2 cheat (Frida, live client)

Two files:

- `aros_cheat.js` — Frida agent injected into the running game. Reads world state from the client's entity manager, drives the game's own network helpers (`net.g.*`) and movement fields.
- `cheat_cli.py` — laptop-side CLI that attaches over USB and exposes one subcommand per action.

No login token is needed: the agent runs inside the logged-in client and makes the client itself send the packets, so the server sees a normal session.

## Status

Names and call signatures were verified against the 1.60.2 APK smali (`/home/adit/.hermes/cache/scratch/aros_smali`). Nothing here has been run on a device yet (no phone was attached while building). The "unverified" column below says what must be tested live.

| Action | Mechanism (dex names) | Packet | Verified statically | Unverified |
|---|---|---|---|---|
| read entities | `engine.w.c.g` (`net.m`), fields `a` (players), `b` (NPCs), gdx Array `a[]`/`b` size | none | yes | live stability |
| auto-attack / target | `net.g.t0(int, actors.e.c[NPC])` (or `.b[PLAYER]`) | C2S 420 `byte type + int id` | yes | server swings while target set |
| clear target | `net.g.K()` | C2S 420 `00 ff ff ff ff` | yes | — |
| walk to point | set `actors.l.H0 = Vector2(x,y)`; `act()` steers to it | normal 100/105/200 | yes | path/collision around walls |
| teleport (client) | `actors.l.k2(x,y)` + `net.g.K0(x,y)` | C2S 100 POSITION | call verified | server accepts jump vs rubber-band/kick |
| speed hack | `actors.l.b2(mult)` → `X = 50*mult` | normal 100 | yes | server speed check |
| claim daily | `net.g.J()` | daily-reward op | yes | cooldown handling |
| chat | `net.g.H(str)` | chat op | yes | — |
| raw command | `net.g.N(str)` | C2S 9001 | yes | whether server answers `tele x y` |
| auto-farm | loop: nearest NPC → `H0` walk → `t0` when `dist <= npc.q1()+pad` | 100/105/420 | logic | live |

The dev console string `tpmode on` sets `actors.l.m1`, after which tapping the map makes the client send the server command `tele x y` over op 9001 (`net.g.N`). `cheat_cli.py cmd "tele x y"` sends that command directly; whether the server honours it for a non-dev account is untested.

## Install frida-server (rooted phone)

1. Client side on the laptop:
   ```
   pip install frida frida-tools
   frida --version
   ```
2. Download the matching `frida-server-<version>-android-arm64.xz` from `https://github.com/frida/frida/releases` (same version number as the client).
3. Push and start:
   ```
   adb push frida-server /data/local/tmp/frida-server
   adb shell su -c "chmod 755 /data/local/tmp/frida-server"
   adb shell "su -c '/data/local/tmp/frida-server &'"
   ```
4. Check: `frida-ps -U | grep -i aros` shows the running game.
   Non-root phones: repackage the APK with frida-gadget (apktool is installed; `apktool d`, add gadget `.so` + `System.loadLibrary` in `AndroidLauncher`, rebuild, sign). More work; ask if needed.

## Run

Open the game on the phone and log fully into a world (character visible, map loaded). Then from `/home/adit/Documents/coa/cheat`. Note: on this laptop `pip` installs into the Hermes python 3.14 toolchain, which is not `/usr/bin/python3`; use that interpreter (aliased below as `PY`):

```
PY=/home/adit/.hermes/tools/python-3.14.9+20261021-linux-x64/bin/python3

$PY cheat_cli.py ping          # -> "pong"
$PY cheat_cli.py state         # your id/name/pos/tile + npc/player counts
$PY cheat_cli.py npcs --radius 400
$PY cheat_cli.py players
$PY cheat_cli.py claim         # daily reward
$PY cheat_cli.py walk 4600 4500
$PY cheat_cli.py stop
$PY cheat_cli.py tpnpc <id>    # jump next to NPC and keep target
$PY cheat_cli.py attack <id>            # target NPC by id
$PY cheat_cli.py attack <id> --player   # target a player
$PY cheat_cli.py clear
$PY cheat_cli.py speed 2       # 2x client move speed (b2(2)); speed 1 = normal
$PY cheat_cli.py teleport 4600 4500
$PY cheat_cli.py cmd "tele 4600 4500"
$PY cheat_cli.py farm --radius 800 --pad 6
$PY cheat_cli.py farm --radius 500 --types 12,13 --no-walk --duration 60
$PY cheat_cli.py pktlog --duration 15
```

`farm` runs in the foreground (prints target/walk/idle events) until Ctrl+C or `--duration`; Ctrl+C stops the loop and restores normal control. `stop` kills farm, clears the walk target and clears the projectile target.

Options: `--pid N` to attach to an explicit pid, `--device host:port` for a frida-server over TCP, `--app` if the process name differs.

## How the auto-farm loop works

Every 200 ms (`Java.perform` on a JS timer):

1. Read local player `actors.l.l1` and all NPCs from the gdx array `net.m.b`.
2. Pick the nearest NPC allowed by `--types` (the `F0` config id) within `--radius` world pixels (16 px = 1 tile).
3. If `dist <= npc.q1() + pad` (`q1()` is the client's own melee range): clear `H0` and send `net.g.t0(npc.id, actors.e.NPC)` when the target changed or every `--reassert` ms. The server performs the swings for as long as the projectile target is set.
4. Else if walking is enabled: write `H0 = Vector2(npc.x, npc.y)`; `act()` walks the character there on its own (the same path tap-to-move uses; collision is client-side via `w1`).
5. Re-targets automatically when the current NPC disappears from the array (death).

Start conservative: `farm --radius 300 --no-walk` first, confirm targets register and hits land, then enable walking. If the server rubber-bands after a teleport, do not use `teleport`/`tpnpc` — stick to `H0` walking which produces ordinary client movement.

## Notes / gotchas

- Field names in `aros_cheat.js` are the real DEX names (`a`, `b`, `c`...). The earlier jadx-derived hooks in `extract/aros_proto_updated/aros_proto/frida/aros_hooks.js` used jadx's renamed fields (`f16780a`, `f16781b`, `f14618a`) and `s.t()`; those do not exist in the dex. Correct mapping if you revive that file: screen = `engine.w.c`, manager = `screens.c.g`, players = `net.m.a`, npcs = `net.m.b` (`b.b` = size), gdx backing array = `b.a`, positions = `getX()/getY()`, local player = `actors.l.l1`.
- `net.m` field `a`/`b` collide with methods of the same names, and `screens.c` field `g` collides with method `g(...)`. The agent reads those fields via `Class.getDeclaredField` reflection (`fget`/`fset`) to avoid the collision.
- Teleport does not verify walls/water; you may land in an unwalkable tile and get pushed out or stuck until you walk/teleport again.
- Server-side checks are unknown. Position (`op 100`) and speed are the most detectable changes; test on a throwaway/low-value account first. Packet cap/ban risk is yours.
- If a command returns "not in a world/map yet", the game is still on the menu/login screen or the character list — enter the world first.
- `pktlog` installs hooks on `net.g.N0` (outbound) and `net.a.channelRead` (inbound) while toggled on; it only prints the first 64 bytes hex.
