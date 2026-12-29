"""Print the Curse of Aros world list (host/port) and optionally probe TCP/TLS.

Flow taken from the APK (build 1.60.2): GET config URL -> Java .properties -> 'worldlist' URL -> JSON array.
UNTESTED here: the sandbox cannot reach curseofaros.com. Standard library only.
"""
import argparse, json, re, socket, ssl, sys, urllib.request

CONFIG_URL = "https://cdn.curseofaros.com/game/config"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/96.0.4664.55 Safari/537.36 Edg/96.0.1054.43")


def http_get(url, version, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "X-Client-Version": version})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def parse_properties(text):
    """Minimal java.util.Properties reader: key=value, key:value, # and ! comments, backslash escapes."""
    props, logical = {}, ""
    for raw in text.splitlines():
        line = raw.lstrip()
        if not logical and (not line or line[0] in "#!"):
            continue
        if line.endswith("\\") and (len(line) - len(line.rstrip("\\"))) % 2 == 1:
            logical += line[:-1]
            continue
        logical += line
        m = re.match(r"((?:\\.|[^=:\s\\])+)\s*[=:\s]\s*(.*)$", logical)
        if m:
            unesc = lambda t: re.sub(r"\\(.)", r"\1", t)
            props[unesc(m.group(1))] = unesc(m.group(2))
        logical = ""
    return props


def probe(host, port, timeout=4):
    res = {}
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        res["tcp"] = "ok"
        s.close()
    except Exception as e:
        res["tcp"] = "fail: %s" % e
        return res
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as t:
                res["tls"] = "handshake ok (%s)" % t.version()
    except Exception as e:
        res["tls"] = "no TLS handshake: %s" % type(e).__name__
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client-version", default="1.60.2")
    ap.add_argument("--config-url", default=CONFIG_URL)
    ap.add_argument("--probe", action="store_true", help="TCP connect + TLS handshake attempt per world")
    a = ap.parse_args()

    cfg = parse_properties(http_get(a.config_url, a.client_version))
    print("config keys:", ", ".join(sorted(cfg)) or "(none)")
    for k in ("assets_url", "assets_checksum", "audio_url_android"):
        if k in cfg:
            print("  %s = %s" % (k, cfg[k]))
    wl = cfg.get("worldlist")
    if not wl:
        sys.exit("no 'worldlist' property in config; inspect the keys above")
    worlds = json.loads(http_get(wl, a.client_version))
    print("worldlist: %s (%d entries)" % (wl, len(worlds)))
    for w in worlds:
        line = "id=%-4s %-16s region=%-6s %s:%s  players=%s members_only=%s default=%s" % (
            w.get("id"), w.get("name"), w.get("region"), w.get("host"), w.get("port"),
            w.get("players"), w.get("members_only"), w.get("is_default"))
        print(line)
        if a.probe and w.get("host") and w.get("port"):
            print("      game port :", probe(w["host"], int(w["port"])))
            print("      ping port :", probe(w["host"], int(w["port"]) + 2000), "(port+2000 used by the in-game ping)")


if __name__ == "__main__":
    main()
