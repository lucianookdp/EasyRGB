# Copyright (C) 2026 lucianookdp
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional term under GPL section 7(b), author credit: see NOTICE
"""EasyRGB MCP server: lets AI chat apps (Claude Desktop, Claude Code, Cursor, VS Code...) control the PC's RGB.

Speaks the Model Context Protocol over stdio (JSON-RPC 2.0, one message per line) using only the standard library.
It talks to the local EasyRGB app (http://127.0.0.1:6750) and starts it if it isn't running.

Run:  python app/mcp_server.py      or      EasyRGB.exe --mcp
"""
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:6750"
PROTOCOL = "2025-06-18"
FROZEN = bool(getattr(sys, "frozen", False))
SRC = Path(__file__).resolve().parent

INSTRUCTIONS = (
    "EasyRGB controls this PC's RGB lighting (motherboard, RAM, LED strips, keyboard and other peripherals). "
    "When the user describes a look or mood, call easyrgb_apply_look with vivid, saturated colors (2 to 5 hex colors). "
    "To change a single device (only the keyboard, only the RAM), call easyrgb_set_device. "
    "Call easyrgb_get_status first if you need the device list, the current look or preset names. "
    "Answer the user in their own language."
)

EFFECTS = ["static", "onda", "respirar", "ciclo", "arcoiris", "fluir", "musica", "estrelas", "tela", "teclas"]
EFFECT_HELP = ("static=no animation, onda=color wave, respirar=breathe, ciclo=color cycle, arcoiris=rainbow, "
               "fluir=flow, musica=reacts to music, estrelas=starlight (keyboard), tela=screen colors (keyboard), "
               "teclas=key-press ripple (keyboard)")

TOOLS = [
    {"name": "easyrgb_get_status", "title": "Current look and devices",
     "description": "Read the RGB lighting of this PC: whether the lights are on, the saved look (colors, effects, brightness), "
                    "the devices with their zones, and the preset names. Changes nothing. Use it to find the device, zone and "
                    "preset names the other tools take, or to answer a question about the lights. Returns the saved look, which "
                    "stays the same while a game or the lights-off switch overrides it, and `conflicts`: other RGB programs "
                    "that may fight over the lights.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "easyrgb_apply_look", "title": "Apply a look",
     "description": "Apply a lighting look to the whole PC. Give either `colors` or `preset`; anything left out keeps its "
                    "current value. Saved as the user's look; the previous one stays in the app under Recent. "
                    "To change one device, use easyrgb_set_device; to only dim, easyrgb_set_brightness. "
                    "Animated effects run while EasyRGB is open. Returns the look now in use and any device that failed. "
                    "An unknown preset changes nothing and returns the valid names. Effects: " + EFFECT_HELP + ".",
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "Short name for the look, e.g. 'Cyberpunk night'"},
         "colors": {"type": "array", "items": {"type": "string"}, "description": "2-5 hex colors like #FF2E88"},
         "preset": {"type": "string", "description": "Name of a preset from easyrgb_get_status (e.g. 'GTA VI')"},
         "brightness": {"type": "integer", "minimum": 5, "maximum": 100, "description": "Percent, for every light"},
         "mode": {"type": "string", "enum": ["gradiente", "alternado", "zona"],
                  "description": "gradiente=smooth gradient, alternado=alternating LEDs, zona=one color per zone"},
         "effect": {"type": "string", "enum": EFFECTS, "description": "Effect for the computer (board, RAM, strips)"},
         "peripheral_effects": {"type": "object", "additionalProperties": {"type": "string", "enum": EFFECTS},
                                "description": "Per-peripheral effect, e.g. {\"keyboard\": \"onda\"} (keyboard wave)"},
         "speed": {"type": "integer", "minimum": 1, "maximum": 10, "description": "Effect speed: 1=slowest, 10=fastest"},
         "direction": {"type": "string", "enum": ["direita", "esquerda", "baixo", "cima", "centro", "dentro"],
                       "description": "Direction of color wave and rainbow: right, left, down, up, center-out, outside-in"}}}},
    {"name": "easyrgb_set_brightness", "title": "Brightness of all lights",
     "description": "Set the brightness of all lights without changing the colors or effects. Takes effect right away and is "
                    "saved with the look. For a single device, use easyrgb_set_device; to turn the lights off, use "
                    "easyrgb_switch_lights. Returns the brightness now in use.",
     "inputSchema": {"type": "object", "properties": {
         "percent": {"type": "integer", "minimum": 5, "maximum": 100, "description": "5=dimmest, 100=full brightness"}},
         "required": ["percent"]}},
    {"name": "easyrgb_switch_lights", "title": "Lights on or off",
     "description": "Turn every RGB light on this PC off, or back on. The saved look is kept while they are off, so turning "
                    "them on brings back the same colors, effect and brightness. Turning them on fails if no look was ever "
                    "applied: use easyrgb_apply_look. To dim the lights, use easyrgb_set_brightness. Returns the new state.",
     "inputSchema": {"type": "object", "properties": {
         "on": {"type": "boolean", "description": "true = on with the saved look, false = all lights off"}}, "required": ["on"]}},
    {"name": "easyrgb_set_device", "title": "Change one device",
     "description": "Change a single device, or one zone of it, and leave the rest of the look as it is. Send at least one of "
                    "`color`, `effect` or `brightness`. Saved as part of the user's look. To change every light, use "
                    "easyrgb_apply_look. Returns the devices changed and any that failed; an unknown name changes nothing and "
                    "returns the valid ones. Effects: " + EFFECT_HELP + ".",
     "inputSchema": {"type": "object", "properties": {
         "device": {"type": "string", "description": "Name, id or type from easyrgb_get_status, e.g. 'keyboard' or 'ram' (every stick)"},
         "zone": {"type": "string", "description": "Only for `color`: a zone name from easyrgb_get_status, e.g. the header an LED "
                                                   "strip is plugged into. Left out: the whole device"},
         "color": {"type": "string", "description": "One hex color like #FF2E88, or 'palette' to follow the look again"},
         "effect": {"type": "string", "enum": EFFECTS, "description": "Effect for this device only"},
         "brightness": {"type": "integer", "minimum": 5, "maximum": 100, "description": "Percent of the look's brightness"}},
         "required": ["device"]}},
    {"name": "easyrgb_save_preset", "title": "Save a preset",
     "description": "Save one of the user's presets, so they can pick it later in the app. Without `colors`, saves the whole "
                    "current look: colors, effect, speed, brightness and zone colors. With `colors`, only those colors. A preset "
                    "the user already has is replaced only with `replace`. Presets can't be deleted from here: the user does "
                    "that in the app. Returns the saved name and colors. To change the lights, use easyrgb_apply_look.",
     "inputSchema": {"type": "object", "properties": {
         "name": {"type": "string", "description": "Preset name, up to 40 characters"},
         "colors": {"type": "array", "items": {"type": "string"}, "description": "2-5 hex colors like #FF2E88. Left out: the current look"},
         "replace": {"type": "boolean", "description": "true only after the user agreed to replace the preset with this name"}},
         "required": ["name"]}},
]
for _t in TOOLS:   # hints for the AI app: only one just reads, and only a replaced preset can't be brought back
    _t["annotations"] = {"readOnlyHint": _t["name"] == "easyrgb_get_status", "destructiveHint": _t["name"] == "easyrgb_save_preset",
                         "idempotentHint": True, "openWorldHint": False}


# ---------------------------------------------------------------- EasyRGB app
def _call(path, body=None, timeout=60):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"},
                                 method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error")
        except Exception:
            msg = None
        raise RuntimeError(msg or f"EasyRGB error {e.code}")


def _running():
    try:
        _call("/api/claude", timeout=3)
        return True
    except Exception:
        return False


def ensure_app():
    """Start the EasyRGB app in the background if it is closed (tray icon, no window)."""
    if _running():
        return
    if sys.platform != "win32":
        raise RuntimeError("The lights are on a Windows PC and this server is running on another system. Run EasyRGB on that PC.")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    if FROZEN:
        cmd = [sys.executable, "--no-browser"]
    else:
        pyw = Path(sys.executable).with_name("pythonw.exe")
        cmd = [str(pyw if pyw.exists() else sys.executable), str(SRC / "rgb_controller.py"), "--no-browser"]
    subprocess.Popen(cmd, cwd=str(SRC if not FROZEN else Path(sys.executable).parent), creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(90):
        time.sleep(1)
        if _running():
            return
    raise RuntimeError("EasyRGB didn't start. Open EasyRGB once to finish its setup.")


# ---------------------------------------------------------------- tools
def tool_status(_args):
    st = _call("/api/state")
    last = st.get("last") or {}
    ui = last.get("ui") or {}
    devs = [{"id": d["id"], "name": (st.get("pc") or {}).get("nicknames", {}).get(str(d["id"])) or d["name"],
             "type": d["type"], "leds": sum(z["leds"] for z in d["zones"]),
             **({"zones": [z.get("label") or z["name"] for z in d["zones"] if not z.get("hidden")]} if len(d["zones"]) > 1 else {})}
            for d in st.get("devices", [])]
    return {"connected": st.get("connected"), "lights": "off" if st.get("off") else "on", "devices": devs,
            "look": {"colors": last.get("palette"), "brightness": last.get("brightness"), "mode": last.get("mode"),
                     "effect": ui.get("effect", "static"), "peripheral_effects": ui.get("pfx") or {}},
            "presets": list((st.get("palettes") or {}).keys()),
            "conflicts": st.get("conflicts") or []}


def tool_apply(args):
    """Sends only what was asked ("keep"): the app merges it into the saved look, so nothing else changes."""
    asked = TOOLS[1]["inputSchema"]["properties"]
    look = {k: v for k, v in args.items() if k in asked and v is not None}
    res = _call("/api/claude", {**look, "keep": True})
    prof = res.get("profile") or {}
    return {"applied": prof.get("name"), "colors": prof.get("colors"), "effect": prof.get("effect"),
            "peripheral_effects": prof.get("peripheral_effects") or {},
            "failed_devices": [r["device"] for r in res.get("report", []) if not r.get("ok")]}


def tool_brightness(args):
    try:
        pct = max(5, min(100, int(float(args.get("percent")))))
    except (TypeError, ValueError, OverflowError):
        raise RuntimeError("Send `percent` as a number from 5 to 100.") from None
    _call("/api/quick", {"action": "brightness", "value": pct})
    return {"brightness": pct}


def tool_lights(args):
    if args.get("on"):
        L = (_call("/api/state").get("last") or {})
        if not L.get("palette"):
            raise RuntimeError("No saved look yet: apply one first.")
        ui = L.get("ui") or {}
        _call("/api/effect", {"on": True, "persist": True, "colors": L["palette"], "brightness": L.get("brightness", 100),
                              "mode": L.get("mode", "gradiente"), "devices": L.get("devices"),
                              "overrides": L.get("overrides", {}), "groups": L.get("groups", []), "hw": L.get("hw", {}),
                              "kind": ui.get("effect", "static"), "speed": ui.get("speed", 3), "ui": ui})
        return {"lights": "on"}
    _call("/api/off", {})
    return {"lights": "off"}


def tool_set_device(args):
    res = _call("/api/device", args)
    return {"changed": res.get("devices"), "failed_devices": [r["device"] for r in res.get("report", []) if not r.get("ok")]}


def tool_save_preset(args):
    st, name = _call("/api/state"), str(args.get("name") or "").strip()[:40]
    if name in (st.get("user_presets") or []) and not args.get("replace"):
        raise RuntimeError(f"The user already has a preset called {name}. Ask before replacing it, or pick another name.")
    only = {"colors": args["colors"]} if args.get("colors") else {}
    return {"saved": name, "colors": _call("/api/preset", {"name": name, **only})["palettes"][name]}


HANDLERS = {"easyrgb_get_status": tool_status, "easyrgb_apply_look": tool_apply,
            "easyrgb_set_brightness": tool_brightness, "easyrgb_switch_lights": tool_lights,
            "easyrgb_set_device": tool_set_device, "easyrgb_save_preset": tool_save_preset,
            # names used up to 1.4: an AI app may still have the old list
            "easyrgb_status": tool_status, "easyrgb_brightness": tool_brightness, "easyrgb_lights": tool_lights}


# ---------------------------------------------------------------- MCP (JSON-RPC over stdio)
def handle(msg):
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if not isinstance(msg.get("params"), (dict, type(None))):
        msg = dict(msg, params={})
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:   # notification (e.g. notifications/initialized): no reply
        return None
    if method == "initialize":
        ver = (msg.get("params") or {}).get("protocolVersion") or PROTOCOL
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": ver, "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "easyrgb", "title": "EasyRGB", "version": "1.5.0"},
            "instructions": INSTRUCTIONS}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        p = msg.get("params") or {}
        fn = HANDLERS.get(str(p.get("name")))
        if not fn:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Unknown tool {p.get('name')}"}}
        try:
            ensure_app()
            out = fn(dict(p.get("arguments") or {}))
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}], "isError": False}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": f"EasyRGB: {e}"}], "isError": True}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve(inp=None, out=None):
    inp = inp or sys.stdin
    out = out or sys.stdout
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except (ValueError, RecursionError):
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            reply = handle(msg)
        if reply is not None:
            out.write(json.dumps(reply) + "\n")
            out.flush()


# ---------------------------------------------------------------- install into AI apps
def claude_desktop_configs():
    """Where Claude Desktop reads its config: %APPDATA%/Claude (regular installer) and, for the Microsoft Store
    version, the package folder under %LOCALAPPDATA%/Packages/Claude_*."""
    import os
    paths = [Path(os.environ.get("APPDATA", "")) / "Claude" / "claude_desktop_config.json"]
    pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Packages"
    if pkgs.exists():
        for d in pkgs.glob("Claude_*"):
            paths.append(d / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json")
    return paths


def server_command():
    """Command an AI app runs to start this server."""
    if FROZEN:
        return {"command": sys.executable, "args": ["--mcp"]}
    import os
    launcher = Path(os.environ.get("WINDIR", r"C:\Windows")) / "py.exe"   # acha o Python instalado na hora
    if launcher.exists():
        return {"command": str(launcher), "args": [str(SRC / "mcp_server.py")]}
    exe = Path(sys.executable)
    py = exe.with_name("python.exe") if exe.name.lower() == "pythonw.exe" else exe
    return {"command": str(py), "args": [str(SRC / "mcp_server.py")]}


# ---------------------------------------------------------------- the most used AI apps, one click each
def _home():
    import os
    return Path(os.environ.get("USERPROFILE") or Path.home())


def _env(name):
    import os
    return Path(os.environ.get(name, ""))


def _json_files(paths, key="mcpServers", extra=None):
    """Config files in the common JSON shape {key: {name: {command, args}}}."""
    return {"kind": "json", "files": paths, "section": key, "extra": extra or {}}


def ai_clients():
    """Popular AI apps that run local MCP servers, with where each one keeps its config (Windows)."""
    home, appdata, local = _home(), _env("APPDATA"), _env("LOCALAPPDATA")
    pkgs = local / "Packages"
    claude_pkgs = list(pkgs.glob("Claude_*")) if pkgs.exists() else []
    return [
        {"key": "claude-desktop", "name": "Claude Desktop", "hint": "Restart Claude Desktop.",
         "detect": [appdata / "Claude", *claude_pkgs], **_json_files(claude_desktop_configs())},
        {"key": "claude-code", "name": "Claude Code", "hint": "Start a new Claude Code session.",
         "detect": [home / ".claude.json"], **_json_files([home / ".claude.json"], extra={"type": "stdio"})},
        {"key": "cursor", "name": "Cursor", "hint": "In Cursor: Settings, MCP, turn EasyRGB on.",
         "detect": [home / ".cursor", local / "Programs" / "cursor"], **_json_files([home / ".cursor" / "mcp.json"])},
        {"key": "copilot", "name": "GitHub Copilot (VS Code)",
         "hint": "In VS Code: open Copilot Chat in Agent mode; EasyRGB shows in the tools list.",
         "detect": [appdata / "Code" / "User"],
         **_json_files([appdata / "Code" / "User" / "mcp.json"], key="servers", extra={"type": "stdio"})},
        {"key": "windsurf", "name": "Windsurf", "hint": "In Windsurf: Cascade, MCP servers, Refresh.",
         "detect": [home / ".codeium" / "windsurf", local / "Programs" / "Windsurf"],
         **_json_files([home / ".codeium" / "windsurf" / "mcp_config.json"])},
        {"key": "gemini", "name": "Gemini CLI", "hint": "Start a new Gemini CLI session.",
         "detect": [home / ".gemini"], **_json_files([home / ".gemini" / "settings.json"])},
        {"key": "codex", "name": "Codex (OpenAI)", "hint": "Start a new Codex session.",
         "detect": [home / ".codex"], "kind": "toml", "files": [home / ".codex" / "config.toml"]},
        {"key": "lmstudio", "name": "LM Studio", "hint": "In LM Studio: Program, Install, reload MCP.",
         "detect": [home / ".lmstudio"], **_json_files([home / ".lmstudio" / "mcp.json"])},
    ]


def _toml_str(s):
    return "'" + s + "'" if "'" not in s else json.dumps(s)   # literal string: backslashes stay as they are


def _toml_block(cmd):
    return (f"[mcp_servers.easyrgb]\ncommand = {_toml_str(cmd['command'])}\n"
            f"args = [{', '.join(_toml_str(a) for a in cmd['args'])}]\n")


def _toml_has(text):
    return "[mcp_servers.easyrgb]" in text


def _toml_without(text):
    """Removes the [mcp_servers.easyrgb] table (up to the next table or the end)."""
    import re
    out = re.sub(r"(?ms)^\[mcp_servers\.easyrgb\]\r?\n.*?(?=^\[|\Z)", "", text).rstrip()
    return out + "\n" if out else ""


def _read_config(f):
    return f.read_text(encoding="utf-8-sig") if f.exists() else ""   # -sig: Notepad and PowerShell may add a mark (BOM)


def _copy_of(f):
    """The AI app's config as it was before EasyRGB, next to it."""
    return f.with_name(f.name + ".antes-do-easyrgb")


def client_connected(c):
    for f in c["files"]:
        if not f.exists():
            continue
        try:
            text = _read_config(f)
            if c["kind"] == "toml" and _toml_has(text):
                return True
            if c["kind"] == "json" and "easyrgb" in (json.loads(text or "{}").get(c["section"]) or {}):
                return True
        except (OSError, ValueError):
            pass
    return False


def list_clients():
    return [{"key": c["key"], "name": c["name"], "hint": c["hint"],
             "found": any(p.exists() for p in c["detect"]), "connected": client_connected(c)} for c in ai_clients()]


def connect_client(key):
    """Adds EasyRGB to that AI app's MCP servers, keeping everything else in the file (and a copy of how it was).
    Returns the files written."""
    from storage import save   # here, not at the top: the server must also start from this file alone
    c = next((c for c in ai_clients() if c["key"] == key), None)
    if not c:
        raise ValueError(f"Unknown AI app: {key}")
    cmd, done = server_command(), []
    for f in c["files"]:
        text = _read_config(f)
        if c["kind"] == "toml":
            had = _toml_has(text)
            rest = _toml_without(text) if had else text
            new = (rest.rstrip() + "\n\n" + _toml_block(cmd)) if rest.strip() else _toml_block(cmd)
        else:
            try:
                data = json.loads(text or "{}")
            except ValueError:
                continue   # arquivo com erro de digitação: não sobrescreve o que a pessoa escreveu
            if not isinstance(data, dict) or not isinstance(data.setdefault(c["section"], {}), dict):
                continue
            had = "easyrgb" in data[c["section"]]
            data[c["section"]]["easyrgb"] = {**c["extra"], **cmd}
            new = json.dumps(data, indent=2, ensure_ascii=False)
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.exists() and not had:
            shutil.copy2(f, _copy_of(f))
        save(f, new, keep_broken=False)
        done.append(f)
    if not done:
        raise ValueError("The AI app's config file has an error; fix it or use Other AI.")
    return done


def disconnect_all():
    """Takes EasyRGB out of every AI app (used by 'Undo everything')."""
    from storage import save
    out = []
    for c in ai_clients():
        for f in c["files"]:
            if not f.exists():
                continue
            try:
                text = _read_config(f)
                if c["kind"] == "toml":
                    new = _toml_without(text) if _toml_has(text) else None
                else:
                    data = json.loads(text or "{}")
                    had = (data.get(c["section"]) or {}).pop("easyrgb", None) is not None
                    new = json.dumps(data, indent=2, ensure_ascii=False) if had else None
                if new is not None:
                    save(f, new, keep_broken=False)
                    out.append(c["key"])
                _copy_of(f).unlink(missing_ok=True)
            except (OSError, ValueError, AttributeError, RuntimeError):
                pass
    return out


def manual_config():
    """For any other AI app: the same server, to copy."""
    cmd = server_command()
    return {"json": json.dumps({"mcpServers": {"easyrgb": cmd}}, indent=2), **cmd}


def install_claude_desktop():
    return connect_client("claude-desktop")


if __name__ == "__main__":
    if "--install-claude-desktop" in sys.argv:
        print("OK:", ", ".join(map(str, install_claude_desktop())), "- restart Claude Desktop.")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")
        serve()
