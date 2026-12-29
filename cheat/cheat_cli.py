#!/usr/bin/env python3
"""CLI driver for aros_cheat.js (Curse of Aros 1.60.2 Frida agent).

Requires: pip install frida frida-tools
Device:   frida-server running on the phone, game already logged into a world.
"""
import argparse
import json
import os
import sys
import time

JS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aros_cheat.js")
DEFAULT_APP = "com.bitgate.curseofaros"


def die(msg):
    print("error: " + msg, file=sys.stderr)
    sys.exit(1)


def import_frida():
    try:
        import frida
        return frida
    except ImportError:
        die("python module 'frida' is missing. run: pip install frida frida-tools")


def get_device(frida, device_arg):
    if device_arg and device_arg not in ("usb",):
        return frida.get_device_manager().add_remote_device(device_arg)
    return frida.get_usb_device(timeout=8)


def find_pid(device, app, pid_arg):
    if pid_arg:
        return int(pid_arg)
    try:
        for app_info in device.enumerate_applications():
            if app_info.identifier == app or app_info.name == app:
                if app_info.pid:
                    return app_info.pid
    except Exception:
        pass
    try:
        for proc in device.enumerate_processes():
            if proc.name == app or app.lower() in proc.name.lower() or proc.name == "Curse of Aros":
                return proc.pid
    except Exception:
        pass
    return None


def print_message(message, data):
    if message.get("type") == "send":
        payload = message.get("payload") or {}
        kind = payload.get("type")
        if kind == "pkt":
            print("[pkt %s] op=%s len=%s %s" % (
                payload.get("dir"), payload.get("op"), payload.get("len"), payload.get("hex")), flush=True)
        elif kind == "farm":
            extra = " ".join("%s=%s" % (k, v) for k, v in payload.items() if k not in ("type", "event"))
            print("[farm] %s %s" % (payload.get("event"), extra), flush=True)
        elif kind == "log":
            print("[log] " + str(payload.get("msg")), file=sys.stderr, flush=True)
        else:
            print("[msg] " + json.dumps(payload, ensure_ascii=False), flush=True)
    elif message.get("type") == "error":
        print("JS ERROR: " + str(message.get("stack") or message.get("description")), file=sys.stderr, flush=True)


def out(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def main():
    ap = argparse.ArgumentParser(description="Drive the Curse of Aros Frida cheat agent")
    ap.add_argument("--app", default=DEFAULT_APP, help="process/application name (default %s)" % DEFAULT_APP)
    ap.add_argument("--pid", type=int, default=None, help="attach to this pid instead of looking up the app")
    ap.add_argument("--device", default="usb", help="'usb' (default) or host:port of a remote frida-server")
    ap.add_argument("--js", default=JS_PATH, help="path to aros_cheat.js")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ping")
    sub.add_parser("state")
    p = sub.add_parser("npcs")
    p.add_argument("--radius", type=float, default=None)
    sub.add_parser("players")
    p = sub.add_parser("teleport")
    p.add_argument("x", type=float)
    p.add_argument("y", type=float)
    p = sub.add_parser("tpnpc")
    p.add_argument("id", type=int)
    p = sub.add_parser("attack")
    p.add_argument("id", type=int)
    p.add_argument("--player", action="store_true", help="target a player instead of an NPC")
    sub.add_parser("clear")
    p = sub.add_parser("walk")
    p.add_argument("x", type=float)
    p.add_argument("y", type=float)
    sub.add_parser("stop")
    p = sub.add_parser("speed")
    p.add_argument("mult", type=float)
    sub.add_parser("claim")
    p = sub.add_parser("chat")
    p.add_argument("text")
    p = sub.add_parser("cmd")
    p.add_argument("text")
    p = sub.add_parser("farm")
    p.add_argument("--radius", type=float, default=800)
    p.add_argument("--no-walk", action="store_true")
    p.add_argument("--types", default="", help="comma-separated NPC config ids (F0) to farm")
    p.add_argument("--pad", type=float, default=6)
    p.add_argument("--reassert", type=int, default=1500)
    p.add_argument("--interval", type=int, default=200)
    p.add_argument("--duration", type=float, default=0, help="seconds to run; 0 = until Ctrl+C")
    p = sub.add_parser("pktlog")
    p.add_argument("--duration", type=float, default=15)
    p.add_argument("--off", action="store_true", help="turn packet logging off and exit")

    args = ap.parse_args()
    frida = import_frida()

    try:
        source = open(args.js, "r", encoding="utf-8").read()
    except OSError as e:
        die("cannot read %s: %s" % (args.js, e))

    try:
        device = get_device(frida, args.device)
    except Exception as e:
        die("no frida device (is frida-server running on the phone?): %s" % e)

    pid = find_pid(device, args.app, args.pid)
    if not pid:
        die("game not running (looked for %r). open Curse of Aros and log into a world first." % args.app)

    session = device.attach(pid)
    script = session.create_script(source)
    script.on("message", print_message)
    try:
        script.load()
    except Exception as e:
        die("failed to load script: %s" % e)

    exp = getattr(script, "exports_sync", None) or script.exports

    ready = False
    for _ in range(80):
        try:
            if exp.ping() == "pong":
                ready = True
                break
        except Exception:
            time.sleep(0.25)
    if not ready:
        try:
            script.unload()
            session.detach()
        except Exception:
            pass
        die("script did not become ready (Java VM not up, or wrong APK build?)")

    rc = 0
    try:
        c = args.cmd
        if c == "ping":
            out(exp.ping())
        elif c == "state":
            out(exp.state())
        elif c == "npcs":
            out(exp.npcs(args.radius) if args.radius is not None else exp.npcs())
        elif c == "players":
            out(exp.players())
        elif c == "teleport":
            out(exp.teleport(args.x, args.y))
        elif c == "tpnpc":
            out(exp.tpnpc(args.id))
        elif c == "attack":
            out(exp.attack(args.id, "player" if args.player else "npc"))
        elif c == "clear":
            out(exp.clear())
        elif c == "walk":
            out(exp.walk(args.x, args.y))
        elif c == "stop":
            out(exp.stop())
        elif c == "speed":
            out(exp.speed(args.mult))
        elif c == "claim":
            out(exp.claim())
        elif c == "chat":
            out(exp.chat(args.text))
        elif c == "cmd":
            out(exp.cmd(args.text))
        elif c == "farm":
            types = [int(t) for t in args.types.split(",") if t.strip()]
            opts = {
                "radius": args.radius,
                "walk": not args.no_walk,
                "types": types,
                "pad": args.pad,
                "reassertMs": args.reassert,
                "intervalMs": args.interval,
            }
            out(exp.farm(True, opts))
            print("farm running (Ctrl+C to stop)", flush=True)
            try:
                deadline = (time.time() + args.duration) if args.duration > 0 else None
                while deadline is None or time.time() < deadline:
                    time.sleep(0.2)
            except KeyboardInterrupt:
                print()
            finally:
                try:
                    out(exp.farm(False))
                except Exception as e:
                    print("stop error: %s" % e, file=sys.stderr)
        elif c == "pktlog":
            if args.off:
                out(exp.pktlog(False))
            else:
                out(exp.pktlog(True))
                print("logging packets for %.0fs (Ctrl+C to stop)" % args.duration, flush=True)
                try:
                    time.sleep(args.duration)
                except KeyboardInterrupt:
                    print()
                finally:
                    try:
                        out(exp.pktlog(False))
                    except Exception as e:
                        print("pktlog off error: %s" % e, file=sys.stderr)
    except Exception as e:
        print("error: " + str(e), file=sys.stderr)
        rc = 1
    finally:
        try:
            script.unload()
        except Exception:
            pass
        try:
            session.detach()
        except Exception:
            pass
    sys.exit(rc)


if __name__ == "__main__":
    main()
