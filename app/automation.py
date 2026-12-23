# Copyright (C) 2026 lucianookdp. SPDX-License-Identifier: GPL-3.0-or-later.
"""Automação: cores de cada jogo, horários e modo noite. Um passo do motor (auto_tick) roda de poucos em poucos segundos.
rc = o módulo principal, como no phone.py e no updater.py (ele se apresenta ao importar este)."""
import json
import os
import re
import subprocess
import threading
import time

import phone
import vendors

rc = None

# executável -> preset sugerido (o usuário pode trocar ou adicionar outros pela interface)
KNOWN_GAMES = {
    "VALORANT-Win64-Shipping.exe": "Valorant", "Cyberpunk2077.exe": "Cyberpunk 2077", "portal2.exe": "Portal",
    "GTA5.exe": "GTA VI", "GTA5_Enhanced.exe": "GTA VI",
    "cs2.exe": "Fogo", "FortniteClient-Win64-Shipping.exe": "Vaporwave", "Minecraft.Windows.exe": "Matrix",
    "League of Legends.exe": "Ouro", "RocketLeague.exe": "Oceano", "Overwatch.exe": "Pôr do Sol",
    "eldenring.exe": "Fogo", "hollow_knight.exe": "Branco Frio", "DOOMEternalx64vk.exe": "Fogo",
    "DOOMTheDarkAges.exe": "Fogo", "HaloInfinite.exe": "Matrix", "MCC-Win64-Shipping.exe": "Matrix",
    "destiny2.exe": "Oceano", "GenshinImpact.exe": "Oceano", "Hades.exe": "Fogo", "Hades2.exe": "Fogo",
    "Among Us.exe": "Vaporwave",
}
# presets que saíram da lista -> o mais parecido que ficou (regras salvas com o nome antigo não param de funcionar)
GONE_PRESETS = {"Synthwave": "Vaporwave", "Aurora": "Oceano"}
_auto = {"game": None, "late": [], "fired": {}, "status": "", "thread": None}
# clock: brilho pelo relógio | v: brilho que vale agora (a pessoa pode mudar só o desta noite) | todo: falta pintar
_night = {"clock": None, "v": None, "until": None, "todo": False}


def load_auto():
    a = rc._read_json(rc.AUTO_FILE)
    a.setdefault("enabled", True)
    a["games"] = [g for g in a.get("games", []) if isinstance(g, dict)] if isinstance(a.get("games"), list) else []
    a["schedule"] = [s for s in a.get("schedule", []) if isinstance(s, dict)] if isinstance(a.get("schedule"), list) else []
    for rules, key in ((a["games"], "preset"), (a["schedule"], "value")):
        for r in rules:
            if (new := GONE_PRESETS.get(str(r.get(key)))) and r[key] not in rc.user_presets():
                r[key] = new
    a.setdefault("hotkeys", False)
    a["sleep_off"] = bool(a.get("sleep_off", True))
    a["hotkey_map"] = rc.clean_hotkeys(a.get("hotkey_map"))
    a.pop("extras", None)   # sobra da versão com "temperatura do PC" (removida)
    return a


def save_auto(a):
    a = a if isinstance(a, dict) else {}
    rows = lambda k: [x for x in a.get(k) or [] if isinstance(x, dict)] if isinstance(a.get(k), list) else []  # noqa: E731
    clean = {"enabled": bool(a.get("enabled", True)),
             "hotkeys": bool(a.get("hotkeys", False)),
             "sleep_off": bool(a.get("sleep_off", True)),
             "hotkey_map": rc.clean_hotkeys(a.get("hotkey_map")),
             "games": [{"process": str(g["process"]).strip(), "preset": g.get("preset", ""),
                        "enabled": g.get("enabled", True), **({"name": str(g["name"])[:80]} if g.get("name") else {}),
                        **({"effect": g["effect"]} if g.get("effect") in ("static", *rc.EFFECTS) else {}),
                        **({"steam": str(g["steam"])} if str(g.get("steam", "")).isdigit() and len(str(g["steam"])) <= 12 else {})}
                       for g in rows("games") if g.get("process")],
             "schedule": [{"time": str(s["time"])[:5], "action": s.get("action", "preset"), "value": s.get("value"),
                           "enabled": s.get("enabled", True), **({"tag": s["tag"]} if s.get("tag") else {})}
                          for s in rows("schedule") if re.fullmatch(r"\d{2}:\d{2}", str(s.get("time", ""))[:5])]}
    rc._save(rc.AUTO_FILE, json.dumps(clean, indent=2, ensure_ascii=False))
    return clean


def running_processes():
    """Nomes dos executáveis abertos (em minúsculas)."""
    try:
        return set(vendors.process_table())
    except Exception:
        pass
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line.startswith('"')}


_cover_cache = {}


def game_cover_colors(appid):
    """Cores da capa de um jogo da Steam (a mesma conta da imagem), guardadas na memória. Sem capa: None."""
    import games
    if appid in _cover_cache:
        return _cover_cache[appid]
    colors = None
    f = games.cover_file(appid)
    try:
        if f and f.stat().st_size <= rc.IMAGE_MAX_BYTES:
            colors = rc.image_colors(f.read_bytes())
    except (OSError, ValueError):
        colors = None
    _cover_cache[appid] = colors
    return colors


KEYBOARD_FX = ("teclas", "estrelas", "tela")   # na tela do app, só o teclado oferece estes


def rule_look(rule):
    """O que muda enquanto o jogo está aberto: a capa dele (preset "@capa") ou o preset e, se a regra tiver um, o efeito."""
    if rule.get("preset") == "@capa":
        colors = game_cover_colors(str(rule.get("steam") or ""))
        look = colors and {"palette": colors, "overrides": {}, "hw": {}}
    else:
        look = rc.preset_look(rc.find_preset(rule.get("preset", ""))[0])
    kind = rule.get("effect")
    if not look or not kind:
        return look
    devs = rc.all_devices(rc.client())
    now = rc.layout_of(devs)
    look = rc.remap_state(look, now)
    ui = look.get("ui") or rc.remap_state(rc.load_state() or {}, now).get("ui") or {}
    if kind in KEYBOARD_FX:   # o resto do PC continua como está
        kbs = [str(i) for i, d in enumerate(devs) if rc.dev_type(d) == "KEYBOARD"]
        ui = dict(ui, pfx={**(ui.get("pfx") or {}), **dict.fromkeys(kbs, kind)})
        hw = {k: v for k, v in look["hw"].items() if k not in kbs}
    else:
        ui, hw = dict(ui, effect=kind, pfx={}), {}
    return dict(look, ui=ui, hw=hw, layout=now)


def game_rule(auto, running):
    """Primeira regra de jogo ativa cujo executável está aberto (ou None)."""
    if not auto.get("enabled", True):
        return None
    for g in auto.get("games", []):
        if g.get("enabled", True) and str(g.get("process", "")).lower() in running:
            return g
    return None


def due_schedules(auto, now_hm, today, fired):
    """Horários que devem disparar agora; 'fired' guarda {índice: data} para disparar uma vez por dia."""
    if not auto.get("enabled", True):
        return []
    due = []
    for i, s in enumerate(auto.get("schedule", [])):
        if s.get("enabled", True) and s.get("time") == now_hm and fired.get(i) != today:
            fired[i] = today
            due.append(s)
    return due


def clock():
    return time.strftime("%H:%M")


def night_now(auto, hm):
    """(brilho, até que horas) pelos horários de brilho com hora para acabar, como o modo noite; (None, None) fora deles.
    Pelo relógio, e não por um aviso na hora exata: o PC pode ter ligado, acordado ou saído de um jogo depois."""
    rows = sorted((s for s in auto.get("schedule", []) if auto.get("enabled", True) and s.get("enabled", True)
                   and s.get("time") and s.get("action") in ("brightness", "restore")), key=lambda s: s["time"])
    if all(s["action"] == "brightness" for s in rows):
        return None, None
    i = max((i for i, s in enumerate(rows) if s["time"] <= hm), default=len(rows) - 1)   # nenhum hoje: o último de ontem
    if rows[i]["action"] == "restore":
        return None, None
    return rc._num(rows[i].get("value"), 30, 5, 100), rows[(i + 1) % len(rows)]["time"]


def night_tick(auto):
    """Entra e sai do modo noite, e insiste até conseguir pintar. True: ele acabou neste passo."""
    value, _night["until"] = night_now(auto, rc.clock())
    changed = value != _night["clock"]
    if changed:
        _night.update(clock=value, v=value, todo=True)
        rc.diag("night", level=value, until=_night["until"])
        rc._bump()   # a tela aberta passa a mostrar o brilho de agora
    if _night["todo"] and rc.openrgb_running():
        _night["todo"] = not rc.restore_look()
    return changed and value is None


def level(brightness):
    """O brilho que os aparelhos mostram: o do visual ou, à noite, o do modo noite."""
    return brightness if _night["v"] is None else _night["v"]


def set_level(b):
    """A pessoa mexeu no brilho: à noite muda só o desta noite. Devolve o brilho que fica salvo no visual."""
    if _night["clock"] is None:
        _night["v"] = None
        return b
    _night["v"] = b
    return rc._num((rc.load_state() or {}).get("brightness"), 100, 0, 100)


def run_schedule(s):
    act, val = s.get("action"), s.get("value")
    if act == "off":
        rc.stop_effect()
        rc.turn_off()
    elif act == "restore":
        rc.apply_saved()
    elif act == "brightness":
        _night["v"] = rc._num(val, 30, 5, 100)
        rc.apply_saved()
    elif act == "preset":
        name, _ = rc.find_preset(str(val or ""))
        if name:
            rc.apply_saved(persist=True, preset=name)


def chose_colors():
    """Cores escolhidas durante um jogo valem até ele fechar (e ficam salvas)."""
    if game := _auto["game"]:   # lido uma vez: ele pode fechar neste instante
        game["look"] = {}


def game_look():
    """Mudanças do modo jogo sobre o visual salvo ({} fora do jogo)."""
    return dict((_auto.get("game") or {}).get("look") or {})


def auto_tick():
    """Um passo do motor de automação (chamado a cada poucos segundos)."""
    rc.heartbeat()
    rc.layout_tick()
    rc.vendor_tick()
    auto = load_auto()
    morning = night_tick(auto)
    if not _auto["game"] and not (auto.get("enabled", True) and (auto.get("games") or auto.get("schedule"))):
        return   # sem regras: não gasta nada
    if not rc.openrgb_running():
        return
    rule = game_rule(auto, rc.running_processes()) if auto.get("games") else None
    cur = _auto["game"]
    if rule and (not cur or cur["process"] != rule["process"]):
        look = rule_look(rule)
        if look:
            rc.apply_saved(**look)   # não salva: ao fechar o jogo volta ao normal
            _auto["game"] = dict(rule, look=look)
            rc.diag("game-on", process=rule.get("process"), preset=rule.get("preset"))
    elif not rule and cur:
        rc.diag("game-off", process=cur.get("process"), late=len(_auto["late"]))
        cur["look"] = {}
        for s in _auto["late"]:
            run_schedule(s)
        if not _auto["late"]:
            rc.apply_saved()
        _auto.update(game=None, late=[])   # só depois de pintar: se falhar, tenta de novo no próximo passo
    for s in due_schedules(auto, rc.clock(), time.strftime("%Y-%m-%d"), _auto["fired"]):
        if morning if s.get("action") == "restore" else s.get("action") == "brightness" and night_now(auto, s["time"])[0] is not None:
            continue   # night_tick já cuidou, sem acender o que está apagado nem trocar uma cor em teste
        if _auto["game"]:   # jogando, o jogo tem prioridade: o horário vale quando ele fechar
            _auto["late"].append(s)
        else:
            run_schedule(s)


def auto_step():
    """Um passo do motor que nunca derruba o app. O erro aparece na tela até um passo dar certo."""
    try:
        auto_tick()
        _auto["status"] = ""
    except Exception as e:
        _auto["status"] = str(e) or repr(e)


def start_auto_engine(interval=4):
    def loop():
        while True:
            auto_step()
            try:
                phone.sync(rc)
            except Exception as e:
                rc.log_error("celular", e)
            time.sleep(interval)
    if not _auto["thread"]:
        _auto["thread"] = threading.Thread(target=loop, daemon=True)
        _auto["thread"].start()


def open_windows():
    """[(título, caminho do .exe)] das janelas que aparecem na barra de tarefas. Só lê o que o Windows informa."""
    import ctypes
    from ctypes import wintypes as w
    user32, k32, dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32"), ctypes.WinDLL("dwmapi")
    for f in (user32.IsWindowVisible, user32.GetWindowTextLengthW):
        f.argtypes = [w.HWND]
    user32.GetWindow.argtypes, user32.GetWindow.restype = [w.HWND, w.UINT], w.HWND
    user32.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
    user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
    k32.OpenProcess.restype, k32.CloseHandle.argtypes = w.HANDLE, [w.HANDLE]
    k32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    out = []

    def each(h, _):
        n, hidden = user32.GetWindowTextLengthW(h), w.DWORD()
        # de verdade na tela: tem título, não é de outra janela (4) nem uma barrinha de ferramentas (0x80)
        if not n or not user32.IsWindowVisible(h) or user32.GetWindow(h, 4) or user32.GetWindowLongW(h, -20) & 0x80:
            return True
        dwm.DwmGetWindowAttribute(h, 14, ctypes.byref(hidden), 4)   # 14: aberta, mas escondida pelo Windows (apps suspensos)
        if hidden.value:
            return True
        title, path, size, pid = ctypes.create_unicode_buffer(n + 1), ctypes.create_unicode_buffer(1024), w.DWORD(1024), w.DWORD()
        user32.GetWindowTextW(h, title, n + 1)
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        proc = k32.OpenProcess(0x1000, False, pid.value)   # só perguntar o nome: funciona também com programa de administrador
        if proc:
            if k32.QueryFullProcessImageNameW(proc, 0, path, ctypes.byref(size)) and title.value.strip():
                out.append((title.value.strip(), path.value))
            k32.CloseHandle(proc)
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)(each), 0)
    return out


def open_programs():
    """Programas abertos, para escolher um jogo sem digitar o nome do arquivo: os jogos instalados que estão abertos
    primeiro. O EasyRGB, o OpenRGB e os programas do Windows ficam de fora."""
    windows = os.environ.get("SystemRoot", r"C:\Windows").lower() + "\\"
    games, out = {g["process"].lower(): g for g in find_installed_games()}, {}
    for title, path in open_windows():
        exe = path.rsplit("\\", 1)[-1]
        key = exe.lower()
        if not path.lower().startswith(windows) and key not in ("easyrgb.exe", "openrgb.exe") and title != rc.APP_NAME:
            out.setdefault(key, {"process": exe, "name": title[:80], **{k: v for k, v in games.get(key, {}).items() if k in ("name", "preset", "steam")}})
    return sorted(out.values(), key=lambda p: (p["process"].lower() not in games, p["name"].lower()))


def find_installed_games(force=False):
    """Jogos instalados (Steam, Epic, GOG, Ubisoft, EA, Xbox, Riot, Battle.net), com o executável principal."""
    import games
    return games.find_games(KNOWN_GAMES, force=force)
