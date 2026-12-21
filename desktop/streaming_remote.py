#!/usr/bin/env python3
"""
Streaming Remote - control a streaming player by IP address across your network.

Talks to the player's External Control Protocol (ECP, HTTP on port 8060).
Runs as a desktop window (pywebview), or in a browser if that isn't available.

USAGE
  StreamingRemote.exe                          open the remote (uses last IP)
  StreamingRemote.exe 192.168.1.50             open the remote pointed at this player
  StreamingRemote.exe 192.168.1.50 home        one-shot command, no window
  StreamingRemote.exe 192.168.1.50 up 3        press Up three times
  StreamingRemote.exe 192.168.1.50 text "hello"
  StreamingRemote.exe 192.168.1.50 apps        list installed apps + ids
  StreamingRemote.exe 192.168.1.50 launch 12   launch an app by id
  StreamingRemote.exe 192.168.1.50 info        device details

OPTIONS
  --lan          also serve the remote to phones/other PCs on port --port (default 8070)
  --port N       port for --lan / --browser mode
  --browser      open in your web browser instead of an app window
"""

import argparse
import json
import os
import socket
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_NAME = "Streaming Remote"
VERSION = os.environ.get("STREAMING_REMOTE_VERSION", "dev")
ECP_PORT = 8060
TIMEOUT = 4

VALID_KEYS = {
    "Home", "Rev", "Fwd", "Play", "Select", "Left", "Right", "Down", "Up", "Back",
    "InstantReplay", "Info", "Backspace", "Search", "Enter", "FindRemote",
    "VolumeDown", "VolumeUp", "VolumeMute", "Power", "PowerOff", "PowerOn",
    "ChannelUp", "ChannelDown", "InputTuner", "InputHDMI1", "InputHDMI2",
    "InputHDMI3", "InputHDMI4", "InputAV1",
}
CLI_KEY_ALIASES = {k.lower(): k for k in VALID_KEYS}
CLI_KEY_ALIASES.update({"ok": "Select", "pause": "Play", "replay": "InstantReplay",
                        "mute": "VolumeMute", "volup": "VolumeUp", "voldown": "VolumeDown",
                        "options": "Info"})

try:  # filled in at build time
    from _build_version import VERSION  # type: ignore  # noqa: F811
except ImportError:
    pass


# --------------------------------------------------------------------------- paths
def resource(*parts):
    """Find bundled files both when frozen (PyInstaller) and when run from source."""
    bases = []
    if getattr(sys, "_MEIPASS", None):
        bases.append(sys._MEIPASS)
    here = os.path.dirname(os.path.abspath(__file__))
    bases += [here, os.path.join(here, "..")]
    for b in bases:
        p = os.path.join(b, *parts)
        if os.path.exists(p):
            return p
    raise FileNotFoundError(os.path.join(*parts))


def config_path():
    if os.name == "nt":
        base = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "StreamingRemote")
    else:
        base = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                            "streaming-remote")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "config.json")


def say(*a):
    """print() that won't crash in a windowed exe with no console."""
    if sys.stdout:
        try:
            print(*a)
        except OSError:
            pass


def attach_parent_console():
    """Windowed exe started from cmd/PowerShell: send CLI output back to that terminal."""
    if os.name == "nt" and getattr(sys, "frozen", False):
        try:
            import ctypes
            if ctypes.windll.kernel32.AttachConsole(-1):
                sys.stdout = open("CONOUT$", "w")
                sys.stderr = open("CONOUT$", "w")
                print()
        except Exception:
            pass


# --------------------------------------------------------------------------- config
def load_config():
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        cfg = {}
    cfg.setdefault("ip", "")
    cfg.setdefault("recent", [])
    return cfg


def save_config(cfg):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except OSError:
        pass


def remember_ip(cfg, ip):
    cfg["ip"] = ip
    cfg["recent"] = [ip] + [r for r in cfg["recent"] if r != ip][:7]
    save_config(cfg)


# --------------------------------------------------------------------------- ECP client
class PlayerError(Exception):
    pass


def base_url(target):
    """Accepts '192.168.1.50', '192.168.1.50:8060' or a hostname."""
    target = (target or "").strip()
    if not target:
        raise PlayerError("No player IP set")
    if target.startswith(("http://", "https://")):
        target = urllib.parse.urlparse(target).netloc
    if ":" not in target:
        target = f"{target}:{ECP_PORT}"
    return f"http://{target}"


def ecp(target, path, method="GET"):
    url = base_url(target) + path
    req = urllib.request.Request(url, data=b"" if method == "POST" else None, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace").strip()
        if e.code == 403:
            raise PlayerError(f"Player refused the command (403). Check its mobile-app control setting. {body}")
        raise PlayerError(f"Player returned HTTP {e.code} {body}")
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise PlayerError(f"Can't reach the player at {url} ({reason})")


def keypress(target, key):
    if key not in VALID_KEYS:
        raise PlayerError(f"Unknown key: {key}")
    ecp(target, f"/keypress/{key}", "POST")


def send_text(target, text):
    for ch in text:
        ecp(target, "/keypress/Lit_" + urllib.parse.quote(ch, safe=""), "POST")


def launch(target, app_id):
    ecp(target, "/launch/" + urllib.parse.quote(str(app_id), safe=""), "POST")


def _xml(data):
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        raise PlayerError("The device at that address didn't answer like a streaming player")


def device_info(target):
    root = _xml(ecp(target, "/query/device-info")[0])
    g = lambda tag: (root.findtext(tag) or "").strip()
    return {
        "name": g("user-device-name") or g("friendly-device-name") or g("default-device-name"),
        "model": " ".join(x for x in (g("model-name"), g("model-number")) if x),
        "serial": g("serial-number"),
        "software": " build ".join(x for x in (g("software-version"), g("software-build")) if x),
        "isTv": g("is-tv") == "true",
        "power": g("power-mode"),
        "network": g("network-type"),
        "ip": target,
    }


def list_apps(target):
    root = _xml(ecp(target, "/query/apps")[0])
    return [{"id": a.get("id"), "name": (a.text or "").strip(), "type": a.get("type", "")}
            for a in root.findall("app")]


def active_app(target):
    root = _xml(ecp(target, "/query/active-app")[0])
    a = root.find("app")
    if a is None:
        return {"id": "", "name": ""}
    return {"id": a.get("id", ""), "name": (a.text or "").strip()}


# --------------------------------------------------------------------------- local server for the UI
class Handler(BaseHTTPRequestHandler):
    cfg = None
    page = b""
    lock = threading.Lock()

    def log_message(self, fmt, *args):
        pass

    def _send(self, data, ctype, code=200, cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(json.dumps(obj).encode(), "application/json", code)

    def _target(self):
        if not self.cfg.get("ip"):
            raise PlayerError("No player IP set - enter one and press Connect")
        return self.cfg["ip"]

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query, keep_blank_values=True).items()}
        try:
            if u.path in ("/", "/index.html"):
                self._send(self.page, "text/html; charset=utf-8")
            elif u.path == "/api/config":
                self._json({"ip": self.cfg["ip"], "recent": self.cfg["recent"], "version": VERSION})
            elif u.path == "/api/target":
                ip = q.get("ip", "").strip()
                info = device_info(ip)  # confirm it answers before saving
                with self.lock:
                    remember_ip(self.cfg, ip)
                self._json({"ok": True, "info": info, "recent": self.cfg["recent"]})
            elif u.path == "/api/info":
                self._json(device_info(self._target()))
            elif u.path == "/api/apps":
                self._json({"apps": list_apps(self._target())})
            elif u.path == "/api/active":
                self._json(active_app(self._target()))
            elif u.path == "/api/key":
                keypress(self._target(), q.get("key", ""))
                self._json({"ok": True})
            elif u.path == "/api/text":
                send_text(self._target(), q.get("text", ""))
                self._json({"ok": True})
            elif u.path == "/api/launch":
                launch(self._target(), q.get("id", ""))
                self._json({"ok": True})
            elif u.path == "/api/icon":
                data, ctype = ecp(self._target(), "/query/icon/" + urllib.parse.quote(q.get("id", ""), safe=""))
                self._send(data, ctype or "image/png", cache="max-age=86400")
            else:
                self._json({"error": "Not found"}, 404)
        except PlayerError as e:
            self._json({"error": str(e)}, 502)


def start_server(cfg, host, port):
    with open(resource("web", "index.html"), "rb") as f:
        Handler.page = f.read()
    Handler.cfg = cfg
    srv = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "<this-computer's-IP>"


# --------------------------------------------------------------------------- CLI
def run_cli(ip, cmd, args):
    try:
        c = cmd.lower()
        if c == "info":
            for k, v in device_info(ip).items():
                say(f"{k:>9}: {v}")
        elif c == "apps":
            for a in list_apps(ip):
                say(f"{a['id']:>8}  {a['name']}")
        elif c == "active":
            a = active_app(ip)
            say(f"{a['id']}  {a['name']}")
        elif c == "launch":
            if not args:
                sys.exit("usage: launch <app-id>   (see 'apps' for ids)")
            launch(ip, args[0])
        elif c == "text":
            send_text(ip, " ".join(args))
        elif c in CLI_KEY_ALIASES:
            key = CLI_KEY_ALIASES[c]
            count = int(args[0]) if args and args[0].isdigit() else 1
            for _ in range(count):
                keypress(ip, key)
        else:
            sys.exit(f"Unknown command '{cmd}'.\nKeys: {', '.join(sorted(VALID_KEYS))}\n"
                     "Other: info, apps, active, launch <id>, text \"...\"")
    except PlayerError as e:
        sys.exit(f"Error: {e}")


def selftest():
    """Used by the build to prove the bundle is complete. Exit 0 = OK."""
    try:
        with open(resource("web", "index.html"), "rb") as f:
            assert b"Streaming Remote" in f.read()
        if os.name == "nt":
            import webview  # noqa: F401
        return 0
    except Exception:
        return 1


# --------------------------------------------------------------------------- main
def main():
    attach_parent_console()
    p = argparse.ArgumentParser(prog="StreamingRemote", description=f"{APP_NAME} {VERSION}")
    p.add_argument("ip", nargs="?", help="player IP address (remembered for next time)")
    p.add_argument("command", nargs="?", help="one-shot command instead of the window, e.g. home, up, play, apps")
    p.add_argument("args", nargs="*", help="arguments for the command")
    p.add_argument("--port", type=int, default=8070, help="port for --lan / --browser (default 8070)")
    p.add_argument("--lan", action="store_true", help="let phones/other PCs open the remote too")
    p.add_argument("--browser", action="store_true", help="use your web browser instead of an app window")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {VERSION}")
    p.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args()

    if a.selftest:
        sys.exit(selftest())

    cfg = load_config()

    if a.command:
        if not a.ip:
            sys.exit("Give the player IP before the command, e.g.  StreamingRemote.exe 192.168.1.50 home")
        run_cli(a.ip, a.command, a.args)
        return

    if a.ip:
        remember_ip(cfg, a.ip)

    host = "0.0.0.0" if a.lan else "127.0.0.1"
    port = a.port if (a.lan or a.browser) else 0  # window-only mode: any free port
    try:
        srv = start_server(cfg, host, port)
    except OSError as e:
        sys.exit(f"Can't start on port {port}: {e}. Try --port 8071")
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if a.lan:
        say(f"Phones/other PCs: http://{lan_ip()}:{srv.server_address[1]}/")

    if not a.browser:
        try:
            import webview
            webview.create_window(APP_NAME, url, width=760, height=980, min_size=(360, 600),
                                  background_color="#0f1115")
            webview.start()
            return
        except Exception as e:  # no WebView2 / no GUI toolkit: fall back to the browser
            say(f"App window unavailable ({e}); opening in your browser instead.")

    say(f"{APP_NAME} running at {url}  (Ctrl+C to quit)")
    webbrowser.open(url)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
