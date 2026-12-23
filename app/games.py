# Copyright (C) 2026 lucianookdp
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional term under GPL section 7(b), author credit: see NOTICE
"""Acha os jogos instalados no PC lendo o que cada loja registra (não só uma lista fixa de jogos).

Steam (manifests de cada biblioteca), Epic (manifests .item), GOG e Ubisoft (registro do Windows), EA app e
Xbox / Microsoft Store (pastas e MicrosoftGame.config), Riot e Battle.net. Para cada jogo, escolhe o executável
principal (ignora instalador, launcher, anti-cheat, crash reporter...). Rápido: só olha a pasta de cada jogo.
"""
import json
import os
import re
import time
from pathlib import Path

# executáveis que não são o jogo. A palavra precisa começar ali (UnityCrashHandler, vc_redist): no meio de outra,
# como "patch" em Dispatch e "server" em Observer, não conta. No fim, só as que não se confundem com um nome.
_SKIP = re.compile(r"(?:(?<![A-Za-z])|(?=[A-Z]))(?i:unins|setup|install|redist|vcredist|dxsetup|directx|dotnet|crash|report|"
                   r"launcher|helper|updat|patch|easyanticheat|eac(?![a-z])|battleye|beservice|cef|webhelper|server|editor|"
                   r"benchmark|config|settings|prereq|ue\d?prereq|cleanup|repair|register|uploader|overlay|tool|"
                   r"activation|touchup|unitycrash|eosbootstrap|start_protected)|"
                   r"(?i:launcher|setup|installer|updater|helper|handler|reporter)\d*$")
# o que a Steam instala mas não é jogo
_NOT_GAMES = re.compile(r"redistributable|steamworks|steamvr|\bproton\b|steam linux runtime|wallpaper engine|"
                        r"soundtrack|dedicated server|\bsdk\b|benchmark|demo$|driver booster|lossless scaling|blender|"
                        r"rpg maker|fl studio|soundpad|voicemod|aseprite|krita|vtube|obs studio|3dmark|furmark|"
                        r"cpu-z|gpu-z|msi afterburner|playtest", re.I)
_cache = {"t": 0.0, "v": None}


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _junk(name, game):
    """Instalador, launcher, anti-cheat...: tudo menos o que tem o nome do próprio jogo (Crash Bandicoot)."""
    n = _norm(name)
    if len(n) > 3 and game.startswith(n):
        return False
    return bool(_SKIP.search(name.lower() if name.isupper() else name))


def pick_exe(folder, name="", depth=4):
    """Executável principal de uma pasta de jogo (o mais provável, pela pontuação)."""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    base, best, best_score = len(folder.parts), None, -1e9
    want = _norm(name)
    for dirpath, dirnames, filenames in os.walk(folder):
        if len(Path(dirpath).parts) - base >= depth:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if not _junk(d, want) and not d.startswith(".")]
        for f in filenames:
            base_name = f[:-4].replace("Win64-Shipping", "")
            if not f.lower().endswith(".exe") or _junk(base_name, want):
                continue
            p = Path(dirpath) / f
            stem = _norm(base_name)
            score = 0.0
            if "shipping" in f.lower():
                score += 4
            if want and stem and (stem in want or want in stem):
                score += 6
            if "binaries" in dirpath.lower() and "win64" in dirpath.lower():
                score += 2
            try:
                score += min(4.0, p.stat().st_size / 50e6)   # o jogo costuma ser o executável maior
            except OSError:
                pass
            score -= (len(Path(dirpath).parts) - base) * 0.3
            if score > best_score:
                best, best_score = p, score
    return best


# as imagens da Steam, da mais colorida para a menos
_COVERS = ("header.jpg", "library_header.jpg", "library_600x900.jpg", "library_capsule.jpg", "library_hero.jpg")


def steam_root():
    """Pasta onde a Steam está instalada (registro; se não houver, o lugar padrão)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            p = Path(winreg.QueryValueEx(k, "SteamPath")[0])
            if p.is_dir():
                return p
    except OSError:
        pass
    return Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam"


def cover_file(appid, root=None):
    """Imagem de capa de um jogo da Steam, que a própria Steam já guarda neste PC. Só lê; nunca toca no jogo.
    appid: só dígitos (qualquer outra coisa é recusada, para não sair da pasta de capas)."""
    if not isinstance(appid, str) or not appid.isdigit() or len(appid) > 12:
        return None
    folder = (Path(root) if root else steam_root()) / "appcache" / "librarycache" / appid
    for name in _COVERS:   # soltas na pasta ou, nos jogos mais novos, em subpastas de nome sorteado: vale a mais recente
        found = [f for f in (folder / name, *folder.glob("*/" + name)) if f.is_file()]
        if found:
            return max(found, key=lambda f: f.stat().st_mtime)
    return None


def _vdf_paths(vdf):
    try:
        return [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text("utf-8", "ignore"))]
    except OSError:
        return []


def steam_games():
    roots = [steam_root()]
    roots += _vdf_paths(roots[0] / "steamapps" / "libraryfolders.vdf")
    for lib in dict.fromkeys(roots):
        apps = lib / "steamapps"
        for acf in apps.glob("appmanifest_*.acf"):
            try:
                txt = acf.read_text("utf-8", "ignore")
            except OSError:
                continue
            name = (re.search(r'"name"\s+"([^"]+)"', txt) or [None, ""])[1]
            inst = (re.search(r'"installdir"\s+"([^"]+)"', txt) or [None, ""])[1]
            if name and inst and not _NOT_GAMES.search(name):
                yield name, apps / "common" / inst, "Steam", acf.stem.rsplit("_", 1)[-1]


def epic_games():
    man = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    for item in man.glob("*.item"):
        try:
            j = json.loads(item.read_text("utf-8", "ignore"))
        except (OSError, ValueError):
            continue
        cats = [str(c).lower() for c in j.get("AppCategories", [])]
        if cats and "games" not in cats:
            continue
        loc, exe = j.get("InstallLocation"), j.get("LaunchExecutable")
        if loc:
            yield j.get("DisplayName") or Path(loc).name, Path(loc), "Epic", (Path(loc) / exe) if exe else None


def _reg_subkeys(root, path):
    try:
        import winreg
        with winreg.OpenKey(root, path) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                name = winreg.EnumKey(k, i)
                with winreg.OpenKey(k, name) as sk:
                    vals = {}
                    for j in range(winreg.QueryInfoKey(sk)[1]):
                        n, v, _ = winreg.EnumValue(sk, j)
                        vals[n] = v
                    yield name, vals
    except OSError:
        return


def registry_games():
    import winreg
    hk = winreg.HKEY_LOCAL_MACHINE
    for _, v in _reg_subkeys(hk, r"SOFTWARE\WOW6432Node\GOG.com\Games"):   # GOG
        if v.get("path"):
            exe = Path(v["path"]) / v["exe"] if v.get("exe") else None
            yield v.get("gameName") or Path(v["path"]).name, Path(v["path"]), "GOG", exe
    for _, v in _reg_subkeys(hk, r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs"):   # Ubisoft Connect
        if v.get("InstallDir"):
            p = Path(v["InstallDir"])
            yield p.name, p, "Ubisoft", None
    for root in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                 r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):   # Battle.net e EA
        for _, v in _reg_subkeys(hk, root):
            pub = str(v.get("Publisher", ""))
            if re.search(r"blizzard|electronic arts|riot games", pub, re.I) and v.get("InstallLocation"):
                name = str(v.get("DisplayName", ""))
                if re.search(r"battle\.net|ea app|origin|riot client|vanguard", name, re.I):
                    continue
                yield name, Path(v["InstallLocation"]), pub.split()[0], None


def folder_games():
    for drive in ("C:", "D:", "E:", "F:"):
        xbox = Path(drive + "\\XboxGames")
        for g in (xbox.iterdir() if xbox.exists() else []):   # Xbox / Microsoft Store
            cfg = g / "Content" / "MicrosoftGame.config"
            exe = None
            try:
                m = re.search(r'<Executable\s+Name="([^"]+)"', cfg.read_text("utf-8", "ignore"))
                exe = g / "Content" / m.group(1) if m else None
            except OSError:
                pass
            yield g.name, g / "Content", "Xbox", exe
    for ea in (Path(r"C:\Program Files\EA Games"), Path(r"C:\Program Files (x86)\Origin Games")):
        for g in (ea.iterdir() if ea.exists() else []):
            if g.is_dir():
                yield g.name, g, "EA", None
    riot = Path(r"C:\Riot Games")
    for name, rel in (("VALORANT", r"VALORANT\live\ShooterGame\Binaries\Win64\VALORANT-Win64-Shipping.exe"),
                      ("League of Legends", r"League of Legends\Game\League of Legends.exe")):
        if (riot / rel).exists():
            yield name, riot / rel.split("\\")[0], "Riot", riot / rel


def find_games(known=None, force=False):
    """Lista [{"name", "process", "path", "source", "preset"}] dos jogos instalados (cache de 10 min)."""
    if not force and _cache["v"] is not None and time.time() - _cache["t"] < 600:
        return _cache["v"]
    known = {k.lower(): (k, v) for k, v in (known or {}).items()}
    found = {}

    def add(name, folder, source, exe=None, steam=None):
        exe = Path(exe) if exe and Path(exe).exists() else None
        if not exe and folder:
            # um executável conhecido na pasta ganha de tudo (ex.: o GTA tem vários .exe)
            exe = next((Path(dp) / f for dp, _, fs in os.walk(folder) for f in fs if f.lower() in known), None) \
                if Path(folder).is_dir() else None
            exe = exe or pick_exe(folder, name)
        if not exe:
            return
        if any(_norm(v["name"]) == _norm(name) for v in found.values()):
            return   # o mesmo jogo por outra loja (ex.: VALORANT pela Epic e pela Riot)
        proc = exe.name
        k = known.get(proc.lower())
        found.setdefault(proc.lower(), {"name": str(name).strip(), "process": k[0] if k else proc,
                                         "path": str(exe), "source": source, "preset": k[1] if k else "",
                                         **({"steam": steam} if cover_file(steam) else {})})   # sem capa: não há cores dela

    for item in _safe(steam_games):
        add(item[0], item[1], item[2], steam=item[3] if len(item) > 3 else None)
    for gen in (folder_games, registry_games, epic_games):   # Riot/Xbox antes da Epic (que lista launchers)
        for name, folder, source, exe in _safe(gen):
            add(name, folder, source, exe)
    out = sorted(found.values(), key=lambda g: g["name"].lower())
    _cache.update(t=time.time(), v=out)
    return out


def _safe(gen):
    try:
        yield from gen()
    except Exception:
        return
