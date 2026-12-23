# Copyright (C) 2026 lucianookdp
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional term under GPL section 7(b), author credit: see NOTICE
"""EasyRGB v1 - controlador RGB por paletas, em cima do OpenRGB (servidor SDK na porta 6742).

Uso:
  python rgb_controller.py                 -> abre a interface no navegador
  python rgb_controller.py aplicar gta6    -> aplica um preset (busca por parte do nome)
  python rgb_controller.py aplicar "#FF2E88 #9B3DFF 00D9C8" [--brilho 80] [--modo gradiente|alternado|zona] [--gravar]
  python rgb_controller.py ia perfil.json   (ou JSON pelo stdin com "-") -> perfil de cores feito por um agente de IA
  python rgb_controller.py listar          -> mostra dispositivos, zonas e efeitos do chip
  python rgb_controller.py detectar        -> relatório JSON do PC para um agente de IA configurar tudo
  python rgb_controller.py configurar pc.json   (ou "-") -> salva o perfil do PC feito pelo agente
  python rgb_controller.py conectar        -> abre o OpenRGB (servidor SDK)
  python rgb_controller.py automacao [regras.json | -]  -> mostra ou salva jogos e horários automáticos
  python rgb_controller.py jogos           -> jogos conhecidos instalados (Steam, Epic, Riot...)
  python rgb_controller.py iniciar-com-windows [sim|nao]
  python rgb_controller.py compartilhar    -> código EASYRGB1-... do visual atual
  python rgb_controller.py importar EASYRGB1-...
  python rgb_controller.py desligar
"""
import json
import math
import os
import re
import select
import shutil
import struct
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

# Dois jeitos de rodar: pelo código (python app/rgb_controller.py) ou empacotado (EasyRGB.exe, sem precisar de Python).
FROZEN = bool(getattr(sys, "frozen", False))
SRC = Path(__file__).resolve().parent
# HERE = dados que mudam (estado, perfil do PC, presets do usuário, log); RES = arquivos que vêm com o app.
HERE = Path(sys.executable).resolve().parent / "app" if FROZEN else SRC
RES = Path(getattr(sys, "_MEIPASS", SRC))
ROOT = HERE.parent   # pasta do EasyRGB
if FROZEN:
    HERE.mkdir(exist_ok=True)
sys.path.insert(0, str(SRC))
import phone  # noqa: E402  (controlar pelo celular)
import automation  # noqa: E402  (jogos, horários e modo noite)
from automation import (  # noqa: E402, F401  (também para os testes)
    KNOWN_GAMES, _auto, _night, auto_tick, chose_colors, clock, due_schedules, find_installed_games, game_cover_colors, game_look,
    game_rule, level, load_auto, night_now, night_tick, rule_look, run_schedule, running_processes, save_auto, set_level,
    start_auto_engine)
import updater  # noqa: E402  (atualização pelo GitHub)
import vendors  # noqa: E402  (pontes com G HUB e outros programas de fabricante)
from storage import broken as _broken, read_json as _read_json, save as _save  # noqa: E402

automation.rc = sys.modules[__name__]
# Bibliotecas ficam dentro do app, separadas por versão do Python (Pillow e outras têm partes compiladas:
# as de um Python não servem em outro). Se o Python do PC mudar, o app instala de novo sozinho.
LIB = HERE / "lib" / f"py{sys.version_info[0]}{sys.version_info[1]}"
REQUIREMENTS = SRC / "requirements.txt"   # versões fixas, com SHA-256
sys.path.insert(0, str(HERE / "lib"))   # pasta antiga: só as bibliotecas sem partes compiladas servem
sys.path.insert(0, str(LIB))


def ensure_libs():
    """Instala as bibliotecas para o Python atual, uma vez (usa a internet só nessa hora)."""
    if FROZEN:   # o .exe já vem com tudo
        return True
    want = sys.version + "\n" + REQUIREMENTS.read_text(encoding="utf-8")
    try:
        have = (LIB / ".ok").read_text(encoding="utf-8")
    except OSError:
        have = None
    if have == want:   # lista mudou: instala de novo
        return True
    py = Path(sys.executable).with_name("python.exe")
    exe = py if py.exists() else Path(sys.executable)
    try:
        r = subprocess.run([str(exe), "-m", "pip", "install", "--disable-pip-version-check", "-q", "--upgrade",
                            "--target", str(LIB), "--require-hashes", "-r", str(REQUIREMENTS)], capture_output=True, text=True, timeout=900,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        print("Não consegui instalar as bibliotecas:", e)
        return False
    if r.returncode == 0:
        (LIB / ".ok").write_text(want, encoding="utf-8")
        import importlib
        importlib.invalidate_caches()
        return True
    print("pip falhou:", (r.stderr or r.stdout)[-800:])
    return False


PALETTES_FILE = RES / "palettes.json"
STATE_FILE = HERE / "last_state.json"
CLAUDE_FILE = HERE / "claude_color.json"
# O OpenRGB é o único que roda como administrador. Por isso fica onde só um administrador altera os arquivos, com os
# ajustes dele também ali (ele carrega os plugins que achar ao lado). Quem põe ali é o "1-Configurar (admin).ps1"
PROTECTED = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "EasyRGB"
OPENRGB_EXE = PROTECTED / "OpenRGB 1.1" / "OpenRGB.exe"
OPENRGB_TASK = "EasyRGB OpenRGB"
APP_NAME = "EasyRGB"
REPO = "lucianookdp/EasyRGB"   # de onde vêm as atualizações (GitHub Releases)
VERSION = "1.5.0"
UI_PORT = 6750
SDK_PORT = 6742

_lock = threading.RLock()
_client = None
_effect = {"thread": None, "stop": threading.Event(), "on": False}


# ---------------------------------------------------------------- cores
def parse_colors(text):
    """Aceita '#FF00AA', 'ff00aa', '#f0a', 'rgb(255,0,170)', separados por espaço, vírgula, ; ou linhas."""
    if isinstance(text, list):
        text = " ".join(str(t) for t in text)
    if not isinstance(text, str):
        return []
    out = []
    pat = r"rgb\s*\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)|#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b|\b([0-9a-fA-F]{6})\b"
    for m in re.finditer(pat, text or "", re.I):
        if m.group(1):
            out.append(tuple(min(255, int(m.group(i))) for i in (1, 2, 3)))
            continue
        h = m.group(4) or m.group(5)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        out.append(tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)))
    return out


def to_hex(c):
    return "#%02X%02X%02X" % tuple(c)


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(colors, n, offset=0.0):
    """n cores ao longo da paleta. offset (0..1) desloca em círculo, para o efeito 'fluir'."""
    if n <= 0:
        return []
    if len(colors) == 1:
        return [colors[0]] * n
    if offset:
        ring, segs = colors + [colors[0]], len(colors)
        pos = [((i / n) + offset) % 1.0 for i in range(n)]
    else:
        ring, segs = colors, len(colors) - 1
        pos = [i / max(1, n - 1) for i in range(n)]
    res = []
    for p in pos:
        x = p * segs
        k = min(int(x), segs - 1)
        res.append(lerp(ring[k], ring[k + 1], x - k))
    return res


def scale(c, brightness):
    f = max(0, min(100, brightness)) / 100.0
    return tuple(round(v * f) for v in c)


def zone_colors(n, zi, palette, mode, offset=0.0):
    """Cores de uma zona com n LEDs (zi = posição da zona, usada no modo 'uma cor por zona')."""
    if n <= 0:
        return []
    if mode == "zona" or n == 1:
        k = int(offset * len(palette)) if offset else 0
        return [palette[(zi + k) % len(palette)]] * n
    if mode == "alternado":
        k = int(offset * len(palette)) if offset else 0
        return [palette[(i + k) % len(palette)] for i in range(n)]
    return gradient(palette, n, offset)


def colors_for_device(dev, palette, mode, offset=0.0, zone_over=None):
    """zone_over: {"<índice da zona>": "#RRGGBB"} -> zona inteira numa cor escolhida à mão."""
    zone_over = zone_over or {}
    out = []
    for zi, zone in enumerate(dev.zones):
        fixed = parse_colors(zone_over.get(str(zi), ""))
        n = len(zone.leds)
        out += [fixed[0]] * n if fixed else zone_colors(n, zi, palette, mode, offset)
    return out


def clean_groups(groups):
    """Os grupos de módulos que fazem sentido (vêm da tela, de uma IA ou de um arquivo antigo)."""
    return [g for g in groups if isinstance(g, dict) and isinstance(g.get("ids"), list)] if isinstance(groups, list) else []


def plan_colors(devs, ids, palette, mode, offset, overrides, groups):
    """Calcula as cores de cada dispositivo.
    groups: [{"ids": [1, 2], "mode": "mirror" | "span"}]
      mirror = os dispositivos do grupo ficam iguais (o primeiro manda nas cores fixas por zona)
      span   = o grupo vira uma fita só: o gradiente atravessa todos os módulos em sequência
    """
    overrides = dict(overrides or {})
    result, done = {}, set()
    for g in groups or []:
        members = [i for i in g.get("ids", []) if i in ids and i < len(devs)]
        if len(members) < 2:
            continue
        lead = overrides.get(str(members[0]))
        for i in members[1:]:  # cores fixas por zona sempre iguais dentro de um grupo
            if lead:
                overrides[str(i)] = dict(lead)
            else:
                overrides.pop(str(i), None)
        if g.get("mode") != "span":
            continue
        per = {i: [] for i in members}
        for zi in range(max(len(devs[i].zones) for i in members)):
            segs = [(i, len(devs[i].zones[zi].leds)) for i in members if zi < len(devs[i].zones)]
            base = zone_colors(sum(n for _, n in segs), zi, palette, mode, offset)
            pos = 0
            for i, n in segs:
                fixed = parse_colors((overrides.get(str(i)) or {}).get(str(zi), ""))
                per[i] += [fixed[0]] * n if fixed else base[pos:pos + n]
                pos += n
        result.update(per)
        done.update(members)
    for i in ids:
        if i not in done and i < len(devs):
            result[i] = colors_for_device(devs[i], palette, mode, offset, overrides.get(str(i)))
    # cor por tecla/LED ("L<índice>"), usada nas teclas em destaque do teclado
    for i, cols in result.items():
        for k, v in (overrides.get(str(i)) or {}).items():
            if str(k).startswith("L") and str(k)[1:].isdigit() and int(str(k)[1:]) < len(cols):
                c = parse_colors(v)
                if c:
                    cols[int(str(k)[1:])] = c[0]
    return result


# ---------------------------------------------------------------- OpenRGB
def openrgb_running():
    """O servidor do OpenRGB responde. O programa estar aberto não basta: para isso existe o openrgb_open()."""
    import socket
    s = socket.socket()
    s.settimeout(0.4)
    try:
        s.connect(("127.0.0.1", SDK_PORT))
        return True
    except OSError:
        return False
    finally:
        s.close()


def start_openrgb():
    """Abre o OpenRGB como servidor SDK, como administrador (para acessar o chip RGB da placa), pela tarefa do Windows
    que o configurador criou: não pede permissão."""
    if openrgb_running():
        return True
    # aberto e mudo: quase sempre só está iniciando (4 a 8 s). Espera, para não abrir um segundo ao mesmo tempo
    if openrgb_open() and _wait_openrgb(20):
        return True
    if not OPENRGB_EXE.exists():   # primeira vez, ou acabou de atualizar da 1.4, que tinha o OpenRGB na pasta do EasyRGB
        setup()
        if not OPENRGB_EXE.exists():
            raise RuntimeError("Falta instalar o OpenRGB. Tente de novo e aceite o pedido de administrador do Windows.")
    if subprocess.run(["schtasks", "/run", "/tn", OPENRGB_TASK], capture_output=True,
                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0:
        return _wait_openrgb(60)
    # sem a tarefa (a pessoa usa uma conta comum do Windows): pede administrador
    # só "--server": o OpenRGB roda como servidor invisível, sem janela e sem ícone próprio na bandeja
    # (o ícone que aparece é só o do EasyRGB). "--startminimized" criaria um segundo ícone.
    args = f'--server --noautoconnect --config "{PROTECTED / "config"}"'
    ps = (f"Start-Process -FilePath '{_ps(OPENRGB_EXE)}' -ArgumentList '{_ps(args)}' -Verb RunAs -WindowStyle Hidden "
          f"-WorkingDirectory '{_ps(OPENRGB_EXE.parent)}'")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))   # sem piscar janela (atrapalha jogos)
    return _wait_openrgb(60)


def _wait_openrgb(tries):
    for _ in range(tries):  # a detecção de hardware leva alguns segundos
        if openrgb_running():
            time.sleep(1.5)
            return True
        time.sleep(0.5)
    return False


def wait_for_devices(cl, expected, timeout=20, step=1.0):
    """OpenRGB recém-aberto acha os aparelhos aos poucos (o teclado chega uns 10 a 15 s depois). Espera a lista
    chegar ao tamanho que estava salvo, para a primeira tela e a primeira pintura já saírem completas."""
    end = time.time() + timeout
    while len(cl.devices) < expected and time.time() < end:
        time.sleep(step)
        try:
            cl.update()
        except Exception:
            break
    return len(cl.devices)


def _saved_count():
    """Quantos aparelhos o OpenRGB mostrava quando o visual foi salvo."""
    return len([x for x in saved_layout() if not x.startswith("virtual:")])


def _fix_library():
    """Três ajustes na biblioteca do OpenRGB."""
    from openrgb import network, orgb, utils
    if hasattr(orgb.Zone, "leds_max"):
        return
    # 1. ela lê quantas luzes cada saída aceita (mínimo e máximo) e joga fora; a tela precisa disso
    read_zone = orgb.Zone._update

    def _update(self, data):
        self.leds_min, self.leds_max = data.leds_min, data.leds_max
        read_zone(self, data)
    orgb.Zone.leds_min = orgb.Zone.leds_max = 0
    orgb.Zone._update = _update
    # 2. o OpenRGB 1.1 às vezes esquece uma pergunta na fila do aparelho até chegar outro pacote para ele, e as luzes ficavam
    # 10 s paradas esperando. Sem resposta em 0,1 s, um pacote de cor vazio acorda a fila (ele recusa: não muda luz nenhuma)
    net = network.NetworkClient
    ask, read = net.requestDeviceData, net.read

    def request_awake(self, device):
        self.asked = device
        try:
            ask(self, device)
        finally:
            self.asked = None

    def read_awake(self):
        for _ in range(100):   # 10 s, o limite da biblioteca
            if self.asked is None or not self.connected or select.select([self.sock], [], [], 0.1)[0]:
                try:
                    return read(self)
                except RuntimeError as e:   # na queda ela solta a mesma trava duas vezes, e esse erro escondia a queda
                    if self.connected:
                        raise
                    raise utils.OpenRGBDisconnected() from e
            self.sock.send(struct.pack("4sIII", b"ORGB", self.asked, utils.PacketType.RGBCONTROLLER_UPDATELEDS, 0))
        self.stop_connection()
        raise utils.OpenRGBDisconnected("sem resposta")
    net.asked, net.requestDeviceData, net.read = None, request_awake, read_awake

    # 3. se o OpenRGB fecha no meio de uma resposta, ela não percebe e fica lendo para sempre, com o app travado junto
    class Socket(network.socket.socket):
        def recv(self, *a):
            return super().recv(*a) or self._gone()

        def recv_into(self, *a):
            return super().recv_into(*a) or self._gone()

        def _gone(self):
            raise ConnectionResetError("o OpenRGB fechou")
    network.socket = SimpleNamespace(**{**vars(network.socket), "socket": Socket})


def client(refresh=False, autostart=True):
    """Conexão com o OpenRGB. refresh=True relê a lista de dispositivos (mais lento)."""
    global _client
    with _lock:
        if _client is not None:
            if not refresh:
                return _client
            try:
                _client.update()
                return _client
            except Exception:
                _client = None
        fresh = not openrgb_running()
        if fresh:
            if not autostart or not start_openrgb():
                raise RuntimeError("OpenRGB não está rodando (servidor SDK na porta 6742).")
        from openrgb import OpenRGBClient
        _fix_library()
        last = None
        for _ in range(10 if autostart else 1):   # quem não abre o OpenRGB (a tela, as rotinas) tenta de novo por conta própria
            try:
                _client = OpenRGBClient("127.0.0.1", SDK_PORT, APP_NAME)
                if fresh:
                    wait_for_devices(_client, _saved_count())
                diag("openrgb-connected", devices=[getattr(d, "name", None) for d in _client.devices])
                return _client
            except Exception as e:  # servidor ainda subindo
                last = e
                time.sleep(1)
        diag("openrgb-refused", error=repr(last))
        raise RuntimeError(friendly_error(ConnectionError())[1])


_vend = {"t": 0.0, "devs": [], "keys": [], "sig": None}


def vendor_devices(openrgb_devs=()):
    """Dispositivos controlados por cima do programa do fabricante (G HUB...). Só entra o que existe neste PC
    e não foi desligado pela IA no pc.json ("vendors": {"logitech": {"enabled": false}})."""
    if os.environ.get("EASYRGB_NO_VENDORS"):
        return []
    cfg = (load_pc() or {}).get("vendors") or {}
    # "já visto pelo OpenRGB" também vale para o que o layout salvo diz que existe: logo depois de ligar o PC o
    # OpenRGB leva uns 15 s para achar o teclado, e o "todas as luzes Logitech" ficaria no lugar (e no número)
    # dele, pegando a onda do teclado
    expect = [s for s in saved_layout() if not s.startswith("virtual:")]
    has = {b.key: any(b.key in _maker(d) for d in openrgb_devs) or any(b.key in s for s in expect)
           for b in vendors.BRIDGES}
    sig = json.dumps([cfg, has], sort_keys=True)
    if time.time() - _vend["t"] < 15 and sig == _vend["sig"]:
        return _vend["devs"]
    devs, keys = [], []
    for b in vendors.BRIDGES:
        c = cfg.get(b.key) or {}
        try:
            ok = c.get("enabled", True) is not False and b.available()
        except Exception:
            ok = False
        if not ok:
            if b.key in _vend["keys"]:
                b.stop()   # devolve as luzes ao programa do fabricante
            continue
        keys.append(b.key)
        old = [d for d in _vend["devs"] if d.backend == b.key]
        if old and sig == _vend["sig"]:
            devs += old
        elif c.get("devices") or not has[b.key]:   # sem config e já visto pelo OpenRGB: não duplica
            devs += b.devices(c.get("devices"))
    _vend.update(t=time.time(), devs=devs, keys=keys, sig=sig)
    return devs


def _maker(dev):
    """Nome + fabricante do dispositivo (o OpenRGB chama o G PRO de "PRO Gaming Keyboard", mas sabe que é Logitech)."""
    meta = getattr(dev, "metadata", None)
    return f"{getattr(dev, 'name', '')} {getattr(meta, 'vendor', '') or ''}".lower()


def all_devices(c):
    """Dispositivos do OpenRGB + os controlados por cima do programa do fabricante (ids depois dos do OpenRGB)."""
    return list(c.devices) + vendor_devices(c.devices)


# ---------------------------------------------------------------- layout: qual aparelho é cada número
# A tela e o estado salvo chamam os aparelhos pelo número (posição na lista). A lista muda: ao ligar o PC o
# OpenRGB acha os aparelhos aos poucos e um teclado que reconecta no USB volta no fim. Por isso o estado salvo
# guarda também QUEM era cada número, e o app traduz para os números de agora antes de pintar.
_layout_mem = {"saved": None, "file": None}


def layout_of(devs):
    return [("virtual:" if isinstance(d, vendors.VirtualDevice) else "") + _maker(d).strip() for d in devs]


def layout_now():
    """A lista de aparelhos de agora, ou None com o OpenRGB fechado."""
    try:
        return layout_of(all_devices(client(autostart=False)))
    except Exception:
        return None


def saved_layout():
    """Layout do estado salvo (lido do disco uma vez; o app atualiza a cópia ao salvar)."""
    if _layout_mem["saved"] is None or _layout_mem["file"] != str(STATE_FILE):
        lay = _read_json(STATE_FILE).get("layout")
        _layout_mem.update(saved=[str(x) for x in lay] if isinstance(lay, list) else [], file=str(STATE_FILE))
    return _layout_mem["saved"]


def remember_layout(lay):
    """Visual e perfil do PC salvos por uma versão antiga (sem layout): guarda o layout completo assim que ele aparece."""
    lay = saved_layout() or lay
    for f in (STATE_FILE, PC_FILE):
        d = _read_json(f)
        if d and not d.get("layout"):
            d["layout"] = lay
            _save(f, json.dumps(d, ensure_ascii=False))
    _layout_mem.update(saved=list(lay), file=str(STATE_FILE))


def id_map(old, new):
    """{número antigo: número de agora} casando os aparelhos pelo nome (dois iguais, como as RAMs, na ordem)."""
    used, out = set(), {}
    for i, k in enumerate(old):
        j = next((j for j, n in enumerate(new) if n == k and j not in used), None)
        if j is not None:
            used.add(j)
            out[i] = j
    return out


def remap_state(L, new):
    """Traduz os números do estado salvo para a lista de aparelhos de agora. Aparelho que ainda não apareceu
    fica de fora (em vez de o efeito dele cair em outro aparelho)."""
    old = L.get("layout")
    if not isinstance(old, list) or not old:
        return L
    m = id_map([str(x) for x in old], new)
    if all(m.get(i) == i for i in range(len(old))):
        return L

    def keys(d):
        return {str(m[int(k)]): v for k, v in (d or {}).items() if str(k).isdigit() and int(k) in m} \
            if isinstance(d, dict) else d
    L = dict(L)
    if isinstance(L.get("devices"), list):
        L["devices"] = [m[int(i)] for i in L["devices"] if str(i).isdigit() and int(i) in m]
    L["overrides"], L["hw"] = keys(L.get("overrides")), keys(L.get("hw"))
    if isinstance(L.get("groups"), list):
        L["groups"] = [dict(g, ids=[m[int(i)] for i in g.get("ids", []) if str(i).isdigit() and int(i) in m])
                       for g in L["groups"] if isinstance(g, dict)]
        L["groups"] = [g for g in L["groups"] if g["ids"]]
    if isinstance(L.get("ui"), dict):
        L["ui"] = dict(L["ui"], **{k: keys(L["ui"].get(k)) for k in ("pfx", "pbri", "pspd") if k in L["ui"]})
    L["layout"] = new
    return L


def vendor_route(dev):
    """Ponte que deve pintar um dispositivo do OpenRGB (ex.: teclado Logitech com o G HUB aberto)."""
    if isinstance(dev, vendors.VirtualDevice):
        return None
    name = _maker(dev)
    return next((b for b in vendors.BRIDGES if b.key in _vend["keys"] and b.key in name
                 and getattr(b, "routes_keys", True)), None)


def reset_client():
    global _client
    with _lock:
        _client = None


def prepare_device(dev):
    names = [m.name.lower() for m in dev.modes]
    for wanted in ("direct", "static", "custom"):
        if wanted in names:
            if dev.modes[dev.active_mode].name.lower() != wanted:
                try:
                    dev.set_mode(wanted)
                except Exception:
                    continue
            return wanted
    return None


def dev_type(d):
    """Nome do tipo do dispositivo (MOTHERBOARD, DRAM, KEYBOARD...)."""
    try:
        from openrgb.utils import DeviceType
        return DeviceType(int(d.type)).name
    except Exception:
        return getattr(d.type, "name", str(d.type))


# ---------------------------------------------------------------- efeitos nativos do hardware
# Cada placa/RAM/teclado tem seus próprios efeitos gravados no chip (lidos do OpenRGB, então funciona
# com qualquer hardware suportado). Eles rodam sozinhos, mesmo com o EasyRGB fechado.
_HW_SKIP = {"direct", "static", "off", "custom", "argb header config", "music"}
_HW_FLAG_SPEED, _HW_PER_LED, _HW_MODE_COLOR = 1, 1, 2   # flag HAS_SPEED; color_mode PER_LED / MODE_SPECIFIC
_hw_cache = {}   # id -> (modo, velocidade) já enviados, para não reenviar o modo a cada mudança de cor


def hw_effects(dev):
    out = []
    for m in dev.modes:
        if m.name.lower() in _HW_SKIP:
            continue
        cm = int(m.color_mode or 0)
        out.append({"name": m.name,
                    "speed": bool(int(m.flags or 0) & _HW_FLAG_SPEED) and m.speed_min is not None,
                    "colors": "led" if cm == _HW_PER_LED else "mode" if cm == _HW_MODE_COLOR else "none"})
    return out


def apply_hw(idx, dev, name, speed_pct, led_colors, palette, save, RGBColor):
    m = next((x for x in dev.modes if x.name.lower() == str(name).lower()), None)
    if m is None:
        raise ValueError(f"Efeito {name!r} não existe em {dev.name}")
    cm = int(m.color_mode or 0)
    key = (m.name, int(speed_pct))
    if cm == _HW_MODE_COLOR:
        n = max(m.colors_min or 1, min(m.colors_max or 1, len(palette)))
        m.colors = [RGBColor(*palette[i % len(palette)]) for i in range(n)]
        key += tuple(palette[:n])
    if int(m.flags or 0) & _HW_FLAG_SPEED and m.speed_min is not None:
        m.speed = round(m.speed_min + (m.speed_max - m.speed_min) * max(0, min(100, speed_pct)) / 100)
    if save or _hw_cache.get(idx) != key or dev.modes[dev.active_mode].name != m.name:
        import warnings
        with warnings.catch_warnings():  # alguns teclados não "confirmam" o modo, mas aplicam normalmente
            warnings.simplefilter("ignore")
            dev.set_mode(m, save=save)
        _hw_cache[idx] = key
    if cm == _HW_PER_LED and led_colors:
        dev.set_colors([RGBColor(*c) for c in led_colors])


_MANUAL_SAVE, _AUTO_SAVE = 256, 512


def persist_kind(dev):
    """O que o chip guarda quando o PC desliga: 'auto' (guarda sozinho), 'manual' (só cor fixa, ao gravar)
    ou 'none' (perde a cor; precisa do EasyRGB ao ligar o PC)."""
    if getattr(dev, "persist", None) or vendor_route(dev):
        return "vendor"   # o programa do fabricante volta ao perfil dele quando o EasyRGB fecha
    flags = [int(m.flags or 0) for m in dev.modes if m.name.lower() in ("direct", "static")]
    if any(f & _AUTO_SAVE for f in flags):
        return "auto"
    if any(f & _MANUAL_SAVE for f in flags):
        return "manual"
    return "none"


def _vendor_name(d):
    """Marca do dispositivo (o OpenRGB sabe; nos aparelhos das pontes é a marca da ponte)."""
    if isinstance(d, vendors.VirtualDevice):
        return d.bridge.app.split()[0]
    return str(getattr(getattr(d, "metadata", None), "vendor", "") or "").strip()


def _zone_info(z):
    lo, hi = getattr(z, "leds_min", 0), getattr(z, "leds_max", 0)
    return {"name": z.name, "leds": len(z.leds), **({"min": lo, "max": hi} if hi > lo else {})}   # com limites: fita


def zone_tags(dev):
    """O que a pessoa mudou na lista de zonas de um aparelho: {número da zona: {"label": nome dado, "hidden": True}}."""
    mine = _read_json(HERE / "settings.json").get("zones")
    mine = mine.get(layout_of([dev])[0]) if isinstance(mine, dict) else None
    out = {}
    for i, z in enumerate(dev.zones):
        t = mine.get(f"{i}:{z.name}") if isinstance(mine, dict) else None
        if isinstance(t, dict):
            label = t.get("label")
            out[i] = {**({"label": label} if label and isinstance(label, str) else {}), **({"hidden": True} if t.get("hidden") is True else {})}
    return out


def _zones_info(dev):
    tags = zone_tags(dev)
    return [{**_zone_info(z), **tags.get(i, {})} for i, z in enumerate(dev.zones)]


def zone_names(dev):
    return [z.get("label") or z["name"] for z in _zones_info(dev)]


def _find_zone(dev, zone):
    devs = all_devices(client(refresh=True))
    if any(type(n) is not int or n < 0 for n in (dev, zone)) or dev >= len(devs) or zone >= len(devs[dev].zones):
        raise ValueError("Não achei essa saída. Procure os aparelhos de novo.")
    return devs[dev], devs[dev].zones[zone]


def set_zone(dev, zone, name=None, hidden=None):
    """Nome dado pela pessoa a uma zona ("" = o original) e se ela aparece na lista. Nenhuma luz muda por isso.
    Guardado pelo nome do aparelho: continua valendo se a ordem da lista mudar."""
    d, z = _find_zone(dev, zone)
    if not isinstance(name, (str, type(None))) or not isinstance(hidden, (bool, type(None))):
        raise ValueError("Pedido inválido")
    tag = zone_tags(d).get(zone, {})
    if name is not None:
        name = name.strip()[:40]
        tag["label"] = "" if name == z.name else name
    if hidden is not None:
        tag["hidden"] = hidden
    mine, key = _read_json(HERE / "settings.json").get("zones"), layout_of([d])[0]
    mine = mine if isinstance(mine, dict) else {}
    own = mine[key] if isinstance(mine.get(key), dict) else {}
    save_setting(zones={**mine, key: {**own, f"{zone}:{z.name}": {k: v for k, v in tag.items() if v}}})


def resize_zone(dev, zone, leds):
    """Quantas luzes tem a fita ligada numa saída. O OpenRGB começa com 0 (a fita não acende) e guarda o número."""
    _, z = _find_zone(dev, zone)
    if type(leds) is not int or not (i := _zone_info(z)).get("min", 1) <= leds <= i.get("max", 0):
        raise ValueError("Esse número não serve para esta saída.")
    stop_effect()   # um quadro com o número antigo de luzes seria recusado
    with _lock:
        z.resize(leds)
    diag("strip-size", id=dev, zone=z.name, leds=leds)
    if load_state() and not _lights["off"] and not _lights["away"]:
        restore_look()


def device_info():
    c = client(refresh=True, autostart=False)
    return [{"id": i, "name": d.name, "type": dev_type(d),
             "backend": getattr(d, "backend", None) or (vendor_route(d).key if vendor_route(d) else "openrgb"),
             "effects": [] if vendor_route(d) or isinstance(d, vendors.VirtualDevice) else hw_effects(d),
             "persist": persist_kind(d), "vendor": _vendor_name(d),
             "zones": _zones_info(d),
             **({"led_names": [getattr(l, "name", "") for l in getattr(d, "leds", None) or []]}
                if dev_type(d) == "KEYBOARD" else {})}
            for i, d in enumerate(all_devices(c))]


_fx_stats = {}   # por aparelho, desde o último resumo no diag.log: quadros enviados, pulados (iguais) e erros


def _stat(idx, dev, kind, sample=None, err=None):
    s = _fx_stats.setdefault(idx, {"name": getattr(dev, "name", "?"), "sent": 0, "skipped": 0, "errors": 0})
    s["name"] = getattr(dev, "name", "?")
    s[kind] += 1
    if sample is not None:
        s["last"] = [to_hex(c) for c in list(sample)[:3]]
    if err:
        if s.get("err") != err:   # erro novo neste aparelho: anota na hora (os repetidos só contam)
            diag("paint-error", id=idx, name=s["name"], error=err)
        s["err"] = err


def _via(dev):
    vb = vendor_route(dev)
    if vb:
        return vb.key
    if isinstance(dev, vendors.VirtualDevice):
        return "virtual:" + dev.backend
    return "openrgb" + ("+disputado" if contested(dev) else "")


_sent = {}   # último quadro enviado a cada aparelho (efeitos animados): {id: (quadro, quando)}
RESEND = 2.0


def apply(palette, brightness=100, mode="gradiente", devices=None, save=False, offset=0.0, fast=False,
          overrides=None, groups=None, persist=True, ui=None, hw=None, frame=None, dev_bri=None, remember=True):
    """Envia as cores para o hardware.
    devices: ids incluídos (None = todos) | overrides: {"<id>": {"<zona>": "#RRGGBB"}}
    hw: {"<id>": {"mode": "Breathing", "speed": 0-100}} -> efeito nativo do chip nesse dispositivo
    persist=False: só pré-visualização (não grava o estado salvo do app).
    remember=False: repintura parcial (não vira o "visual de antes" devolvido quando o PC acorda).
    frame: função (id, dispositivo, cores) -> cores, usada pelos efeitos que pintam LED por LED (onda...)."""
    if not palette:
        raise ValueError("Paleta vazia: escolha pelo menos uma cor.")
    # o que vem da tela, de uma IA ou de um arquivo antigo pode chegar torto: corrige em vez de quebrar
    brightness = _num(brightness, 100, 0, 100)
    mode = mode if mode in ("gradiente", "alternado", "zona") else "gradiente"
    if devices is not None:
        devices = [int(d) for d in devices if str(d).lstrip("-").isdigit()] if isinstance(devices, (list, tuple)) else None
    overrides = {str(k): v for k, v in overrides.items() if isinstance(v, dict)} if isinstance(overrides, dict) else {}
    groups = clean_groups(groups)
    ui = ui if isinstance(ui, dict) else {}
    from openrgb.utils import RGBColor
    hw = {str(k): v for k, v in (hw if isinstance(hw, dict) else {}).items() if isinstance(v, dict) and v.get("mode")}
    # brilho próprio de um aparelho (ex.: teclado em 60%), multiplicado pelo brilho geral
    pb = dev_bri if dev_bri is not None else ui.get("pbri")
    dev_bri = {str(k): v for k, v in (pb if isinstance(pb, dict) else {}).items()}
    if remember and not fast:
        _last.update(palette=list(palette), brightness=brightness, mode=mode, devices=devices, overrides=overrides,
                     groups=groups, hw=hw, ui=ui, dev_bri=dev_bri)
    shown = level(brightness)
    for attempt in (1, 2):
        try:
            c = client()
            devs = all_devices(c)
            # None: o OpenRGB está relendo a lista de aparelhos neste instante
            ids = [i for i in range(len(devs)) if (devices is None or i in devices) and devs[i] is not None]
            plan = plan_colors(devs, ids, palette, mode, offset, overrides, groups)
            report = []
            with _lock:
                for idx in ids:
                    dev, cols = devs[idx], plan.get(idx) or []
                    if not cols:
                        continue
                    if _lights["away"]:   # PC dormindo: fica apagado; o visual é pintado quando ele voltar
                        report.append({"id": idx, "device": dev.name, "leds": len(cols), "ok": True})
                        continue
                    bri = shown * _num(dev_bri.get(str(idx)), 100, 0, 100, float) / 100
                    if frame:
                        cols = frame(idx, dev, cols)
                    sc = [scale(x, bri) for x in cols]
                    if frame:
                        last = _sent.get(idx)
                        # nada mudou neste aparelho: não manda de novo, mas reenvia a cada RESEND s (um quadro
                        # parado, como a ondulação sem teclas apertadas, cobre o G HUB se ele reassumir o teclado)
                        if last and last[0] == sc and time.time() - last[1] < RESEND:
                            _stat(idx, dev, "skipped")
                            report.append({"id": idx, "device": dev.name, "leds": len(cols), "ok": True})
                            continue
                        _sent[idx] = (sc, time.time())
                    elif not fast:
                        _sent.pop(idx, None)
                    try:
                        vb = vendor_route(dev)
                        if vb:   # pinta por cima do programa do fabricante, sem brigar com ele
                            if not vb.paint_keys([getattr(l, "name", "") for l in dev.leds], sc):
                                raise RuntimeError(f"{vb.app} não respondeu")
                            _stat(idx, dev, "sent", sc)
                            report.append({"id": idx, "device": dev.name, "leds": len(cols), "ok": True})
                            continue
                        if str(idx) in hw:
                            if not fast:  # efeitos animados do app não mexem em quem usa efeito do chip
                                h = hw[str(idx)]
                                apply_hw(idx, dev, h["mode"], _num(h.get("speed"), 50, 0, 100, float), sc,
                                         [scale(x, bri) for x in palette], save, RGBColor)
                                report.append({"id": idx, "device": dev.name, "leds": len(cols), "ok": True})
                            continue
                        _hw_cache.pop(idx, None)
                        if not fast:
                            prepare_device(dev)
                        dev.set_colors([RGBColor(*x) for x in sc], fast=fast)
                        _stat(idx, dev, "sent", sc)
                        if save:
                            try:
                                dev.save_mode()
                            except Exception:
                                pass
                        report.append({"id": idx, "device": dev.name, "leds": len(cols), "ok": True})
                    except (ConnectionError, OSError) as e:
                        _sent.pop(idx, None)
                        _stat(idx, dev, "errors", err=repr(e))
                        raise
                    except Exception as e:
                        _sent.pop(idx, None)   # não chegou: manda de novo no próximo quadro
                        _stat(idx, dev, "errors", err=repr(e))
                        report.append({"id": idx, "device": dev.name, "ok": False, "error": str(e)})
            break
        except (ConnectionError, OSError) as e:  # OpenRGB reiniciou: reconecta e tenta de novo
            diag("openrgb-lost", attempt=attempt, error=repr(e))
            reset_client()
            if attempt == 2:
                raise
    if not fast:
        diag("paint-full", persist=persist, mode=mode, brightness=shown,
             devices=[{"id": r["id"], "name": r.get("device"), "ok": r.get("ok"), **({"error": r["error"]} if r.get("error") else {}),
                       "via": _via(devs[r["id"]]), **({"hw": hw[str(r["id"])].get("mode")} if str(r["id"]) in hw else {})}
                      for r in report])
    if not fast:   # a lista de aparelhos com que o visual foi pintado (layout_tick repinta se ela mudar)
        _layout_mem["applied"] = layout_of(devs)
    if persist and not fast:
        _save_look(palette, brightness, mode, devices, overrides, groups, hw, ui, layout_of(devs))
    return report


def _save_look(palette, brightness, mode, devices, overrides, groups, hw, ui, lay):
    """Grava o visual da pessoa. lay: a lista de aparelhos a que os números (devices, overrides...) se referem."""
    _layout_mem.update(saved=lay, file=str(STATE_FILE))
    _save(STATE_FILE, json.dumps({
        "palette": [to_hex(x) for x in palette], "brightness": brightness, "mode": mode, "devices": devices,
        "overrides": overrides or {}, "groups": groups or [], "hw": hw or {}, "ui": ui or {}, "layout": lay},
        ensure_ascii=False))


def turn_off():
    diag("lights-off", by=sys._getframe(1).f_code.co_name)
    _lights["off"] = True
    _blackout(client())


def _blackout(c):
    with _lock:
        for idx, dev in enumerate(all_devices(c)):
            try:
                vb = vendor_route(dev)
                if vb:   # teclado pintado pelo G HUB: apaga por ele, sem brigar
                    vb.paint_keys([getattr(l, "name", "") for l in dev.leds], [(0, 0, 0)] * len(dev.leds))
                    continue
                dev.off()
            except Exception:
                pass


# ---------------------------------------------------------------- efeitos animados pelo app
# Funcionam em qualquer dispositivo, mas só enquanto o EasyRGB está aberto.
EFFECTS = ("fluir", "respirar", "ciclo", "arcoiris", "musica", "onda", "estrelas", "tela", "teclas")
SPATIAL = {"onda": 20, "arcoiris": 20, "fluir": 20, "estrelas": 15, "tela": 12, "teclas": 30}   # efeitos LED por LED -> quadros por segundo
MUSIC_STYLES = ("fluxo", "troca", "piscar", "onda")
WAVE_DIRS = ("direita", "esquerda", "baixo", "cima", "centro", "dentro")
RAINBOW = [(255, 0, 0), (255, 255, 0), (0, 255, 0), (0, 255, 255), (0, 0, 255), (255, 0, 255)]   # a mistura entre elas dá o espectro inteiro


class AudioMeter:
    """Volume que está saindo nas caixas de som (0..1), lido do Windows. Leve: só um número por quadro."""

    def __init__(self):
        import comtypes
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        comtypes.CoInitialize()
        dev = AudioUtilities.GetSpeakers()
        dev = getattr(dev, "_dev", dev)
        # QueryInterface conta a referência; com cast() o Windows soltava o mesmo objeto duas vezes
        self._meter = dev.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None).QueryInterface(IAudioMeterInformation)

    def peak(self):
        try:
            return float(self._meter.GetPeakValue())
        except Exception:
            return 0.0


def bass_energy(samples, block, alpha, lp=0.0):
    """Energia do grave: média de cada bloco (tira o agudo) e filtro passa-baixa de um polo.
    samples: inteiros de 16 bits intercalados; block: itens por bloco (canais x quadros). Devolve (soma dos quadrados, blocos, lp)."""
    total = n = 0
    for i in range(0, len(samples) - block + 1, block):
        lp += alpha * (sum(samples[i:i + block]) / (block * 32768.0) - lp)
        total += lp * lp
        n += 1
    return total, n, lp


class BassMeter:
    """Força do grave (50 a 150 Hz) do som que sai no PC, lido da saída de áudio do Windows (loopback, sem microfone).
    Nada é gravado: cada pedaço é medido na hora e descartado. Mesma interface do AudioMeter (peak())."""

    def __init__(self):
        import array
        import pyaudiowpatch as pa
        self._pa = pa.PyAudio()
        self._stream = None
        try:
            dev = self._pa.get_default_wasapi_loopback()
            ch, rate = max(1, int(dev["maxInputChannels"])), int(dev["defaultSampleRate"])
            frames = max(1, rate // 3000)   # ~3000 blocos por segundo
            block, alpha = ch * frames, 1 - math.exp(-2 * math.pi * 150 / (rate / frames))
            st = self._st = {"lock": threading.Lock(), "sum": 0.0, "n": 0, "lp": 0.0, "last": 0.0, "at": 0.0}

            def on_audio(data, frame_count, time_info, status):
                total, n, lp = bass_energy(array.array("h", data), block, alpha, st["lp"])
                with st["lock"]:
                    st["sum"] += total
                    st["n"] += n
                    st["lp"] = lp
                return (data, pa.paContinue)

            self._stream = self._pa.open(format=pa.paInt16, channels=ch, rate=rate, frames_per_buffer=rate // 20,
                                         input=True, input_device_index=dev["index"], stream_callback=on_audio)
        except Exception:
            self.close()
            raise

    def peak(self):
        st, now = self._st, time.time()
        with st["lock"]:
            total, n, st["sum"], st["n"] = st["sum"], st["n"], 0.0, 0
        if n:
            st["last"], st["at"] = math.sqrt(total / n) * 4, now   # x4: o grave pesa menos que o volume geral
        elif now - st["at"] > 0.3:   # sem som chegando (o Windows não manda nada em silêncio)
            st["last"] = 0.0
        return min(1.0, st["last"])

    def close(self):
        stream, self._stream = getattr(self, "_stream", None), None
        try:
            if stream:
                stream.stop_stream()
                stream.close()
        except Exception:
            pass
        try:
            self._pa.terminate()
        except Exception:
            pass

    def __del__(self):
        self.close()


def open_meter():
    """Grave do som do PC; se não der (sem a biblioteca ou sem saída de áudio), o volume geral."""
    try:
        return BassMeter()
    except Exception as e:
        diag("music-no-bass", error=repr(e))
        return AudioMeter()


def music_step(m, peak, dt, speed, step=0.25):
    """Um quadro do modo música. m guarda o estado; devolve o deslocamento da paleta (0..1).
    Ganho automático: tudo é medido em relação ao mais alto dos últimos segundos, então o volume do PC não muda o
    efeito. Batida = pico que sobe acima do normal do último segundo (média + desvio), o que funciona também em
    música alta e comprimida. Cada batida anda uma cor (step); o brilho não muda."""
    decay = lambda seconds: math.exp(-dt / seconds)   # noqa: E731
    m["top"] = max(peak, m.get("top", 0.0) * decay(4.0), 0.005)
    x = peak / m["top"] if peak > 0.002 else 0.0   # abaixo disso é silêncio, não música baixa
    past = m.setdefault("past", [])
    mean = sum(past) / len(past) if past else 0.0
    std = math.sqrt(sum((v - mean) ** 2 for v in past) / len(past)) if past else 0.0
    m["since"] = m.get("since", 1.0) + dt
    # medido no pico cru (tudo proporcional): o ganho automático desce depressa e achataria a batida em música alta
    beat = x > 0.35 and peak > mean + max(std, 0.04 * mean) and peak > m.get("raw", 0.0) * 1.03 and m["since"] > 0.2
    past.append(peak)
    m["raw"] = peak
    del past[:-max(2, round(1.0 / dt))]
    waves = [(age + dt, n) for age, n in m.get("waves", [])]
    if beat:
        m["since"] = 0.0
        m["hits"] = m.get("hits", 0) + 1
        waves.insert(0, (0.0, m["hits"]))
    m["waves"] = waves[:6]
    m["level"] = max(x, m.get("level", 0.0) * decay(0.25))
    m["goal"] = m.get("goal", 0.0) + dt * speed * (0.008 + 0.04 * m["level"] ** 2) + (step if beat else 0.0)
    m["shift"] = m.get("shift", 0.0) + (m["goal"] - m.get("shift", 0.0)) * min(1.0, dt * 14)   # salto rápido, sem piscar
    return m["shift"] % 1.0


def music_colors(palette, cols, pos, ctx):
    """Os estilos do modo música. Nenhum fica mais escuro que o brilho escolhido."""
    m, style = ctx.get("music") or {}, ctx.get("style", "fluxo")
    n, hits = len(palette), m.get("hits", 0)
    if style == "troca":     # cada batida troca a cor inteira
        return [palette[hits % n]] * len(cols)
    if style == "piscar":    # clarão rápido na batida
        f = max(0.0, 1.0 - m.get("since", 1.0) / 0.18) * 0.85
        return [tuple(round(c + (255 - c) * f) for c in palette[hits % n])] * len(cols)
    if style == "onda":      # cada batida solta a próxima cor do centro para as pontas
        waves = m.get("waves", [])
        under = palette[(hits - len(waves)) % n]
        return [next((palette[k % n] for age, k in waves if age * 2.5 >= abs(x - 0.5) * 2), under) for x, _ in pos]
    shift = ctx.get("shift", 0.0)   # fluxo: a paleta sai do centro para as pontas, empurrada pelas batidas
    return [gradient(palette, 1, ((abs(x - 0.5) * 1.4 - shift) % 1.0) or 1e-6)[0] for x, _ in pos]


_pos_cache = {}


def _positions(idx, dev, n):
    k = (idx, getattr(dev, "name", ""), n)
    if k not in _pos_cache:
        pos, kb = vendors.led_positions(dev)
        if len(pos) != n:
            pos, kb = [((i + 0.5) / n, 0.5) for i in range(n)], False
        _pos_cache[k] = (pos, kb)
    return _pos_cache[k]


def _axis(x, y, d):
    return {"esquerda": 1 - x, "baixo": y, "cima": 1 - y, "centro": abs(x - 0.5) * 2,
            "dentro": 1 - abs(x - 0.5) * 2}.get(d, x)


def wave_colors(palette, pos, t, speed, direction="direita"):
    """Onda de cores com a paleta da pessoa, andando na direção escolhida (como a do G HUB)."""
    f = speed / 20.0
    return [gradient(palette, 1, ((_axis(x, y, direction) - t * f) % 1.0) or 1e-6)[0] for x, y in pos]


def star_colors(palette, pos, t, speed, state, key):
    """Estrelas: cada LED acende e apaga em seu próprio ritmo, com uma cor da paleta."""
    import math
    import random
    st = state.get(key)
    if not st or len(st) != len(pos):
        rnd = random.Random(hash(key))
        st = state[key] = [(rnd.uniform(1.2, 3.5), rnd.random(), palette[rnd.randrange(len(palette))]) for _ in pos]
    f = speed / 3.0
    out = []
    for per, ph, c in st:
        s = max(0.0, math.sin(2 * math.pi * (t * f / per + ph))) ** 6
        out.append(lerp(scale(c, 6), c, s))
    return out


def screen_shot():
    """Tela reduzida a 22x6 pontos (uma grade do tamanho de um teclado), leve de ler 12x por segundo."""
    from PIL import Image, ImageEnhance, ImageGrab
    # uma amostra da tela antes da média: metade do processador, e em 4K a conta seria 4 vezes maior
    im = ImageGrab.grab().resize((352, 96), Image.NEAREST).convert("RGB").resize((22, 6))
    return ImageEnhance.Color(im).enhance(1.6)


def screen_colors(shot, pos, kb):
    if shot is None:
        return [(0, 0, 0)] * len(pos)
    if not kb:
        return [shot.resize((1, 1)).getpixel((0, 0))] * len(pos)
    return [shot.getpixel((min(21, max(0, int(x * 22))), min(5, max(0, int(y * 6))))) for x, y in pos]


class KeyWatch:
    """Vê quais teclas acabaram de ser apertadas (só para a luz; nada é guardado nem enviado)."""

    def __init__(self):
        import ctypes
        self.get = ctypes.windll.user32.GetAsyncKeyState
        self.keys = [k for k in vendors.KEYMAP.values() if k["vk"]]
        self.down, self.hits = set(), []

    def poll(self, now):
        for k in self.keys:
            pressed = bool(self.get(k["vk"]) & 0x8000)
            if pressed and k["vk"] not in self.down:
                self.hits.append((k["x"] / vendors.KEY_W, k["y"] / vendors.KEY_H, now))
            (self.down.add if pressed else self.down.discard)(k["vk"])
        self.hits = [h for h in self.hits if now - h[2] < 1.5][-12:]


def ripple_colors(palette, pos, kb, now, speed, hits):
    """Ondulação: cada tecla apertada solta um anel de cor que se espalha pelo teclado."""
    import math
    base = scale(palette[0], 8)
    if not kb:   # mouse, RAM...: piscam junto com a digitação
        k = max([max(0.0, 1 - (now - h[2]) / 0.5) for h in hits] or [0.0])
        return [lerp(base, palette[0], k)] * len(pos)
    out = []
    for x, y in pos:
        best, col = 0.0, palette[0]
        for i, (hx, hy, ht) in enumerate(hits):
            age = now - ht
            d = math.hypot((x - hx) * vendors.KEY_W, (y - hy) * vendors.KEY_H)
            r = age * speed * 4.0
            k = max(0.0, 1 - abs(d - r) / 1.3) * max(0.0, 1 - age / 1.5)
            if k > best:
                best, col = k, palette[(i + 1) % len(palette)]
        out.append(lerp(base, col, best))
    return out


def log_error(where, exc=None):
    """Guarda o erro completo em app/easyrgb.log (para um agente de IA ou o suporte achar a causa)."""
    import traceback
    try:
        detail = "".join(traceback.format_exception(exc)) if exc else traceback.format_exc()
        with open(HERE / "easyrgb.log", "a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} ERRO em {where}\n{detail}\n")
    except Exception:
        pass


_diag_lock = threading.Lock()
DIAG_MAX = 2_000_000   # passou disso: vira diag.old.log e começa outro (guarda no máximo ~4 MB)


def diag(event, **info):
    """Diário do que o app fez com as luzes, em app/diag.log: uma linha por acontecimento, com a hora e há quanto
    tempo o Windows está ligado. Serve para achar a causa EXATA de um problema (ex.: teclado com a cor errada
    depois de ligar o PC) sem precisar reproduzir. Nunca derruba o app."""
    if "unittest" in sys.modules and not os.environ.get("EASYRGB_DIAG"):
        return   # rodando os testes: não suja o diário de verdade
    try:
        path = HERE / "diag.log"
        with _diag_lock:
            if path.exists() and path.stat().st_size > DIAG_MAX:
                path.replace(HERE / "diag.old.log")
            line = (f"{time.strftime('%Y-%m-%d %H:%M:%S')} up={vendors.uptime():.0f}s {event} "
                    + json.dumps(info, ensure_ascii=False, default=str, separators=(",", ":")))
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass


vendors.DIAG = lambda event, **info: diag("ghub-" + event, **info)   # a ponte também escreve no diário


def friendly_error(exc):
    """Mensagem que a pessoa entende. Erros previstos (ValueError/RuntimeError) já vêm escritos para ela;
    falha de conexão com o OpenRGB e erros inesperados ganham um texto claro (o detalhe vai para o log)."""
    if isinstance(exc, (ValueError, RuntimeError)) and str(exc):
        return 400, str(exc)
    if type(exc).__module__ == "urllib.error":
        return 503, "Não consegui acessar a internet. Confira a conexão e tente de novo."
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return 503, "Não consegui falar com o OpenRGB. Na aba Aparelhos, clique em Procurar de novo e tente outra vez."
    return 500, "Algo deu errado aqui dentro. O detalhe foi salvo em app/easyrgb.log."


def read_body(raw):
    """O corpo de um pedido (tela, celular, IA): um objeto JSON. Meio emoji, de um texto cortado no lugar errado, vira "?":
    guardado assim, a tela não abriria mais."""
    try:
        body = json.loads(json.dumps(json.loads(raw or b"{}"), ensure_ascii=False).encode("utf-8", "replace"))
    except (ValueError, RecursionError):
        raise ValueError("Corpo do pedido não é um JSON válido") from None
    if not isinstance(body, dict):
        raise ValueError("Corpo do pedido precisa ser um objeto JSON")
    return body


def _num(v, default, lo, hi, cast=int):
    """Número vindo da tela ou de uma IA: aceita "80", 80.0 ou lixo (usa o padrão) e limita à faixa."""
    try:
        return max(lo, min(hi, cast(float(v))))
    except (TypeError, ValueError, OverflowError):
        return default


_logged = {}


def _log_once(msg, every=60):
    """Escreve um erro no log no máximo 1 vez por minuto (o efeito roda 20x por segundo)."""
    if time.time() - _logged.get(msg, 0) > every:
        _logged[msg] = time.time()
        print(time.strftime("%H:%M:%S"), msg, flush=True)


def effect_map(kind, opts, ids):
    """Efeito de cada dispositivo. kind = efeito do computador; opts["pfx"] = {"<id>": efeito} para periféricos
    (ex.: teclado com onda e PC parado). Formato antigo: opts["fxdevs"] = só esses animam."""
    pfx = {str(k): v for k, v in ((opts or {}).get("pfx") or {}).items() if v in EFFECTS or v == "static"}
    fxdevs = (opts or {}).get("fxdevs")
    out = {}
    for i in ids:
        k = pfx.get(str(i)) or (kind if not isinstance(fxdevs, list) or i in fxdevs else "static")
        out[i] = k if k in EFFECTS else "static"
    return out


def has_animation(ui):
    """Algum dispositivo anima neste visual salvo?"""
    ui = ui or {}
    return ui.get("effect") in EFFECTS or any(v in EFFECTS for v in (ui.get("pfx") or {}).values())


def effect_colors(kind, palette, cols, pos, kb, now, speed, ctx):
    """Cores de um quadro para um dispositivo, LED por LED (cada dispositivo pode ter seu próprio efeito)."""
    import math
    f = speed / 20.0
    n = len(cols)
    if kind == "respirar":
        k = 0.08 + 0.92 * (0.5 - 0.5 * math.cos(2 * math.pi * now * f * 1.5))
        return [tuple(round(v * k) for v in c) for c in cols]
    if kind == "ciclo":
        return [gradient(palette, 1, ((now * f * 0.6) % 1.0) or 1e-6)[0]] * n
    if kind == "fluir":   # a onda andando para o outro lado
        return wave_colors(palette, pos, -now, speed)
    if kind == "arcoiris":   # corre pelas luzes como nos outros programas de RGB, o dobro da onda (velocidade 5: uma volta em 2 s)
        return wave_colors(RAINBOW, pos, now, speed * 2, ctx["dir"])
    if kind == "musica":
        return music_colors(palette, cols, pos, ctx)
    if kind == "onda":
        return wave_colors(palette, pos, now, speed, ctx["dir"])
    if kind == "estrelas":
        return star_colors(palette, pos, now, speed, ctx["stars"], ctx["idx"])
    if kind == "tela":
        return screen_colors(ctx["shot"], pos, kb)
    if kind == "teclas":
        return ripple_colors(palette, pos, kb, now, speed, ctx["keys"].hits if ctx["keys"] else [])
    return cols


def _own_leds(dev, over):
    """LEDs com cor escolhida à mão (zona inteira ou tecla)."""
    over, out, at = over if isinstance(over, dict) else {}, set(), 0
    for zi, z in enumerate(getattr(dev, "zones", [])):
        if over.get(str(zi)):
            out.update(range(at, at + len(z.leds)))
        at += len(z.leds)
    return out | {int(k[1:]) for k in over if k[:1] == "L" and k[1:].isdigit()}


def start_effect(palette, brightness, mode, devices, speed, overrides=None, groups=None, kind="fluir", hw=None,
                 opts=None):
    opts = _clean_look({"ui": dict(opts) if isinstance(opts, dict) else {}})["ui"]
    kind = kind if kind in EFFECTS else "static"
    ev = threading.Event()

    pbri = opts.get("pbri") or {}
    pspd = {str(k): _num(v, speed, 1, 10, float) for k, v in (opts.get("pspd") or {}).items() if v}

    def run():
        try:
            loop()
            diag("effect-end", reason="parado" if ev.is_set() else "sem aparelho animado")
        except Exception as e:   # nunca morre calado: o diário diz por quê
            diag("effect-crash", error=repr(e))
            log_error("efeito", e)
        finally:
            if _effect.get("stop") is ev and _effect.get("thread") is threading.current_thread():
                _effect["on"] = False   # o repintar a cada 10 s volta a cuidar desses aparelhos

    def loop():
        apply(palette, brightness, mode, devices, overrides=overrides, groups=groups, persist=False, hw=hw,
              dev_bri=pbri, remember=False)
        try:
            devs = all_devices(client())
        except Exception as e:
            diag("effect-no-devices", error=repr(e))
            return
        ids = [i for i in range(len(devs)) if devices is None or i in devices]
        kinds = {i: k for i, k in effect_map(kind, opts, ids).items() if k in EFFECTS}
        diag("effect-start", kind=kind, pfx=opts.get("pfx"), speed=speed,
             animated={str(i): f"{k} -> {getattr(devs[i], 'name', None)}" for i, k in kinds.items()})
        if not kinds:
            return   # tudo parado: a paleta já foi aplicada
        need = set(kinds.values())
        meter = None
        if "musica" in need:
            try:
                meter = open_meter()
            except Exception as e:
                diag("music-no-meter", error=repr(e))
        ctx = {"music": {}, "shift": 0.0, "stars": {}, "keys": KeyWatch() if "teclas" in need else None,
               "dir": opts.get("dir") if opts.get("dir") in WAVE_DIRS else "direita", "shot": None, "idx": 0,
               "style": opts.get("music") if opts.get("music") in MUSIC_STYLES else "fluxo"}
        fps = max([SPATIAL.get(k, 10) for k in need] + [20 if meter else 10])
        live, t0 = sorted(kinds), time.time()
        over = overrides if isinstance(overrides, dict) else {}   # a cor escolhida à mão fica; respirar e música já partem dela
        own = {i: _own_leds(devs[i], over.get(str(i))) for i, k in kinds.items() if k not in ("respirar", "musica")}
        joined = {}   # módulos contínuos são uma fita só: onde cada um começa nela e quanto ocupa
        for g in clean_groups(groups):
            row = [i for i in g["ids"] if i in ids] if g.get("mode") == "span" else []
            size = [sum(len(z.leds) for z in getattr(devs[i], "zones", None) or []) for i in row]
            joined.update({i: (sum(size[:k]) / sum(size), size[k] / sum(size)) for k, i in enumerate(row) if sum(size)})
        heard = t0
        while not ev.is_set():
            if _lights["away"]:
                ev.wait(0.5)
                continue
            now = time.time() - t0
            if meter:
                peak = meter.peak()
                if peak > 0:
                    heard = time.time()
                elif time.time() - heard > 3:   # trocou de fone ou caixa: passa a ouvir o aparelho padrão atual
                    heard = time.time()
                    try:
                        meter = open_meter()
                    except Exception:
                        pass
                ctx["shift"] = music_step(ctx["music"], peak, 1 / fps, speed, 1 / len(palette))
            if "tela" in need:
                try:
                    ctx["shot"] = screen_shot()
                except Exception:
                    ctx["shot"] = None
            if ctx["keys"]:
                ctx["keys"].poll(now)

            def fr(idx, dev, cols, now=now):
                pos, kb = _positions(idx, dev, len(cols))
                if idx in joined:
                    start, part = joined[idx]
                    pos = [(start + x * part, y) for x, y in pos]
                ctx["idx"] = idx
                new = effect_colors(kinds.get(idx, "static"), palette, cols, pos, kb, now,
                                    pspd.get(str(idx), speed), ctx)
                keep = own.get(idx)
                return [cols[j] if j in keep else c for j, c in enumerate(new)] if keep else new
            try:
                rep = apply(palette, brightness, mode, live, fast=True, overrides=overrides, groups=groups,
                            persist=False, hw=hw, frame=fr, dev_bri=pbri)
                for r in rep:
                    if not r.get("ok"):
                        _log_once(f"efeito em {r.get('device')}: {r.get('error')}")
            except Exception as e:
                _log_once(f"efeito: {e!r}")
            ev.wait(1.0 / fps)

    th = threading.Thread(target=run, daemon=True)
    with _fx_lock:
        stop_effect()
        # o que está na tela agora (o celular lê daqui, e é o que volta quando o PC acorda)
        _last.update(palette=list(palette), brightness=brightness, mode=mode, devices=devices, overrides=overrides,
                     groups=groups, hw=hw, ui=dict(opts, effect=kind, speed=speed), dev_bri=pbri)
        _effect.update(stop=ev, thread=th, on=has_animation({"effect": kind, "pfx": opts.get("pfx")}), kind=kind)
        th.start()


_fx_lock = threading.RLock()   # dois pedidos ao mesmo tempo deixavam um efeito rodando sem ninguém para parar


def stop_effect():
    with _fx_lock:
        _effect["stop"].set()
        th = _effect.get("thread")
        if th and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=2)
        _effect.update(thread=None, on=False)


# ---------------------------------------------------------------- cores de uma imagem
# só formatos comuns: o Pillow também abre formatos exóticos (EPS chama um programa externo)
IMAGE_FORMATS = ("PNG", "JPEG", "WEBP", "BMP", "GIF")
IMAGE_MAX_BYTES, IMAGE_MAX_PIXELS = 8_000_000, 40_000_000
_BAD_IMAGE = "Não consegui ler essa imagem. Use PNG, JPG, WEBP, BMP ou GIF."


_BAD_WALLPAPER = "Não achei o seu papel de parede. Use o botão Da imagem para escolher um arquivo."


def we_preview(config_file):
    """Imagem de prévia do papel de parede que o Wallpaper Engine mostra agora (config.json da pasta dele), ou None.
    Só lê a prévia que o projeto declara, e só se ela estiver dentro da pasta do projeto."""
    try:
        cfg = json.loads(Path(config_file).read_text(encoding="utf-8-sig"))
        for user in cfg.values():
            if not isinstance(user, dict):
                continue
            chosen = (((user or {}).get("general") or {}).get("wallpaperconfig") or {}).get("selectedwallpapers") or {}
            if not chosen:
                continue
            file = (chosen.get("Monitor0") or next(iter(chosen.values()))).get("file")
            if not file:
                continue
            folder = Path(file).resolve().parent
            name = json.loads((folder / "project.json").read_text(encoding="utf-8-sig")).get("preview")
            img = (folder / name).resolve()
            if folder in img.parents and img.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp") and img.is_file():
                return img
    except (OSError, ValueError, AttributeError, TypeError, StopIteration):
        pass
    return None


def _we_config():
    """config.json do Wallpaper Engine, se ele estiver aberto (a pasta vem do programa em execução)."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.OpenProcess.restype = wintypes.HANDLE

    class Entry(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                    ("parent", wintypes.DWORD), ("prio", ctypes.c_long), ("flags", wintypes.DWORD),
                    ("exe", ctypes.c_wchar * 260)]

    snap = k32.CreateToolhelp32Snapshot(0x2, 0)   # TH32CS_SNAPPROCESS
    try:
        e = Entry()
        e.size = ctypes.sizeof(e)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.exe.lower() in ("wallpaper64.exe", "wallpaper32.exe"):
                h = k32.OpenProcess(0x1000, False, e.pid)   # PROCESS_QUERY_LIMITED_INFORMATION
                if h:
                    buf, n = ctypes.create_unicode_buffer(520), wintypes.DWORD(520)
                    got = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
                    k32.CloseHandle(h)
                    cfg = Path(buf.value).with_name("config.json")
                    if got and cfg.is_file():
                        return cfg
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return None


def _image_opts(body):
    """(quantas cores, naturais?) pedidos pela tela; valores estranhos viram o padrão."""
    n = body.get("count")
    return (n if isinstance(n, int) and not isinstance(n, bool) and 3 <= n <= 6 else 5), body.get("style") == "natural"


_WE_NOT_READY = ("O Wallpaper Engine não está aberto ou ainda está carregando. Espere um pouco e tente de novo, "
                 "ou escolha Windows.")


def _wp_source(body):
    return body.get("source") if body.get("source") in ("engine", "windows") else "auto"


def wallpaper_colors(most=5, natural=False, source="auto"):
    """Cores do papel de parede de agora. auto: a prévia do Wallpaper Engine, se ele estiver aberto, senão o do Windows.
    engine: só o dele (avisa se ainda não carregou, não troca em silêncio). windows: só o do Windows."""
    import ctypes
    img, used = None, "engine"
    if source != "windows":
        cfg = _we_config()
        img = we_preview(cfg) if cfg else None
        if img is None and source == "engine":
            raise ValueError(_WE_NOT_READY)
    if img is None:
        used = "windows"
        buf = ctypes.create_unicode_buffer(520)
        ctypes.windll.user32.SystemParametersInfoW(0x73, 520, buf, 0)   # SPI_GETDESKWALLPAPER
        if buf.value and Path(buf.value).is_file():
            img = Path(buf.value)
    if img is None or img.stat().st_size > IMAGE_MAX_BYTES:
        raise ValueError(_BAD_WALLPAPER)
    return image_colors(img.read_bytes(), most, natural), used


def gray_tones(small, most=5):
    """Tons de cinza de uma imagem sem cor: o brilho em partes iguais, de 30% (o mínimo que ainda acende) a 100%."""
    levels = sorted(v for n, (r, g, b, a) in small.getcolors(small.width * small.height) if a >= 128
                    for v in [max(r, g, b) / 255] * n)
    tones = []
    for q in (0.1, 0.3, 0.5, 0.7, 0.95):
        v = max(0.3, levels[int(q * (len(levels) - 1))])
        if all(abs(v - t) > 0.07 for t in tones):
            tones.append(v)
    for v in (0.3, 0.65, 1.0):   # imagem de um tom só: completa para dar gradiente
        if len(tones) < 3 and all(abs(v - t) > 0.07 for t in tones):
            tones.append(v)
    return [to_hex((round(t * 255),) * 3) for t in sorted(tones)[:most]]


def image_colors(data, most=5, natural=False):
    """De 3 a 6 cores vivas de uma imagem (bytes), em #RRGGBB. Cinza, preto e cores apagadas ficam de fora.
    natural: mantém a saturação e o brilho da imagem (com piso para o LED acender), em vez de cores sólidas."""
    most = max(3, min(6, int(most)))
    import colorsys
    import io
    from PIL import Image
    if len(data) > IMAGE_MAX_BYTES:
        raise ValueError("Imagem grande demais.")
    try:
        im = Image.open(io.BytesIO(data), formats=IMAGE_FORMATS)   # só lê o cabeçalho
    except Exception:
        raise ValueError(_BAD_IMAGE) from None
    with im:
        if im.width * im.height > IMAGE_MAX_PIXELS:   # antes de descompactar: arquivo pequeno, imagem gigante
            raise ValueError("Imagem grande demais.")
        try:
            im.draft("RGB", (128, 128))
            small = im.convert("RGBA")
            small.thumbnail((128, 128))
        except Exception:
            raise ValueError(_BAD_IMAGE) from None
    bins = [[0.0] * 5 for _ in range(36)]   # por matiz (10° cada): peso, x, y, saturação, brilho
    seen = vivid = 0
    for n, (r, g, b, a) in small.getcolors(small.width * small.height):
        if a < 128:
            continue
        seen += n
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        if s < 0.35 or v < 0.3:
            continue
        vivid += n
        w = n * s * v
        box = bins[int(h * 36) % 36]
        for i, x in enumerate((1, math.cos(h * math.tau), math.sin(h * math.tau), s, v)):
            box[i] += w * x
    if not seen:
        raise ValueError("Não achei cores vivas nessa imagem. Tente uma mais colorida.")
    if vivid < seen * 0.005:   # preto e branco ou cinza: tons claros e escuros da imagem (preto seria LED apagado)
        return gray_tones(small, most)
    near = [[sum(bins[(k + d) % 36][i] for d in (-1, 0, 1)) for i in range(5)] for k in range(36)]
    total, picked = sum(b[0] for b in bins), []
    for k in sorted(range(36), key=lambda k: (-near[k][0], -bins[k][0])):
        if len(picked) == most or near[k][0] < total * 0.03:
            break
        if all(min((k - p) % 36, (p - k) % 36) >= 3 for p in picked):
            picked.append(k)
    hsv = []
    for k in picked:
        w, x, y, s, v = near[k]
        hsv.append((math.atan2(y, x) / math.tau % 1, s / w, v / w))
    h0, s0, v0 = hsv[0]
    for step in (25, -25):   # imagem de um ou dois tons: completa com vizinhos da cor principal
        if len(hsv) < 3:
            hsv.append(((h0 + step / 360) % 1, s0, v0))
    hsv.sort()   # em volta do círculo de cores, começando depois do maior vão: o gradiente fica sem tons barrentos
    gap = max(range(len(hsv)), key=lambda i: (hsv[i][0] - hsv[i - 1][0]) % 1)
    hsv = hsv[gap:] + hsv[:gap]
    # cor sólida: saturação quase total e brilho cheio; nos LEDs, cor lavada vira branco e escura fica opaca
    return [to_hex(tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, *((max(s, 0.5), max(v, 0.55)) if natural else (max(s, 0.95), 1.0)))))
            for h, s, v in hsv]


# ---------------------------------------------------------------- presets
# Dois tipos: os padrão (app/palettes.json, vêm com o app e nunca mudam) e os do usuário (app/my_presets.json).
USER_PRESETS_FILE = HERE / "my_presets.json"


LOOK_PARTS = ("mode", "brightness", "overrides", "groups", "hw", "ui", "layout")   # o que um preset guarda além das cores


def _clean_presets(d):
    """{nome: cores}. O preset da pessoa é uma lista de cores ou, com o visual inteiro, {"palette": cores, "ui": ...}."""
    d = {str(k): v.get("palette") if isinstance(v, dict) else v for k, v in d.items()}
    return {k: v for k, v in d.items() if isinstance(v, list) and parse_colors(v)}


def builtin_presets():
    return _clean_presets(_read_json(PALETTES_FILE))


def user_presets():
    return _clean_presets(_read_json(USER_PRESETS_FILE))


def load_palettes():
    """Todos os presets: os do usuário primeiro, depois os padrão."""
    mine = user_presets()
    return {**mine, **{k: v for k, v in builtin_presets().items() if k not in mine}}


def preset_looks(now=None):
    """Os presets que guardam o visual inteiro: {nome: o que muda além das cores}. now: a lista de aparelhos de agora,
    para os números de cada um apontarem para o aparelho certo."""
    out = {}
    for name, d in _read_json(USER_PRESETS_FILE).items():
        if isinstance(d, dict) and _clean_presets({name: d}):
            L = _clean_look({k: d[k] for k in LOOK_PARTS if k in d})
            L.update(brightness=_num(L.get("brightness"), 100, 5, 100), ui=dict(L["ui"], preset=name))
            out[name] = remap_state(L, now) if now else L
    return out


def preset_look(name):
    """O que muda no visual ao escolher um preset (None: não existe). Os que têm só as cores não mexem no efeito nem no brilho."""
    colors = load_palettes().get(name)
    return colors and {"palette": colors, "overrides": {}, "hw": {}, **preset_looks().get(name, {})}


def _preset_name(name):
    name = str(name or "").strip()[:40]
    if not name:
        raise ValueError("Dê um nome ao preset")
    if name in builtin_presets():
        raise ValueError("Já existe um preset padrão com esse nome. Escolha outro.")
    return name


def save_user_preset(name, colors, look=None):
    """look: guarda também o efeito, a velocidade, o brilho e a cor de cada parte. Sem ele, só as cores.
    Quais aparelhos recebem a paleta fica de fora: é um ajuste do PC, e não do visual."""
    name = _preset_name(name)
    cols = [to_hex(c) for c in parse_colors(colors)]
    if not cols:
        raise ValueError("Paleta vazia")
    u = _read_json(USER_PRESETS_FILE)   # como está no arquivo: um preset com erro de digitação também fica
    if look:
        look = dict(look, layout=look.get("layout") or layout_now() or saved_layout())
        if _night["v"] is not None:   # à noite a tela mostra o brilho desta noite: guarda o do visual
            look["brightness"] = (load_state() or {}).get("brightness", 100)
        u[name] = {"palette": cols, **{k: look[k] for k in LOOK_PARTS if k in look}}
    else:
        u[name] = cols
    _save(USER_PRESETS_FILE, json.dumps(u, indent=2, ensure_ascii=False))


def delete_user_preset(name):
    if name in builtin_presets() and name not in user_presets():
        raise ValueError("Os presets padrão não podem ser apagados")
    u = _read_json(USER_PRESETS_FILE)
    u.pop(name, None)
    _save(USER_PRESETS_FILE, json.dumps(u, indent=2, ensure_ascii=False))


def rename_user_preset(old, new):
    """Troca o nome sem mudar a ordem da lista. Os jogos, os horários, os recentes e o visual de agora acompanham."""
    new, u = _preset_name(new), _read_json(USER_PRESETS_FILE)
    if old not in u:
        raise ValueError("Esse preset não existe mais")
    if new == old:
        return
    if new in u:
        raise ValueError("Você já tem um preset com esse nome")
    _save(USER_PRESETS_FILE, json.dumps({new if k == old else k: v for k, v in u.items()}, indent=2, ensure_ascii=False))

    def follow(rows, key):
        hits = [r for r in rows if isinstance(r, dict) and r.get(key) == old]
        for r in hits:
            r[key] = new
        return hits
    auto = load_auto()
    if follow(auto["games"], "preset") + follow([s for s in auto["schedule"] if s.get("action") == "preset"], "value"):
        save_auto(auto)
    follow([_auto["game"]], "preset")
    L = load_state()
    if L and follow([L["ui"]], "preset"):
        _save(STATE_FILE, json.dumps(L, ensure_ascii=False))
    with _history_lock:
        items = history_list()
        if follow([x.get("ui") for x in items], "preset"):
            _save(_history_file(), json.dumps(items, ensure_ascii=False))


def find_preset(name):
    """(nome, cores) do preset: o nome igual ganha; depois sem ligar para maiúscula, acento e espaço; por fim um pedaço."""
    import unicodedata

    def norm(s):   # em qualquer alfabeto: "Pôr do Sol" == "por do sol", "Закат" == "закат"
        return "".join(c for c in unicodedata.normalize("NFKD", s).casefold() if c.isalnum()).replace("gtavi", "gta6")
    pal, key = load_palettes(), norm(name or "")
    if name not in pal:
        name = min((k for k in pal if key and key in norm(k)), key=lambda k: norm(k) != key, default=None)
    return name, pal.get(name)


# ---------------------------------------------------------------- Claude Color (cores por IA)
# O usuário descreve um clima no chat com o Claude, que monta um perfil e aplica. Formato:
# {"name": "Neon Miami", "description": "...", "colors": ["#FF2E88", ...], "mode": "gradiente",
#  "brightness": 100, "save": false, "fluir": false, "speed": 3,
#  "zones":   [{"device": "teclado", "zone": "", "color": "#FFFFFF"}],  cor fixa por dispositivo/zona
#  "exclude": ["teclado"],                                              dispositivos que ficam apagados de fora
#  "links":   {"ram": "span"}}                                          separate | mirror | span
_ALIASES = {"placa": "MOTHERBOARD", "placa-mae": "MOTHERBOARD", "placa-mãe": "MOTHERBOARD",
            "motherboard": "MOTHERBOARD", "ram": "DRAM", "memoria": "DRAM", "memória": "DRAM", "dram": "DRAM",
            "teclado": "KEYBOARD", "keyboard": "KEYBOARD", "mouse": "MOUSE", "gpu": "GPU", "video": "GPU",
            "cooler": "COOLER", "fan": "COOLER", "fita": "LEDSTRIP"}


def load_claude():
    d = _read_json(CLAUDE_FILE)
    hist = d.get("history")
    return {**d, "active": d.get("active") if isinstance(d.get("active"), dict) else None,
            "history": [h for h in hist if isinstance(h, dict)] if isinstance(hist, list) else []}


def _match_devices(sel, devs):
    """sel: id ('2'), apelido ('teclado', 'ram'), tipo ('KEYBOARD') ou parte do nome."""
    s = str(sel).strip().lower()
    if s.isdigit():
        return [int(s)] if int(s) < len(devs) else []
    nick = nicknames(devs)
    names = [(str(nick.get(str(i), "")).lower(), d.name.lower()) for i, d in enumerate(devs)]
    typ = _ALIASES.get(s, s.upper())
    return ([i for i, n in enumerate(names) if s in n] or [i for i, d in enumerate(devs) if dev_type(d) == typ]
            or [i for i, n in enumerate(names) if s in n[0] or s in n[1]])


def _match_zones(q, zones, given=()):
    """Zonas pedidas: vazio = todas; índice; nome exato; início de palavra; por último, trecho do nome.
    (Evita que "io" pegue "Audio" quando existe "IO Cover".) given: os nomes que a pessoa deu, que valem primeiro."""
    q = str(q or "").strip().lower()
    if not q:
        return list(range(len(zones)))
    if q.isdigit():
        return [int(q)] if int(q) < len(zones) else []
    for names in (given, [z.name for z in zones]):
        for test in (lambda n: n == q, lambda n: re.search(r"\b" + re.escape(q), n), lambda n: q in n):
            hit = [i for i, n in enumerate(names) if test(n.lower())]
            if hit:
                return hit
    return []


def resolve_profile(p, devs):
    excluded = set()
    for sel in p.get("exclude", []):
        excluded.update(_match_devices(sel, devs))
    ids = [i for i in range(len(devs)) if i not in excluded]
    overrides = {}
    for z in p.get("zones", []):
        color = parse_colors(z.get("color", ""))
        if not color:
            continue
        for di in _match_devices(z.get("device", ""), devs):
            for zi in _match_zones(z.get("zone", ""), devs[di].zones, zone_names(devs[di])):
                overrides.setdefault(str(di), {})[str(zi)] = to_hex(color[0])
    groups, links = [], {}
    for sel, lm in (p.get("links") or {}).items():
        members = _match_devices(sel, devs)
        lm = {"juntas": "mirror", "iguais": "mirror", "continuas": "span", "contínuas": "span",
              "separadas": "separate"}.get(str(lm).lower(), str(lm).lower())
        if members:
            links[dev_type(devs[members[0]])] = lm
            if lm in ("mirror", "span") and len(members) > 1:
                groups.append({"ids": members, "mode": lm})
    hw = {}
    for h in p.get("hw", []):  # efeitos nativos: [{"device": "ram", "mode": "Chase", "speed": 60}]
        for di in _match_devices(h.get("device", ""), devs):
            if any(m.name.lower() == str(h.get("mode", "")).lower() for m in devs[di].modes):
                name = next(m.name for m in devs[di].modes if m.name.lower() == str(h["mode"]).lower())
                hw[str(di)] = {"mode": name, "speed": _num(h.get("speed"), 50, 0, 100)}
    return ids, overrides, groups, links, hw


def _pfx_from_profile(p):
    """IA: "peripheral_effects": {"teclado": "onda"} -> efeito só nesse periférico."""
    out = {}
    try:
        devs = all_devices(client())
    except Exception:
        return out
    for sel, k in (p.get("peripheral_effects") or {}).items():
        for di in _match_devices(sel, devs):
            out[str(di)] = k
    return out


def change_look(p):
    """Pedido parcial (ferramenta das IAs): parte do visual salvo e troca só o que foi citado."""
    p = dict(p, name=p.get("name"), preset=p.get("preset") if not p.get("colors") else None)
    whole = None
    if p["preset"]:
        name, p["colors"] = find_preset(str(p["preset"]))
        if not name:
            raise ValueError(f"Não há um preset chamado {p['preset']}. Há estes: {', '.join(load_palettes())}")
        p.update(preset=name, name=p["name"] or name)
        whole = preset_looks().get(name)
    p["name"] = p["name"] or "AI look"
    bad = {str(k) for k in (p.get("effect"), *(p.get("peripheral_effects") or {}).values()) if k is not None} - {"static", *EFFECTS}
    if bad:
        raise ValueError(f"Efeito desconhecido: {', '.join(bad)}")
    now = layout_of(all_devices(client(refresh=True)))
    L = remap_state(load_state() or {}, now)
    if whole:   # o preset guarda o visual inteiro: o pedido muda só o que citou
        L = {**L, **remap_state(whole, now)}
    pal = [to_hex(c) for c in parse_colors(p.get("colors") or L.get("palette") or [])]
    if not pal:
        raise ValueError("Ainda não há um visual salvo: mande as cores")
    ui = dict(L.get("ui") or {})
    if p.get("colors"):
        ui["preset"] = p["preset"]   # cores novas: deixou de ser o preset de antes
    if p.get("effect"):
        ui["effect"] = p["effect"]
    if p.get("direction"):
        ui["dir"] = p["direction"]
    if p.get("speed") is not None:
        ui["speed"] = _num(p["speed"], ui.get("speed", 3), 1, 10, float)
    if p.get("peripheral_effects"):
        ui["pfx"] = {**(ui.get("pfx") or {}), **_pfx_from_profile(p)}
    bri = _num(p.get("brightness"), None, 5, 100)
    asked = any(p.get(k) is not None for k in ("effect", "direction", "speed", "peripheral_effects"))   # num jogo, o efeito dele só sai se foi pedido
    rep = apply_saved(dict(L, ui=ui), persist=True, palette=pal, brightness=None if bri is None else set_level(bri), mode=p.get("mode"),
                      ui=ui if asked else None)
    now = load_state()
    return rep, _remember_ai(dict(p, brightness=level(now["brightness"]), mode=now["mode"], effect=ui.get("effect", "static"),
                                  speed=ui.get("speed", 3), direction=ui.get("dir")), pal)


def change_device(p):
    """Pedido da IA para um aparelho só (ou uma zona dele): o resto do visual salvo fica como está."""
    devs = all_devices(client(refresh=True))
    L, nick = remap_state(load_state() or {}, layout_of(devs)), nicknames(devs)
    if not L.get("palette"):
        raise ValueError("Ainda não há um visual salvo: mande as cores")
    sel, zone, color, kind = (str(p.get(k) or "").strip() for k in ("device", "zone", "color", "effect"))
    names = [nick.get(str(i)) or d.name for i, d in enumerate(devs)]
    ids = _match_devices(sel, devs) if sel else []
    if not ids:
        raise ValueError(f"Não há um aparelho chamado {sel or '?'}. Há estes: {', '.join(names)}")
    for g in L.get("groups") or []:   # memórias ligadas seguem a cor da primeira: mudam juntas
        if set(ids) & set(g.get("ids") or []):
            ids = sorted({*ids, *g["ids"]})
    bri, rgb = _num(p.get("brightness"), None, 5, 100), parse_colors(color) if color != "palette" else []
    if not (color or kind or bri):
        raise ValueError("Diga o que mudar: cor, efeito ou brilho")
    if color and color != "palette" and not rgb:
        raise ValueError(f"Cor desconhecida: {color}")
    if kind and kind not in ("static", *EFFECTS):
        raise ValueError(f"Efeito desconhecido: {kind}")
    ui, over, hw = (dict(L.get(k) or {}) for k in ("ui", "overrides", "hw"))
    pfx, pbri = (dict(ui.get(k) or {}) for k in ("pfx", "pbri"))
    for i in ids:
        k, zones = str(i), [str(z) for z in _match_zones(zone, devs[i].zones, zone_names(devs[i]))]
        if not zones:
            raise ValueError(f"Não há uma zona chamada {zone}. Há estas: {', '.join(zone_names(devs[i]))}")
        if color:
            own = over.get(k) or {} if zone else {}   # o aparelho inteiro: sai também a cor própria de cada tecla
            over[k] = {z: c for z, c in own.items() if z not in zones} | {z: to_hex(rgb[0]) for z in zones if rgb}
        if kind:
            pfx[k] = kind
        elif color == "palette" and not zone:
            pfx.pop(k, None)
        if color or kind:
            hw.pop(k, None)   # o efeito gravado no próprio aparelho esconderia a mudança
        if bri:
            pbri[k] = bri
    on = L.get("devices")
    rep = apply_saved(L, persist=True, overrides={k: v for k, v in over.items() if v}, hw=hw, ui=dict(ui, pfx=pfx, pbri=pbri),
                      devices=sorted({*on, *ids}) if isinstance(on, list) else None)
    push_history()
    _bump()
    return rep, [names[i] for i in ids]


def _remember_ai(p, colors):
    """Lista de visuais da IA. A hora nova avisa a tela aberta, que se atualiza."""
    prof = dict(p, colors=colors, created=time.strftime("%Y-%m-%d %H:%M:%S"))
    hist = [h for h in load_claude().get("history", []) if h.get("name") != prof.get("name")]
    _save(CLAUDE_FILE, json.dumps({"active": prof, "history": ([prof] + hist)[:20]}, indent=2,
                                      ensure_ascii=False))
    return prof


def _ai_request(p):
    """O pedido de uma IA: um campo vazio (null) é como não mandar; um de outro tipo volta com a explicação, para ela acertar."""
    p = {k: v for k, v in p.items() if v is not None}
    for k in ("links", "peripheral_effects"):
        if not isinstance(p.get(k, {}), dict):
            raise ValueError(f'"{k}" precisa ser um objeto, como {{"teclado": "..."}}')
    for k in ("exclude", "zones", "hw"):
        v = p.get(k, [])
        if not isinstance(v, list) or k != "exclude" and not all(isinstance(x, dict) for x in v):
            raise ValueError(f'"{k}" precisa ser uma lista' + (" de objetos" if k != "exclude" else ""))
    return p


def apply_claude(p, allow_effect=True):
    p = _ai_request(p)
    if p.get("keep"):
        return change_look(p)
    pal = parse_colors(p.get("colors", []))
    if not pal:
        raise ValueError("Perfil de IA sem cores")
    devs = all_devices(client(refresh=True))
    ids, overrides, groups, links, hw = resolve_profile(p, devs)
    _lights.update(off=False, preview=0.0)
    chose_colors()
    stop_effect()
    bri, mode = _num(p.get("brightness"), 100, 0, 100), p.get("mode", "gradiente")
    kind = p.get("effect") or ("fluir" if p.get("fluir") else "static")
    speed = _num(p.get("speed"), 3, 1, 10, float)
    rep = apply(pal, bri, mode, ids, bool(p.get("save")), overrides=overrides, groups=groups, hw=hw,
                ui={"links": links, "effect": kind, "speed": speed, "dir": p.get("direction"),
                    "pfx": _pfx_from_profile(p)})
    if allow_effect and (kind in EFFECTS or p.get("peripheral_effects")):
        start_effect(pal, bri, mode, ids, speed, overrides, groups, kind, hw, {"dir": p.get("direction"),
                                                                              "fxdevs": p.get("effect_devices"),
                                                                              "pfx": _pfx_from_profile(p)})
    return rep, _remember_ai(p, [to_hex(c) for c in pal])


# ---------------------------------------------------------------- detecção do PC (para agentes de IA)
PC_FILE = HERE / "pc.json"   # perfil do PC escrito pelo agente de IA depois de detectar o hardware
_RGB_SOFTWARE = {  # programas RGB de fabricantes que disputam o controle dos LEDs com o OpenRGB
    "ASRock Polychrome RGB": r"polychrome|asrrgb",
    "ASUS Armoury Crate / Aura": r"armoury|aura|lightingservice|asus.*light",
    "MSI Center / Mystic Light": r"mystic|msi.?center|msi\.central|msi_center",
    "Gigabyte RGB Fusion / Control Center": r"rgb.?fusion|gigabyte control|\bgcc\b|gigabyte.*rgb",
    "Corsair iCUE": r"icue|corsair",
    "NZXT CAM": r"nzxt",
    "Razer Synapse / Chroma": r"razer",
    "Logitech G HUB": r"lghub|g hub",
    "SteelSeries GG": r"steelseries",
    "SignalRGB": r"signalrgb|signal rgb",
    "HyperX NGENUITY": r"ngenuity",
    "Thermaltake TT RGB": r"tt ?rgb|thermaltake",
    "Lian Li L-Connect": r"l-connect|lian ?li",
    "Cooler Master MasterPlus": r"masterplus|cooler ?master",
    "G.Skill Lighting Control": r"trident z lighting|g\.?skill",
    "Kingston FURY CTRL": r"fury ?ctrl|kingston",
    "Wallpaper Engine (RGB)": r"wallpaper ?engine",
}
_DETECT_PS = r"""
$ErrorActionPreference='SilentlyContinue'
$o=[ordered]@{}
$o.motherboard = Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer,Product,Version
$o.bios = Get-CimInstance Win32_BIOS | Select-Object Manufacturer,SMBIOSBIOSVersion,ReleaseDate
$o.cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name
$o.ram = @(Get-CimInstance Win32_PhysicalMemory | Select-Object Manufacturer,PartNumber,Capacity,Speed,DeviceLocator)
$o.gpu = @(Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion)
$o.os = (Get-CimInstance Win32_OperatingSystem).Caption
$o.usb = @(Get-PnpDevice -PresentOnly -Class HIDClass,USB | Select-Object -ExpandProperty FriendlyName | Sort-Object -Unique)
$o.processes = @(Get-Process | Select-Object -ExpandProperty Name | Sort-Object -Unique)
$o.services = @(Get-Service | Where-Object Status -eq Running | ForEach-Object { $_.Name + '|' + $_.DisplayName })
$o.tasks = @(Get-ScheduledTask | Where-Object State -ne 'Disabled' | ForEach-Object { $_.TaskName })
$o.installed = @(Get-ItemProperty HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*,HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*,HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\* | Where-Object DisplayName | ForEach-Object { $_.DisplayName } | Sort-Object -Unique)
$o.pawnio = [bool](Get-Service PawnIO)
$o | ConvertTo-Json -Depth 4 -Compress
"""


def detect_system():
    """Relatório do PC para um agente de IA configurar o EasyRGB sozinho."""
    raw = subprocess.run(["powershell", "-NoProfile", "-Command", _DETECT_PS], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=90,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    def tidy(v):  # o Windows devolve textos com espaços sobrando
        if isinstance(v, str):
            return v.strip()
        if isinstance(v, list):
            return [tidy(x) for x in v]
        if isinstance(v, dict):
            return {k: tidy(x) for k, x in v.items()}
        return v
    s = tidy(json.loads(raw or "{}"))
    found = []
    for name, pat in _RGB_SOFTWARE.items():
        hit = {k: [x for x in (s.get(k) or []) if re.search(pat, str(x), re.I)]
               for k in ("processes", "services", "tasks", "installed")}
        if any(hit.values()):
            found.append({"software": name, "running": bool(hit["processes"] or hit["services"]),
                          "starts_with_windows": bool(hit["tasks"] or hit["services"]), "evidence": hit})
    report = {
        "app": {"name": APP_NAME, "version": VERSION, "folder": str(ROOT), "packaged_exe": FROZEN,
                "openrgb_installed": OPENRGB_EXE.exists(), "openrgb_running": openrgb_running(),
                "pawnio_driver": bool(s.get("pawnio")), "library_ok": (HERE / "lib" / "openrgb").exists(),
                "ui_url": f"http://127.0.0.1:{UI_PORT}/", "pc_profile": PC_FILE.exists()},
        "system": {k: s.get(k) for k in ("motherboard", "bios", "cpu", "ram", "gpu", "os")},
        "usb_hid_devices": s.get("usb"),
        "rgb_software_conflicts": found,
        "vendor_bridges": vendors.detect_bridges(),
        "openrgb_devices": [],
    }
    if openrgb_running():
        try:
            report["openrgb_devices"] = device_info()
        except Exception as e:
            report["openrgb_error"] = str(e)
    tips = []
    if not OPENRGB_EXE.exists() or not s.get("pawnio"):
        tips.append("Falta instalar: peça para o usuário abrir o EasyRGB.bat (pede admin uma vez).")
    if not openrgb_running():
        tips.append("OpenRGB fechado: rode 'python rgb_controller.py conectar' ou abra o EasyRGB.bat.")
    if any(f["running"] for f in found):
        tips.append("Há software RGB de fabricante rodando: ele pode sobrescrever as cores. Pergunte ao usuário "
                    "antes de desativar a inicialização dele (nunca desinstale).")
    for b in report["vendor_bridges"]:
        if b["installed"]:
            tips.append(f"{b['app']} instalado: o EasyRGB pinta por cima dele (sem desativar). Peça para ligar no "
                        "programa a opção que deixa jogos/aplicativos controlarem a iluminação e pergunte quais "
                        "periféricos dessa marca a pessoa tem, para preencher pc.json -> vendors.")
    if openrgb_running() and not report["openrgb_devices"]:
        tips.append("OpenRGB não achou dispositivos: confira https://openrgb.org/devices.html, se o OpenRGB está "
                    "como admin e se o RGB não está desligado na BIOS.")
    report["next_steps"] = tips
    return report


_conf_cache = {"t": 0.0, "v": []}


def running_conflicts():
    """Programas RGB de fabricante abertos agora (podem trocar as cores por cima do EasyRGB). Cache de 15 s."""
    if time.time() - _conf_cache["t"] < 15:
        return _bridged(_conf_cache["v"])
    try:
        procs = running_processes()
        hits = [name for name, pat in _RGB_SOFTWARE.items()
                if "Wallpaper" not in name and any(re.search(pat, p, re.I) for p in procs)]
    except Exception:
        hits = []
    _conf_cache.update(t=time.time(), v=hits)
    return _bridged(hits)


def _bridged(hits):
    """Tira da lista os programas que o EasyRGB já controla por cima (não brigam mais)."""
    apps = {b.app for b in vendors.BRIDGES if b.key in _vend["keys"]}
    return [h for h in hits if h not in apps]


_pc_cache = {"key": None, "v": None}


def load_pc():
    """Perfil do PC. Lido de novo só quando o arquivo muda (o efeito animado consulta isto a cada quadro)."""
    try:
        st = PC_FILE.stat()
        key = (str(PC_FILE), st.st_mtime_ns, st.st_size)
    except OSError:
        _pc_cache.update(key=None, v=None)
        return None
    if key != _pc_cache["key"]:
        try:
            v = json.loads(PC_FILE.read_text(encoding="utf-8-sig"))
            _pc_cache.update(key=key, v=v if isinstance(v, dict) else None)
        except Exception:
            return None
    return json.loads(json.dumps(_pc_cache["v"])) if _pc_cache["v"] is not None else None


_TYPE_NAMES = {
    "pt": {"MOTHERBOARD": "Placa-mãe", "DRAM": "Memória RAM", "KEYBOARD": "Teclado", "MOUSE": "Mouse",
           "GPU": "Placa de vídeo", "COOLER": "Cooler", "LEDSTRIP": "Fita de LED", "MOUSEMAT": "Mousepad",
           "HEADSET": "Headset", "SPEAKER": "Caixa de som", "CASE": "Gabinete"},
    "en": {"MOTHERBOARD": "Motherboard", "DRAM": "Memory", "KEYBOARD": "Keyboard", "MOUSE": "Mouse",
           "GPU": "Graphics card", "COOLER": "Cooler", "LEDSTRIP": "LED strip", "MOUSEMAT": "Mousepad",
           "HEADSET": "Headset", "SPEAKER": "Speaker", "CASE": "Case"}}


def auto_profile(devs, lang="pt"):
    """Perfil do PC feito pelo próprio app (assistente da primeira vez), sem agente de IA:
    apelidos com a marca ("Teclado Logitech"), RAMs iguais e um resumo curto."""
    names = _TYPE_NAMES.get(lang, _TYPE_NAMES["en"])
    nick = {}
    for d in devs:
        base = names.get(d.get("type"))
        if not base:
            continue
        v = (d.get("vendor") or "").strip()
        good_vendor = v and v.lower() not in base.lower() and d.get("type") != "DRAM" and len(v) <= 20
        nick[str(d["id"])] = f"{base} {v}" if good_vendor else base
    types = [d.get("type") for d in devs]
    seen, summary = set(), []
    for d in devs:
        n = nick.get(str(d["id"]), d.get("name", ""))
        if n not in seen:
            seen.add(n)
            summary.append(n + (f" ({types.count(d.get('type'))})" if d.get("type") == "DRAM" and types.count("DRAM") > 1 else ""))
    return {"agent": "EasyRGB", "summary": ", ".join(summary), "nicknames": nick,
            "links": {"DRAM": "mirror"} if types.count("DRAM") > 1 else {},
            "notes": ["Configurado pelo assistente do próprio app." if lang == "pt" else "Set up by the app's own wizard."]}


def run_setup(body):
    """Assistente da primeira vez: salva o perfil do PC, aplica o estilo escolhido e (se pedido) liga o
    "Restaurar ao ligar o PC"."""
    lang = body.get("lang") if str(body.get("lang")) in _TYPE_NAMES else "pt"
    devs = device_info()
    prof = save_pc(auto_profile(devs, lang))
    colors = parse_colors(body.get("colors") or [])
    if not colors:
        raise ValueError("Escolha um estilo")
    links = {"ram": "mirror"} if prof["links"].get("DRAM") else {}
    rep, _ = apply_claude({"name": body.get("name") or "Meu estilo", "colors": [to_hex(c) for c in colors],
                           "mode": "gradiente", "brightness": 100, "effect": "static", "links": links})
    auto = None
    if body.get("autostart"):
        auto = autostart_installed(fresh=True) or set_autostart(True)   # já ligado pelo instalador: sem outro pedido
    return {"ok": True, "pc": prof, "report": rep, "autostart": auto}


def save_pc(p):
    """Perfil do PC: {"summary", "motherboard", "nicknames": {"<id>": "nome"}, "links": {"DRAM": "span"},
    "notes": [...], "agent": "Claude Code"}. A lista de aparelhos de agora vai junto (ver nicknames)."""
    if not isinstance(p, dict):
        raise ValueError("Perfil do PC precisa ser um objeto JSON")
    p = dict(p, configured=time.strftime("%Y-%m-%d %H:%M:%S"))
    try:
        p["layout"] = layout_of(all_devices(client(autostart=False)))
    except Exception:
        p.pop("layout", None)   # OpenRGB fechado: o layout_tick guarda quando a lista aparecer
    _save(PC_FILE, json.dumps(p, indent=2, ensure_ascii=False))
    return p


def nicknames(devs):
    """{"<número de agora>": apelido}. O perfil guarda o número do dia em que foi salvo, e a lista muda de ordem."""
    p, now = load_pc() or {}, layout_of(devs)
    nick, old = p.get("nicknames"), p.get("layout") or saved_layout() or now
    ids = {str(a): str(b) for a, b in id_map(old, now).items()}
    return {ids.get(k, k): v for k, v in nick.items() if k in ids or not k.isdigit()} if isinstance(nick, dict) else {}


# ---------------------------------------------------------------- estado salvo
def _clean_look(d):
    """Um visual lido do disco, com cada parte no formato certo: um arquivo mexido à mão não derruba nada."""
    for k in ("ui", "overrides", "hw"):
        if not isinstance(d.get(k), dict):
            d[k] = {}
    groups = d.get("groups") if isinstance(d.get("groups"), list) else []
    d["groups"] = [g for g in groups if isinstance(g, dict) and isinstance(g.get("ids"), list)]
    ui = d["ui"]
    for k in ("pfx", "pbri", "pspd"):
        if not isinstance(ui.get(k, {}), dict):
            ui[k] = {}
    if not isinstance(ui.get("speed", 3), (int, float)):
        ui["speed"] = 3
    return d


def load_state():
    d = _read_json(STATE_FILE)
    if not d:
        return None
    _clean_look(d)
    if d.get("devices") is not None and not isinstance(d.get("devices"), list):
        d["devices"] = None
    return d


def shown_look():
    """O que está nas luzes agora (também a cor que a pessoa testa e ainda não aplicou), no formato do visual salvo.
    {} se o app ainda não pintou nada."""
    if not _last:
        return {}
    return {"palette": [to_hex(c) for c in _last["palette"]], "brightness": _last["brightness"], "mode": _last["mode"],
            "devices": _last["devices"], "overrides": _last["overrides"] or {}, "groups": _last["groups"] or [],
            "hw": _last["hw"] or {}, "ui": _last["ui"] or {}, "layout": _layout_mem.get("applied")}


def apply_saved(state=None, persist=False, preset=None, **changes):
    """Reaplica o último estado salvo (ou outro), com mudanças opcionais (ex.: preset, palette, brightness)."""
    if preset is not None:
        if not (look := preset_look(preset)):   # apagado enquanto o menu da bandeja estava aberto
            raise ValueError("Esse preset não existe mais")
        changes = {**look, **changes}
    changes = {k: v for k, v in changes.items() if v is not None}
    _lights.update(off=False, preview=0.0)
    L, now = dict(state or load_state() or {}), None
    try:   # os números salvos apontam para os aparelhos certos mesmo se a lista mudou de ordem
        now = layout_of(all_devices(client()))
        L, changes = remap_state(L, now), remap_state(changes, now)
    except Exception:
        pass
    diag("look-restore", by=sys._getframe(1).f_code.co_name, changes=sorted(changes),
         saved_layout=(state or load_state() or {}).get("layout"), now_layout=_layout_mem.get("seen"),
         pfx=(L.get("ui") or {}).get("pfx"), devices=L.get("devices"))
    L.update(changes)
    pal = parse_colors(L.get("palette") or ["#FFFFFF"])
    ui = L.get("ui") or {}
    if preset is not None:
        ui = L["ui"] = dict(ui, preset=preset)
    if persist and (look := game_look()):
        game, saved = _auto["game"] or {}, load_state() or {}   # o jogo pode fechar no meio disto
        saved = remap_state(saved, now) if now else saved
        if pal == parse_colors(saved.get("palette") or []):   # só brilho ou efeito: o jogo mantém as cores dele
            _save_look(pal, L.get("brightness", 100), L.get("mode", "gradiente"), L.get("devices"), L.get("overrides"),
                       L.get("groups"), L.get("hw"), ui, layout_of(all_devices(client())))
            # o brilho e o efeito do jogo saem se foi isso que a pessoa mudou agora
            look = {k: v for k, v in look.items() if k not in ("brightness", "mode", "ui")
                    or (k not in changes and L.get(k) == saved.get(k))}
            game["look"] = look
            L.update(remap_state(look, now) if now else look)
            pal, ui, persist = parse_colors(L["palette"]), L.get("ui") or {}, False
        else:
            chose_colors()
    stop_effect()
    rep = apply(pal, int(L.get("brightness", 100)), L.get("mode", "gradiente"), L.get("devices"), False,
                overrides=L.get("overrides"), groups=L.get("groups"), hw=L.get("hw"), persist=persist, ui=ui)
    if has_animation(ui):
        start_effect(pal, int(L.get("brightness", 100)), L.get("mode", "gradiente"), L.get("devices"), float(ui.get("speed", 3)),
                     L.get("overrides"), L.get("groups"), ui.get("effect", "static"), L.get("hw"), ui)
    _night["todo"] = False
    return rep


# ---------------------------------------------------------------- manter as luzes: aparelhos que somem, voltam ou são tomados
AUTO_FILE = HERE / "automations.json"
# off: a pessoa apagou | away: apagado sozinho porque o PC está bloqueado, suspenso ou com a tela desligada
# preview: quando ela testou uma cor que ainda não aplicou (0 = as luzes mostram um visual aplicado)
_lights = {"off": False, "preview": 0.0, "keep": 0.0, "idle": False, "away": False}


def idle_seconds():
    """Há quantos segundos ninguém mexe no mouse ou no teclado (Windows)."""
    try:
        import ctypes

        class LII(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        lii = LII(ctypes.sizeof(LII), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        return ((ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0
    except Exception:
        return 0.0


def vendor_keepalive(now=None, force=False):
    """O G HUB (e afins) às vezes volta ao perfil dele por cima do EasyRGB: depois de "apagar quando ocioso",
    ao trocar de perfil de jogo ou de app em foco. Um visual parado não seria repintado sozinho, então:
    enquanto a pessoa usa o PC, repinta os aparelhos do fabricante a cada 10 s, e na hora em que ela volta.
    Ociosa, deixa o "apagar quando ocioso" do G HUB funcionar. Uma cor testada e ainda não aplicada é a que fica."""
    now = time.time() if now is None else now
    if now - _lights["preview"] < 10:
        return False   # mexendo agora: a tela já está pintando
    idle = idle_seconds() > 120
    back = _lights["idle"] and not idle
    if idle != _lights["idle"]:
        diag("idle" if idle else "back-from-idle")
    _lights["idle"] = idle
    if idle or (not back and not force and now - _lights["keep"] < 10):
        return False
    if _lights["off"] or _lights["away"]:   # apagado: se o G HUB reacender o teclado com o perfil dele, apaga de novo
        if force or back:
            diag("keepalive-off", reason="luzes apagadas pela pessoa: apaga de novo")
        _lights["keep"] = now
        return vendor_off()
    saved, look = load_state() or {}, game_look()   # jogando: o visual do jogo por cima
    if _lights["preview"]:
        saved, look = shown_look(), {}
    pal = parse_colors({**saved, **look}.get("palette") or [])
    if not pal:
        return False
    try:
        devs = all_devices(client(autostart=False))
    except Exception:
        return False
    L = {**remap_state(saved, layout_of(devs)), **remap_state(look, layout_of(devs))}
    ui = L.get("ui") or {}
    chosen = L.get("devices")
    ids = [i for i, d in enumerate(devs) if contested(d) and (chosen is None or i in chosen)]
    if force or back:   # o G HUB acabou de repor o perfil dele: o teclado saiu do modo Direct do OpenRGB
        diag("keepalive", reason="G HUB pode ter reassumido" if force else "voltou do ocioso",
             devices=[getattr(devs[i], "name", None) for i in ids], effect_on=_effect.get("on"))
        retake([devs[i] for i in ids])
    kinds = effect_map(ui.get("effect", "static"), ui, ids)
    ids = [i for i in ids if kinds.get(i) not in EFFECTS or not _effect.get("on")]   # o efeito já repinta os animados
    if not ids:
        return bool(force or back)
    _lights["keep"] = now
    try:
        if force or back:
            for i in ids:
                _hw_cache.pop(i, None)   # efeito do chip: manda o modo de novo
        apply(pal, L.get("brightness", 100), L.get("mode", "gradiente"), ids, overrides=L.get("overrides"),
              groups=L.get("groups"), persist=False, fast=not (force or back), ui=ui, hw=L.get("hw"), remember=False)
    except Exception as e:
        _log_once(f"repintar {e!r}")
        return False
    return True


def contested(dev):
    """Aparelho que o programa do fabricante também pinta (pode trocar as cores por cima do EasyRGB): os da ponte
    (G HUB...) e os do OpenRGB dessa marca com o programa aberto (ex.: teclado Logitech com o G HUB)."""
    if dev is None:
        return False
    if vendor_route(dev) or isinstance(dev, vendors.VirtualDevice):
        return True
    name = _maker(dev)
    return any(b.key in _vend["keys"] and b.key in name for b in vendors.BRIDGES)


def retake(devs):
    """Põe de novo no modo Direct os aparelhos do OpenRGB que o programa do fabricante pode ter reassumido."""
    with _lock:
        for dev in devs:
            if dev is None or vendor_route(dev) or isinstance(dev, vendors.VirtualDevice):
                continue
            try:
                m = next((m for m in dev.modes if m.name.lower() == "direct"), None)
                if m is not None:
                    dev.set_mode(m)
                    diag("retake", device=getattr(dev, "name", None), mode="Direct")
            except Exception as e:
                diag("retake-error", device=getattr(dev, "name", None), error=repr(e))
                _log_once(f"retomar {getattr(dev, 'name', '?')}: {e!r}")


def vendor_off():
    """Apaga só os aparelhos pintados pelo programa do fabricante (o resto já está apagado pelo OpenRGB)."""
    try:
        c = client(autostart=False)
        with _lock:
            for dev in all_devices(c):
                vb = vendor_route(dev)
                if vb:
                    vb.paint_keys([getattr(l, "name", "") for l in dev.leds], [(0, 0, 0)] * len(dev.leds))
                elif contested(dev):
                    dev.off()
        return True
    except Exception as e:
        _log_once(f"apagar {e!r}")
        return False


def screen_effect():
    """(está rodando?, qual) para a tela do app: o do visual salvo. Num jogo com efeito próprio, um Aplicar não pode gravar o
    do jogo; o que a pessoa está testando vai à parte ("preview")."""
    if _lights["preview"] or "ui" in game_look():
        ui = (load_state() or {}).get("ui") or {}
        return has_animation(ui), ui.get("effect") or "static"
    return _effect["on"], _effect.get("kind") if _effect["on"] else "static"


def restore_look():
    """Volta a pintar o que a pessoa está vendo agora: apagado, a cor em teste, o visual do jogo ou o salvo."""
    if _lights["away"]:
        _blackout(client(autostart=False))   # e segue: no escuro, o apply() só anota o que pintar quando o PC voltar
    if _lights["off"]:
        return vendor_off()
    if testing := _lights["preview"]:
        try:
            apply_saved(shown_look())
        finally:
            _lights["preview"] = testing   # continua por aplicar
        return True
    apply_saved(**game_look())
    return True


def layout_tick():
    """O OpenRGB achou ou perdeu aparelhos (ao ligar o PC ele acha o teclado uns 15 s depois; um teclado que
    reconecta no USB some e volta): repinta tudo com cada efeito no aparelho certo."""
    if not openrgb_running():
        return False
    try:
        c = client(autostart=False)
        with _lock:
            c.comms.requestDeviceNum()   # lê o aviso de "lista mudou" que o OpenRGB deixou esperando
        lay = layout_of(all_devices(c))
    except Exception:
        reset_client()
        return False
    if any(not s for s in lay):
        return False   # o OpenRGB ainda está relendo a lista
    if _layout_mem.get("seen") != lay:
        diag("devices", before=_layout_mem.get("seen"), now=lay, painted_with=_layout_mem.get("applied"))
    stable, _layout_mem["seen"] = _layout_mem.get("seen") == lay, lay
    if stable and vendors.uptime() > vendors.LogitechBridge.BOOT \
            and not (saved_layout() and (load_pc() or {"layout": 1}).get("layout")):
        remember_layout(lay)
    applied = _layout_mem.get("applied")
    if applied is None or applied == lay or not load_state():
        return False
    print(time.strftime("%H:%M:%S"), "[aparelhos] a lista mudou: repintando", flush=True)
    diag("devices-repaint", reason="a lista mudou depois da última pintura", off=_lights["off"],
         game=(_auto.get("game") or {}).get("process"))
    try:
        restore_look()
    except Exception as e:
        _log_once(f"repintar {e!r}")
    _layout_mem["applied"] = lay   # só depois: os números do que está nas luzes são os da lista antiga
    return True


def vendor_tick():
    """O programa do fabricante (G HUB) abriu ou reabriu depois do EasyRGB, por exemplo ao ligar o PC:
    conecta de novo e repinta por cima dele o que a pessoa estava vendo."""
    if os.environ.get("EASYRGB_NO_VENDORS") or not openrgb_running():
        return
    try:
        vendor_devices(client(autostart=False).devices)
    except Exception:
        return
    try:
        c = client(autostart=False)
        used = {getattr(d, "backend", None) for d in _vend["devs"]} | \
               {vb.key for vb in (vendor_route(d) for d in c.devices if d is not None) if vb}
    except Exception:
        used = set()
    for b in vendors.BRIDGES:
        if b.key not in _vend["keys"]:
            continue
        again = b.restarted()   # também acompanha o G HUB quando nada passa por ele (avisa para repintar)
        # só reconecta se algum aparelho é pintado pela ponte (senão ficaria repintando tudo a cada 4 s)
        if b.key in used and (again or not b.ok) and time.time() >= b.retry_at and load_state():
            try:
                restore_look()
            except Exception:
                pass
            return
    if _vend["keys"]:
        due = any(getattr(b, "take_repaint", lambda: False)() for b in vendors.BRIDGES if b.key in _vend["keys"])
        vendor_keepalive(force=due)


_beat = {"t": 0.0}
BEAT = 60


def heartbeat(now=None):
    """Resumo a cada minuto no diag.log: o efeito está vivo? quantos quadros cada aparelho recebeu? o G HUB está
    aberto? Se o teclado ficar errado, dá para ver se o app parou de pintar ou se pintou e alguém cobriu."""
    now = time.time() if now is None else now
    if now - _beat["t"] < BEAT:
        return False
    _beat["t"] = now
    th = _effect.get("thread")
    try:
        procs = vendors.process_table()
    except Exception:
        procs = {}
    stats = {str(k): dict(v) for k, v in _fx_stats.items()}
    _fx_stats.clear()
    diag("heartbeat", effect_on=_effect.get("on"), effect_kind=_effect.get("kind"),
         effect_alive=bool(th and th.is_alive()), off=_lights["off"], idle=_lights["idle"],
         preview=bool(_lights["preview"]), game=(_auto.get("game") or {}).get("process"),
         ghub=procs.get("lghub_agent.exe"), openrgb=bool(procs.get("openrgb.exe")),
         bridges={b.key: {"ok": b.ok, "connects": getattr(b, "connects", 0)} for b in vendors.BRIDGES
                  if b.key in _vend["keys"]},
         devices=_layout_mem.get("seen"), paint=stats)
    return True


# ---------------------------------------------------------------- apagar quando o PC dorme
_away = set()    # motivos atuais: "lock" (tela bloqueada), "sleep" (suspenso), "display" (monitor desligado)
_last = {}       # última pintura completa pedida ao apply(): é o que volta quando o PC acorda


def power_event(reason, away, retry=2.0):
    """Um aviso do Windows. Apaga no primeiro motivo e devolve o visual quando não sobra nenhum."""
    if away:
        _away.add(reason)
    elif reason == "lock":
        _away.clear()   # desbloqueou: tem gente na frente, mesmo que algum aviso de volta tenha se perdido
    else:
        _away.discard(reason)
    diag("power", reason=reason, away=away, still=sorted(_away))
    want = bool(_away) and load_auto()["sleep_off"]
    if want == _lights["away"] or (want and not (_last or load_state())):   # sem visual para devolver: não apaga
        return
    _lights["away"] = want
    if not openrgb_running():
        return
    if want:
        if not _lights["off"]:
            try:
                _blackout(client(autostart=False))
            except Exception as e:
                _log_once(f"apagar {e!r}")
        return
    if _lights["off"]:   # a pessoa apagou: continua apagado
        return
    # em outra tarefa: um novo bloqueio enquanto o USB não voltou precisa ser atendido na hora
    th = threading.Thread(target=_wake, args=(retry,), daemon=True)
    th.start()
    return th


def _wake(retry):
    for attempt in range(5):   # ao voltar da suspensão o OpenRGB e o USB demoram um pouco
        if _lights["away"] or _lights["off"]:
            return
        try:
            _hw_cache.clear()
            _sent.clear()
            retake(all_devices(client(autostart=False)))
            if _last:
                rep = apply(**_last, persist=False)
            else:
                rep = apply_saved(**game_look())
            if rep and all(r.get("ok") for r in rep):   # vazio: o OpenRGB ainda relê a lista
                return
        except Exception as e:
            reset_client()
            _log_once(f"acordar {e!r}")
        time.sleep(retry)


def start_power_watch(on_event=power_event):
    """Janela escondida que recebe do Windows: suspender/voltar, monitor ligado/desligado e bloqueio de tela."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes as w
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    class WNDCLASS(ctypes.Structure):
        _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
                    ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH), ("lpszMenuName", w.LPCWSTR),
                    ("lpszClassName", w.LPCWSTR)]

    class GUID(ctypes.Structure):
        _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]

    class SETTING(ctypes.Structure):   # POWERBROADCAST_SETTING (o único aviso registrado é o do monitor)
        _fields_ = [("guid", GUID), ("length", w.DWORD), ("data", w.DWORD)]

    # GUID_CONSOLE_DISPLAY_STATE: 0 = desligado, 1 = ligado, 2 = escurecido (ignorado)
    display = GUID(0x6FE69556, 0x704A, 0x47A0, (ctypes.c_ubyte * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47))
    user32.DefWindowProcW.restype = LRESULT
    user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user32.CreateWindowExW.restype = w.HWND
    user32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [
        w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    user32.RegisterPowerSettingNotification.restype = w.HANDLE
    user32.RegisterPowerSettingNotification.argtypes = [w.HANDLE, ctypes.POINTER(GUID), w.DWORD]
    kernel32.GetModuleHandleW.restype = w.HMODULE

    def proc(hwnd, msg, wp, lp):
        try:
            if msg == 0x0218:   # WM_POWERBROADCAST
                if wp == 0x4:                       # PBT_APMSUSPEND (o Windows espera uns 2 s)
                    on_event("sleep", True)
                elif wp in (0x7, 0x12):             # voltou da suspensão
                    on_event("sleep", False)
                elif wp == 0x8013 and lp:           # PBT_POWERSETTINGCHANGE
                    state = ctypes.cast(lp, ctypes.POINTER(SETTING)).contents.data
                    if state in (0, 1):
                        on_event("display", state == 0)
            elif msg == 0x02B1 and wp in (7, 8):    # WM_WTSSESSION_CHANGE: bloqueou / desbloqueou
                on_event("lock", wp == 7)
        except Exception as e:
            log_error("energia", e)
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    ready, box = threading.Event(), {}

    def loop():
        try:
            wc = WNDCLASS(lpfnWndProc=WNDPROC(proc), hInstance=kernel32.GetModuleHandleW(None),
                          lpszClassName=f"EasyRGBPower{threading.get_ident()}")
            user32.RegisterClassW(ctypes.byref(wc))
            # janela comum e invisível: uma "message-only" não recebe o aviso de suspensão
            hwnd = user32.CreateWindowExW(0, wc.lpszClassName, None, 0, 0, 0, 0, 0, None, None, wc.hInstance, None)
            box["hwnd"] = hwnd
            box["display"] = bool(user32.RegisterPowerSettingNotification(hwnd, ctypes.byref(display), 0))
            box["lock"] = bool(ctypes.WinDLL("wtsapi32").WTSRegisterSessionNotification(w.HWND(hwnd), 0))
        finally:
            ready.set()
        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=loop, daemon=True, name="energia").start()
    ready.wait(5)
    diag("power-watch", display=box.get("display"), lock=box.get("lock"))
    if not (box.get("display") and box.get("lock")):   # o resto continua funcionando; fica registrado no log
        log_error("energia", RuntimeError(f"o Windows não registrou todos os avisos: {box}"))
    return box


# ---------------------------------------------------------------- iniciar com o Windows
TASK_NAME = "EasyRGB"


_autostart_cache = {"t": 0.0, "v": False}


# ---------------------------------------------------------------- atualização automática
def check_update(force=False):
    return updater.check(sys.modules[__name__], force)


def install_update():
    return updater.install(sys.modules[__name__])


def quit_app_now(code=0):
    """Fecha o EasyRGB na hora. Nos testes automáticos (EASYRGB_NO_EXIT=1) só registra: um teste nunca pode
    derrubar a bateria inteira e fingir que passou."""
    if os.environ.get("EASYRGB_NO_EXIT"):
        _exit_attempts.append(code)
        return
    os._exit(code)


_exit_attempts = []


def quit_for_installer():
    """O instalador não consegue fechar (taskkill) um EasyRGB que roda como administrador; este pedido, que vem de
    dentro, consegue."""
    time.sleep(0.3)   # deixa a resposta chegar
    try:
        stop_effect()
    except Exception:
        pass
    quit_app_now(0)


def openrgb_open():
    """O programa OpenRGB existe, mesmo sem responder. Só para abrir e fechar: abre um processo a cada consulta."""
    r = subprocess.run(["tasklist", "/fi", "imagename eq OpenRGB.exe", "/nh"], capture_output=True, text=True,
                       errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return "OpenRGB.exe" in (r.stdout or "")


def stop_openrgb(ask=True):
    """Fecha o OpenRGB que o EasyRGB abriu. Ele roda como administrador: quem o fecha é a tarefa dele. Se não der,
    pede permissão (ask) ou deixa aberto."""
    for cmd in (["schtasks", "/end", "/tn", OPENRGB_TASK], ["taskkill", "/im", "OpenRGB.exe", "/f"]):
        subprocess.run(cmd, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if ask and openrgb_open():
        as_admin("Get-Process OpenRGB -ErrorAction SilentlyContinue | Stop-Process -Force")
    return not openrgb_open()


def ask_running_app_to_quit():
    """CLI 'sair': pede ao EasyRGB que está rodando para fechar e espera ele sair. Sem app rodando, não faz nada."""
    import urllib.request
    req = urllib.request.Request(f"http://127.0.0.1:{UI_PORT}/api/quit", data=b"{}",
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:
        return False
    for _ in range(40):
        time.sleep(0.25)
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{UI_PORT}/api/state", timeout=1).read()
        except Exception:
            return True
    return False


def vendor_sdks():
    """Baixa o kit oficial que uma ponte precisa (hoje: iCUE SDK da Corsair), só quando o programa da marca existe."""
    try:
        import vendors_more
        b = vendors_more.CorsairBridge()
        if b.installed() and not b.dll_path():
            print("Corsair iCUE SDK:", vendors_more.download_corsair_sdk())
    except Exception as e:
        _log_once(f"kit da Corsair: {e!r}")


# ---------------------------------------------------------------- idiomas extras (feitos por IA)
LANG_DIRS = (HERE / "lang", RES / "lang")   # os da pessoa (app/lang) e os que vêm com o app


def ui_strings():
    """Todos os textos da interface: {texto original: inglês}, lidos da tabela EN do index.html."""
    html = (RES / "index.html").read_text(encoding="utf-8")
    a = html.index("const EN={") + len("const EN=")
    b = html.index("\n};", a) + 2
    body = "\n".join(l for l in html[a:b].splitlines() if not l.strip().startswith("//"))
    body = re.sub(r",\s*}$", "}", body.strip())
    return json.loads(body)


def lang_file(code):
    for d in LANG_DIRS:
        f = d / f"{code}.json"
        if f.exists():
            return f
    return None


def ui_langs():
    """Idiomas que dá para escolher: os dois prontos e as traduções instaladas."""
    out = {"en": "English", "pt": "Português"}
    for f in sorted(f for d in LANG_DIRS for f in d.glob("*.json") if re.fullmatch(r"[a-z]{2,3}", f.stem)):
        out.setdefault(f.stem, str(_read_json(f).get("name") or f.stem))
    return out


HISTORY_MAX = 20
_history_lock = threading.Lock()


def _history_file():
    return HERE / "history.json"


def history_list():
    items = _read_json(_history_file(), default=[]) if _history_file().exists() else []
    return [x for x in items if isinstance(x, dict) and isinstance(x.get("palette"), list)] if isinstance(items, list) else []


def push_history(now=None):
    """Guarda o visual que acabou de ser aplicado (os últimos 20, o mais novo primeiro). Um Aplicar que se repete
    em poucos segundos (cores e depois o efeito) vira uma entrada só; visual igual ao do topo não repete."""
    L = load_state()
    if not L or not L.get("palette"):
        return
    now = time.time() if now is None else now
    entry = {k: L[k] for k in ("palette", "brightness", "mode", "devices", "overrides", "groups", "hw", "ui", "layout") if k in L}
    if len(json.dumps(entry)) > 30000:   # visual enorme (muitas zonas): não vale guardar
        return
    with _history_lock:
        items = history_list()
        same = lambda a: {k: v for k, v in a.items() if k != "t"} == entry   # noqa: E731
        if items and same(items[0]):
            return
        if items and now - float(items[0].get("t", 0)) < 8:
            items.pop(0)
        items.insert(0, dict(entry, t=now))
        _save(_history_file(), json.dumps(items[:HISTORY_MAX], ensure_ascii=False))


_OPEN_OK = re.compile(r"(?:https://github\.com/lucianookdp/EasyRGB(?:[/?#][^\s]*)?|https://openrgb\.org/devices\.html|ms-settings:network-status)\Z")


def open_external(url):
    """Abre um link do próprio EasyRGB no navegador PADRÃO da pessoa (a janela do app roda no Edge ou no Chrome, que
    podem não ser o navegador dela). Só aceita páginas do projeto no GitHub, a lista de aparelhos do OpenRGB e a tela de
    rede do Windows."""
    if not isinstance(url, str) or len(url) > 300 or not _OPEN_OK.match(url):
        raise ValueError("Esse link não pode ser aberto por aqui")
    webbrowser.open(url)


def undo_look():
    """Volta ao visual anterior (o celular usa isto). Tira o visual de agora da lista; pedir de novo volta mais um passo."""
    with _history_lock:
        items = history_list()
        if len(items) < 2:
            raise ValueError("Não há visual anterior")
        _save(_history_file(), json.dumps(items[1:], ensure_ascii=False))
    apply_saved(items[1], persist=True)


def recent_label(entry, pt=True):
    """Texto de um visual recente no menu da bandeja: o preset (ou 'Cores personalizadas') e o efeito."""
    ui = entry.get("ui") if isinstance(entry.get("ui"), dict) else {}
    name = ui.get("preset") or ("Cores personalizadas" if pt else "Custom colors")
    fx = ui.get("effect")
    return f"{name} · {fx}" if fx and fx != "static" else str(name)


def history_summary():
    out = []
    for e in history_list():
        ui = e.get("ui") if isinstance(e.get("ui"), dict) else {}
        out.append({"t": e.get("t"), "palette": e["palette"][:8], "brightness": e.get("brightness"),
                    "preset": ui.get("preset"), "effect": ui.get("effect") or "static"})
    return out




def release_notes(lang=None):
    """As novidades desta versão, que vêm junto do app. Sem tradução (ou com uma de outra versão), em inglês."""
    def text(name):
        f = next((d / name for d in (RES, ROOT / "packaging") if (d / name).exists()), None)
        return f.read_text(encoding="utf-8") if f else ""
    own = text(f"release-notes.{lang}.md") if lang else ""
    return own if f"EasyRGB {VERSION} " in own else text("release-notes.md").split("\n## Install", 1)[0]   # instalar: só no GitHub


def ui_lang():
    """Idioma escolhido no menu ("" = automático, o do Windows). Tradução que sumiu volta para automático."""
    code = _read_json(HERE / "settings.json").get("lang")
    return code if isinstance(code, str) and re.fullmatch(r"[a-z]{2,3}", code) \
        and (code in ("en", "pt") or lang_file(code)) else ""


def save_setting(**kw):
    _save(HERE / "settings.json", json.dumps({**_read_json(HERE / "settings.json"), **kw}, ensure_ascii=False))


def has_news():
    """A pessoa ainda não abriu as novidades desta versão: a tela mostra uma etiqueta ao lado do número, e só isso."""
    return _read_json(HERE / "settings.json").get("seen") != VERSION


def news_seen():
    try:
        save_setting(seen=VERSION)
    except Exception as e:   # sem gravar, a etiqueta só aparece de novo
        _log_once(f"novidades {e!r}")


def first_run():
    """Quem acabou de instalar não tem nada de novo para ver."""
    if not STATE_FILE.exists():
        news_seen()


def set_ui_lang(code):
    if code and (not isinstance(code, str) or code not in ui_langs()):
        raise ValueError("Idioma não encontrado")
    save_setting(lang=code or "")
    if _tray.get("rebuild"):
        _tray["rebuild"]()


def lang_template(code):
    """Cria app/lang/<código>.json com os textos em inglês para traduzir (mantém o que já estiver traduzido)."""
    if not re.fullmatch(r"[a-z]{2,3}", code or ""):
        raise ValueError("Use o código do idioma com 2 ou 3 letras, ex.: es, ru, de, fr, ja")
    src = ui_strings()
    f = HERE / "lang" / f"{code}.json"
    cur = json.loads(lang_file(code).read_text(encoding="utf-8")) if lang_file(code) else {}
    old = cur.get("strings", {})
    data = {"code": code, "name": cur.get("name", ""), "note": "Translate every value (keep the keys, keep {placeholders}, keep it short).",
            "english": src, "strings": {k: old.get(k, "") for k in src}}
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return f, sum(1 for v in data["strings"].values() if not v), len(src)


def lang_check(code):
    """Confere uma tradução: o que falta e placeholders {x} que sumiram."""
    f = lang_file(code)
    if not f:
        raise ValueError(f"Não existe app/lang/{code}.json. Rode: idioma {code}")
    data = json.loads(f.read_text(encoding="utf-8"))
    src, got = ui_strings(), data.get("strings", {})
    missing = [k for k in src if not got.get(k)]
    broken = [k for k in src if got.get(k) and set(re.findall(r"\{\w+\}", k)) != set(re.findall(r"\{\w+\}", got[k]))]
    return {"file": str(f), "name": data.get("name"), "total": len(src), "missing": len(missing),
            "broken_placeholders": broken[:20], "examples_missing": missing[:10]}


# ---------------------------------------------------------------- backup, diagnóstico e desfazer
BACKUP_FILES = {"pc": "pc.json", "look": "last_state.json", "automations": "automations.json",
                "my_presets": "my_presets.json", "ai": "claude_color.json", "settings": "settings.json"}


def broken_files():
    """Arquivos da pessoa que o app não consegue ler (a tela avisa antes de qualquer gravação)."""
    return [name for name in BACKUP_FILES.values() if _broken(HERE / name)]


def make_backup():
    """Tudo o que a pessoa configurou, num JSON só (para guardar ou levar para outro PC)."""
    out = {"easyrgb_backup": 1, "version": VERSION, "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    for key, name in BACKUP_FILES.items():
        v = _read_json(HERE / name)
        if v:
            out[key] = v
    if missing := broken_files():
        out["missing"] = missing   # estragados: ficam de fora, e a pessoa é avisada
    return out


def restore_backup(data, apply_now=True):
    """Volta um backup. Só aceita arquivo do EasyRGB; guarda o estado atual antes, em app/antes-de-restaurar.json."""
    if not isinstance(data, dict) or data.get("easyrgb_backup") != 1:
        raise ValueError("Este arquivo não é um backup do EasyRGB")
    if any(data.get(k) is not None and not isinstance(data[k], dict) for k in BACKUP_FILES):   # antes de gravar qualquer parte
        raise ValueError("Este backup está estragado. Nada foi mudado.")
    (HERE / "antes-de-restaurar.json").write_text(json.dumps(make_backup(), ensure_ascii=False, indent=1), encoding="utf-8")
    done = []
    for key, name in BACKUP_FILES.items():
        if key in data and data[key] is not None:
            if key == "automations":
                save_auto(data[key])
            else:
                _save(HERE / name, json.dumps(data[key], ensure_ascii=False, indent=2))
            done.append(key)
    _pc_cache.update(key=None, v=None)
    _layout_mem.update(saved=None)
    if apply_now and "look" in done:
        try:
            apply_saved()
        except Exception:
            pass
    sync_hotkeys()
    return done


def diagnostics(update=True):
    """Relatório para um agente de IA achar problemas (não aparece na interface). Sem senhas nem tokens."""
    import platform
    rep = {"easyrgb": VERSION, "frozen": FROZEN, "python": sys.version.split()[0], "windows": platform.platform(),
           "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    checks = {
        "openrgb_running": openrgb_running,
        "openrgb_installed": lambda: OPENRGB_EXE.exists(),
        "pawnio_service": lambda: subprocess.run(["sc", "query", "PawnIO"], capture_output=True,
                                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0,
        "openrgb_task": lambda: _task_xml(OPENRGB_TASK) is not None,
        "autostart_task": autostart_task_command,
        "autostart_ok": lambda: autostart_installed(fresh=True),
        "devices": lambda: [{k: d.get(k) for k in ("id", "name", "type", "backend", "vendor", "persist")}
                            | {"leds": sum(z["leds"] for z in d.get("zones", []))} for d in device_info()],
        "bridges": lambda: vendors.detect_bridges(),
        "bridge_state": lambda: [{"key": b.key, "active": b.key in _vend["keys"], "ok": getattr(b, "ok", None),
                                  "connects": getattr(b, "connects", 0), "fails": getattr(b, "fails", 0)} for b in vendors.BRIDGES],
        "conflicts": running_conflicts,
        "effect": lambda: {"on": _effect["on"], "kind": _effect.get("kind")},
        "hotkeys": lambda: {"on": load_auto().get("hotkeys"), "errors": list(_hk["errors"]), "map": load_auto().get("hotkey_map")},
        "automations": lambda: {"games": len(load_auto().get("games", [])), "schedules": len(load_auto().get("schedule", []))},
        **({"update": lambda: check_update()} if update else {}),
        "selftest_libs": lambda: {n: (__import__(n) and "ok") for n in ("openrgb", "PIL", "pystray")},
        "files": lambda: {n: (HERE / n).exists() for n in BACKUP_FILES.values()},
    }
    for name, fn in checks.items():
        try:
            rep[name] = fn()
        except Exception as e:
            rep[name] = f"ERRO: {e!r}"
    try:
        rep["log_tail"] = (HERE / "easyrgb.log").read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
    except OSError:
        rep["log_tail"] = []
    try:   # o diário (app/diag.log): os últimos eventos, sem os resumos de minuto em minuto
        lines = (HERE / "diag.log").read_text(encoding="utf-8", errors="replace").splitlines()
        rep["diag_tail"] = [l for l in lines if " heartbeat " not in l][-40:] + [l for l in lines if " heartbeat " in l][-1:]
    except OSError:
        rep["diag_tail"] = []
    return rep


def redact(text):
    """Tira do texto o nome de usuário do Windows, o nome do PC e as pastas pessoais (para colar em pedidos de ajuda)."""
    text = str(text)
    for real, fake in ((str(Path.home()), "<home>"), (str(ROOT), "<EasyRGB>"),
                       (os.environ.get("USERNAME", ""), "<usuario>"), (os.environ.get("COMPUTERNAME", ""), "<pc>")):
        if len(real) >= 3:
            for variant in {real, real.replace("\\", "/"), real.replace("\\", "\\\\")}:
                text = re.sub(re.escape(variant), fake, text, flags=re.I)
    return re.sub(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s\"']+", r"<home>", text, flags=re.I)


def support_report():
    """Texto curto para copiar e colar num pedido de ajuda: versão, Windows, aparelhos, OpenRGB e os últimos erros.
    Nada sai do PC por conta própria; a pessoa decide onde colar. Sem nome de usuário, pastas, senhas ou tokens."""
    rep = diagnostics(update=False)   # sem consulta à internet: o relatório é só local
    keep = ("easyrgb", "frozen", "windows", "openrgb_running", "openrgb_installed", "pawnio_service", "autostart_ok",
            "devices", "bridge_state", "conflicts", "effect", "automations", "selftest_libs")
    out = {k: rep.get(k) for k in keep}
    errors = [l for l in rep.get("log_tail", []) + rep.get("diag_tail", [])
              if re.search(r"error|erro|exception|traceback|fail|falh", l, re.I)]
    out["recent_errors"] = errors[-15:]
    return redact(json.dumps(out, indent=1, ensure_ascii=False, default=str))


def remove_from_windows():
    """Tira do Windows o que o configurador pôs: o OpenRGB protegido, as tarefas e a regra do firewall. Religa o ASRock
    Polychrome. É um pedido de administrador só, e nenhum se não há nada para tirar. O driver PawnIO fica: outros
    programas usam."""
    phone.remove(sys.modules[__name__])
    if not (OPENRGB_EXE.exists() or autostart_task_command() is not None or any(phone._rules())):
        return
    as_admin(f"""$ErrorActionPreference = 'SilentlyContinue'
Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false
Unregister-ScheduledTask -TaskName '{OPENRGB_TASK}' -Confirm:$false
if (Get-ScheduledTask -TaskName AsrPolychromeRGB) {{ Enable-ScheduledTask -TaskName AsrPolychromeRGB | Out-Null }}
{phone.firewall_script(False)}Get-Process OpenRGB | Stop-Process -Force
Start-Sleep 1
Remove-Item -LiteralPath '{_ps(PROTECTED)}' -Recurse -Force""")


def undo_everything(delete_data=False):
    """'Desfazer tudo': devolve o PC ao estado de antes do EasyRGB (menos desinstalar os arquivos).
    Religa o ASRock Polychrome, tira o 'Restaurar ao ligar o PC', solta o teclado para o programa da marca,
    tira o EasyRGB do Claude Desktop e (se pedido) apaga os dados da pessoa. Pede administrador uma vez."""
    stop_effect()
    for b in vendors.BRIDGES:
        try:
            b.stop()   # o G HUB e afins voltam ao perfil deles
        except Exception:
            pass
    remove_from_windows()
    done = {"autostart_removed": not autostart_installed(fresh=True)}
    try:
        import mcp_server
        done["ai_apps"] = mcp_server.disconnect_all()   # tira o EasyRGB de todas as IAs (Claude, Cursor, Copilot...)
    except Exception:
        done["ai_apps"] = []
    if delete_data:
        (HERE / "antes-de-desfazer.json").write_text(json.dumps(make_backup(), ensure_ascii=False, indent=1),
                                                    encoding="utf-8")   # última cópia, por segurança
        for f in [*(HERE / name for name in BACKUP_FILES.values()), *HERE.glob("*.estragado-*")]:
            try:
                f.unlink()
            except OSError:
                pass
        try:
            _history_file().unlink()
        except OSError:
            pass
        done["data_deleted"] = True
    return done


def _ps(s):
    """Texto seguro dentro de aspas simples do PowerShell ('O''Brien')."""
    return str(s).replace("'", "''")


def _temp_script(prefix, text):
    """Script temporário com nome único, para o atualizador. O que roda como administrador passa pelo as_admin."""
    import tempfile
    fd, name = tempfile.mkstemp(prefix=prefix, suffix=".ps1")
    with os.fdopen(fd, "w", encoding="utf-8-sig") as f:
        f.write(text)
    return Path(name)


def as_admin(script):
    """Roda um texto de PowerShell como administrador e espera acabar. Ele vai na linha de comando, não num arquivo, que
    outro programa poderia trocar enquanto o Windows espera a pessoa responder ao pedido."""
    args = subprocess.list2cmdline(["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script])
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '{_ps(args)}'"],
                   check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def setup(autostart=None):
    """Roda o configurador do Windows (OpenRGB, driver e tarefas) e espera. Ele mesmo pede administrador, uma vez."""
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "1-Configurar (admin).ps1")]
    if autostart is not None:
        cmd += ["-Autostart", "on" if autostart else "off", "-Quiet"]
    subprocess.run(cmd, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def launcher():
    """Programa que abre o EasyRGB (o atualizador usa). O pyw.exe do Windows acha o Python instalado na hora."""
    if FROZEN:
        return Path(sys.executable)
    pyw = Path(os.environ.get("WINDIR", r"C:\Windows")) / "pyw.exe"
    if pyw.exists():
        return pyw
    own = Path(sys.executable).with_name("pythonw.exe")
    return own if own.exists() else Path(sys.executable)


def _task_xml(name):
    """Definição de uma tarefa do Windows (None se não existe)."""
    r = subprocess.run(["schtasks", "/query", "/tn", name, "/xml"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        return None
    raw = r.stdout
    return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", errors="ignore")


def autostart_task_command():
    """Programa que a tarefa chama hoje (None se não existe)."""
    xml = _task_xml(TASK_NAME)
    m = re.search(r"<Command>(.*?)</Command>", xml or "")
    return m.group(1).strip().strip('"') if m else xml and ""


def autostart_installed(fresh=False):
    """A tarefa existe E o programa que ela chama ainda existe (ex.: o Python antigo não foi desinstalado)."""
    if not fresh and time.time() - _autostart_cache["t"] < 30:
        return _autostart_cache["v"]
    cmd = autostart_task_command()
    _autostart_cache.update(t=time.time(), v=bool(cmd) and Path(cmd).exists())
    return _autostart_cache["v"]


def set_autostart(on):
    """Liga ou desliga a tarefa que abre o EasyRGB (sem administrador) quando a pessoa entra no Windows."""
    if on or autostart_task_command() is not None:
        setup(on)
    return autostart_installed(fresh=True)


def needs_running():
    """Só precisa ficar aberto se tiver algo que muda as cores com o tempo."""
    a = load_auto()
    if a["sleep_off"]:   # quem apaga e acende junto com a tela é o app aberto
        return True
    if a.get("enabled", True) and (any(g.get("enabled", True) for g in a.get("games", []))
                                   or any(s.get("enabled", True) for s in a.get("schedule", []))):
        return True
    if phone.enabled(sys.modules[__name__]):
        return True
    if a.get("hotkeys"):   # atalhos de teclado precisam do EasyRGB aberto (escondido, na bandeja)
        return True
    if vendor_devices() or _vend["keys"]:   # G HUB e cia. voltam ao perfil deles se o EasyRGB fechar
        return True
    return has_animation((load_state() or {}).get("ui"))


_opening = {"on": False}   # abrindo o OpenRGB sozinho: a tela espera em vez de pedir para conectar


def _restore(tries):
    """Conecta e devolve o último visual. Devolve a conexão (None: o OpenRGB não respondeu)."""
    night_tick(load_auto())
    for _ in range(tries):
        try:
            c = client(refresh=True)
            diag("boot-devices", devices=[getattr(d, "name", None) for d in c.devices])
            if load_state():
                apply_saved()
            return c
        except Exception as e:
            diag("boot-wait", error=repr(e))
            time.sleep(2)
    return None


def bring_back():
    """Aberto pela pessoa ou reaberto por uma atualização: conecta e devolve o visual, com o efeito, sem esperar um clique.
    Com o OpenRGB fechado e sem a tarefa, o Windows pediria administrador: aí fica para o botão Conectar."""
    running = openrgb_running()
    if not running and not (OPENRGB_EXE.exists() and _task_xml(OPENRGB_TASK)):
        return
    _opening["on"] = not running
    try:
        if start_openrgb():
            _restore(1)
    except Exception as e:
        log_error("conectar", e)
    finally:
        _opening["on"] = False
        _bump()


def startup_job(argv):
    """O que fazer com as luzes quando o app abre."""
    if "--background" in argv:
        return restore_on_boot
    # "--no-browser" sozinho: aberto por uma IA, que já vai mandar o visual dela
    return bring_back if "--updated" in argv or "--no-browser" not in argv else None


def restore_on_boot():
    """Modo --background (ao ligar o PC): abre o OpenRGB, devolve o último visual e, se nada precisar ficar
    rodando (needs_running), fecha o OpenRGB e o EasyRGB: não fica nada na memória.
    As cores continuam nos chips até o PC desligar."""
    was_open = openrgb_open()
    diag("boot", openrgb_was_open=was_open)
    for _ in range(3):
        if start_openrgb():
            break
        time.sleep(5)
    c = _restore(30)
    if not needs_running():
        try:   # a RAM e o teclado podem aparecer só uns 15 s depois da placa-mãe
            painted = len(c.devices) if c else 0
            if c and load_state() and wait_for_devices(c, _saved_count()) > painted:
                apply_saved()
        except Exception as e:
            diag("boot-wait", error=repr(e))
        diag("boot-exit", reason="nada precisa ficar rodando")
        time.sleep(1)
        if not was_open:
            stop_openrgb(ask=False)
        os._exit(0)


# ---------------------------------------------------------------- compartilhar visual
def share_code(L):
    """Código curto para compartilhar um visual (independente do hardware de quem recebe)."""
    import base64
    ui = L.get("ui") if isinstance(L.get("ui"), dict) else {}
    data = {"v": 1, "c": [to_hex(c) for c in parse_colors(L.get("palette") or L.get("colors") or [])],
            "m": L.get("mode", "gradiente"), "b": _num(L.get("brightness"), 100, 0, 100),
            "e": ui.get("effect", "static"), "s": ui.get("speed", 3), "l": ui.get("links") or {}}
    if L.get("name"):
        data["n"] = L["name"]
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    return "EASYRGB1-" + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def read_share_code(code):
    import base64
    code = str(code).strip()
    prefix = next((p for p in ("EASYRGB1-", "MEURGB1-") if code.upper().startswith(p)), None)  # MEURGB1-: nome antigo
    if not prefix:
        raise ValueError("Código inválido: precisa começar com EASYRGB1-")
    b = code[len(prefix):]
    if len(b) > 4000:
        raise ValueError("Código inválido: grande demais")
    try:
        data = json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError
        cols = [to_hex(c) for c in parse_colors(data.get("c", []))][:16]
        bri = max(0, min(100, int(data.get("b", 100))))
        speed = max(1, min(10, float(data.get("s", 3))))
    except Exception:
        raise ValueError("Código inválido: não consegui ler") from None
    if not cols:
        raise ValueError("Código sem cores")
    mode = data.get("m") if data.get("m") in ("gradiente", "alternado", "zona") else "gradiente"
    eff = data.get("e") if data.get("e") in EFFECTS + ("static",) else "static"
    links = data.get("l") if isinstance(data.get("l"), dict) else {}
    return {"name": str(data.get("n", ""))[:60], "colors": cols, "mode": mode, "brightness": bri, "effect": eff,
            "speed": speed, "links": links}


# ---------------------------------------------------------------- ações rápidas (atalhos e bandeja)
_rev = {"n": 0, "msg": ""}   # a interface recarrega quando "n" muda
_FX_CYCLE = ("static", "onda", "respirar", "estrelas", "musica")


def _pt():
    """Textos da bandeja e avisos em português? Vale o idioma escolhido no menu; sem escolha, o do Windows."""
    if ui_lang():
        return ui_lang() == "pt"
    try:
        import ctypes
        return (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF) == 0x16
    except Exception:
        return True


def screen_state():
    """O que o Windows diz da tela: 2, 3 ou 4 = programa, jogo ou apresentação em tela cheia. None: não deu para saber."""
    try:
        import ctypes
        v = ctypes.c_int()
        return v.value if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(v)) == 0 else None
    except Exception:
        return None


def _bump(msg=""):
    _rev["n"] += 1
    _rev["msg"] = msg
    tray = _tray.get("icon")
    if tray:
        try:
            tray.update_menu()
            if msg and screen_state() not in (2, 3, 4):   # nada de aviso por cima de um jogo
                tray.notify(msg, APP_NAME)
        except Exception:
            pass


def quick(action, value=None):
    """Ações rápidas usadas pelos atalhos de teclado e pela bandeja. Salvam o visual."""
    L = load_state() or {"palette": ["#FF2E88", "#00D9C8"], "brightness": 100, "ui": {}}
    ui = dict(L.get("ui") or {})
    pt = _pt()
    if action in ("next", "prev", "preset"):
        names = list(load_palettes())
        if not names:
            return
        if action == "preset":
            name = value
        else:
            cur = ui.get("preset")
            i = names.index(cur) if cur in names else -1 if action == "next" else 0
            name = names[(i + (1 if action == "next" else -1)) % len(names)]
        apply_saved(L, persist=True, preset=str(name))
        push_history()
        _bump("Preset: " + name)
    elif action == "recent":   # um dos últimos visuais aplicados (menu da bandeja)
        items = history_list()
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value < len(items):
            raise ValueError("Esse visual não existe mais")
        apply_saved(items[value], persist=True)
        push_history()
        _bump(("Visual recente" if pt else "Recent look"))
    elif action == "toggle":
        if _lights["off"]:
            if _lights["preview"]:   # apagou no meio de um teste: a cor testada volta, ainda por aplicar
                _lights["off"] = False
                restore_look()
            else:
                apply_saved(L, **game_look())
            _bump("Luzes acesas" if pt else "Lights on")
        else:
            stop_effect()
            turn_off()
            _bump("Luzes apagadas" if pt else "Lights off")
    elif action in ("brighter", "dimmer", "brightness"):
        b = _num(value, 100, 5, 100) if action == "brightness" else level(_num({**L, **game_look()}.get("brightness"), 100, 0, 100)) + (10 if action == "brighter" else -10)
        b = max(5, min(100, b))
        apply_saved(L, persist=True, brightness=set_level(b))
        _bump(("Brilho " if pt else "Brightness ") + f"{b}%")
    elif action in ("effect", "next_effect"):
        cur = ui.get("effect", "static")
        ui["effect"] = value if action == "effect" else _FX_CYCLE[(_FX_CYCLE.index(cur) + 1) % len(_FX_CYCLE)
                                                                  if cur in _FX_CYCLE else 0]
        apply_saved(L, persist=True, ui=ui)
        names = {"static": ("Estático", "Static"), "fluir": ("Fluir", "Flow"), "respirar": ("Respirar", "Breathe"),
                 "musica": ("Música", "Music"), "ciclo": ("Ciclo de cores", "Color cycle"),
                 "arcoiris": ("Arco-íris", "Rainbow"), "onda": ("Onda de cores", "Color wave"),
                 "estrelas": ("Estrelas", "Starlight"), "tela": ("Cor da tela", "Screen color"),
                 "teclas": ("Reação às teclas", "Key ripple")}
        _bump(("Efeito: " if pt else "Effect: ") + names.get(ui["effect"], (ui["effect"],) * 2)[0 if pt else 1])


# Ctrl+Alt + tecla
# atalhos: ação -> combinação ("Ctrl+Alt+Right"). A pessoa escolhe no app; vazio = desligado.
HOTKEY_ACTIONS = ("next", "prev", "brighter", "dimmer", "next_effect", "toggle")
HOTKEY_DEFAULTS = {"next": "Ctrl+Alt+Right", "prev": "Ctrl+Alt+Left", "brighter": "Ctrl+Alt+Up",
                   "dimmer": "Ctrl+Alt+Down", "next_effect": "Ctrl+Alt+E", "toggle": "Ctrl+Alt+L"}
_MODS = {"ctrl": 0x0002, "alt": 0x0001, "shift": 0x0004, "win": 0x0008}
_VK = {"right": 0x27, "left": 0x25, "up": 0x26, "down": 0x28, "space": 0x20, "home": 0x24, "end": 0x23,
       "pageup": 0x21, "pagedown": 0x22, "insert": 0x2D, "delete": 0x2E, "pause": 0x13,
       **{chr(c).lower(): c for c in range(0x41, 0x5B)}, **{str(d): 0x30 + d for d in range(10)},
       **{f"f{n}": 0x6F + n for n in range(1, 25)}, **{f"num{d}": 0x60 + d for d in range(10)}}
_hk = {"thread": None, "tid": None, "errors": [], "map": None}


def parse_hotkey(combo):
    """"Ctrl+Alt+Right" -> (modificadores, tecla). Exige pelo menos um modificador (menos F13-F24),
    para não roubar uma tecla comum do teclado."""
    parts = [x.strip().lower() for x in str(combo or "").split("+") if x.strip()]
    if not parts:
        return None
    mods = 0
    for m in parts[:-1]:
        if m not in _MODS:
            return None
        mods |= _MODS[m]
    vk = _VK.get(parts[-1])
    if vk is None or (not mods and not 0x7C <= vk <= 0x87):
        return None
    return mods, vk


def clean_hotkeys(m):
    m = m if isinstance(m, dict) else {}
    out = {}
    for act in HOTKEY_ACTIONS:
        v = m.get(act, HOTKEY_DEFAULTS[act])
        out[act] = v if v == "" or parse_hotkey(v) else HOTKEY_DEFAULTS[act]
    return out


def start_hotkeys(hmap=None):
    """Atalhos globais do Windows (funcionam com qualquer janela em foco). Custo: uma thread parada esperando."""
    if _hk["thread"] and _hk["thread"].is_alive():
        return
    hmap = clean_hotkeys(hmap if hmap is not None else load_auto().get("hotkey_map"))
    table = {i + 1: (act, parse_hotkey(c)) for i, (act, c) in enumerate(hmap.items()) if c}
    _hk.update(map=hmap, errors=[])

    def loop():
        import ctypes
        from ctypes import wintypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        _hk["tid"] = kernel32.GetCurrentThreadId()
        for hid, (act, (mods, vk)) in table.items():
            if not user32.RegisterHotKey(None, hid, mods | 0x4000, vk):   # 0x4000: não repetir segurando
                _hk["errors"].append(act)   # combinação já usada por outro programa
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and msg.wParam in table:   # WM_HOTKEY
                try:
                    quick(table[msg.wParam][0])
                except Exception:
                    pass
        for hid in table:
            user32.UnregisterHotKey(None, hid)

    _hk["thread"] = threading.Thread(target=loop, daemon=True)
    _hk["thread"].start()


def stop_hotkeys():
    if _hk["thread"] and _hk["tid"]:
        import ctypes
        ctypes.windll.user32.PostThreadMessageW(_hk["tid"], 0x0012, 0, 0)   # WM_QUIT
        _hk["thread"].join(timeout=2)
    _hk.update(thread=None, tid=None)


def sync_hotkeys():
    a = load_auto()
    if not a.get("hotkeys"):
        return stop_hotkeys()
    if _hk["thread"] and _hk["map"] != a["hotkey_map"]:   # mudou um atalho: registra de novo
        stop_hotkeys()
    start_hotkeys(a["hotkey_map"])


# ícone ao lado do relógio
_tray = {"icon": None}


def _tray_summary():
    """Texto curto do estado atual, para o topo do menu e a dica ao passar o mouse."""
    pt = _pt()
    if _lights["off"]:
        return "Luzes apagadas" if pt else "Lights off"
    L = load_state() or {}
    ui = L.get("ui") or {}
    name = ui.get("preset") or ("Cores personalizadas" if pt else "Custom colors")
    return f"{name} · {int(L.get('brightness', 100))}%"


def start_tray(url):
    """Ícone na bandeja, organizado em seções: estado, abrir, visual (presets, efeito, brilho, luzes),
    atalhos e sair. Os itens marcados mostram o que está ativo agora."""
    try:
        import pystray
        from PIL import Image
    except Exception:
        return
    T = lambda p, e: p if _pt() else e  # noqa: E731
    Item, Menu = pystray.MenuItem, pystray.Menu

    def act(a, v=None):
        return lambda icon, item: threading.Thread(target=quick, args=(a, v), daemon=True).start()

    def ui():
        return ((load_state() or {}).get("ui") or {})

    def presets_items():
        mine, builtin = list(user_presets()), [n for n in builtin_presets() if n not in user_presets()]
        items = []
        for title, names in ((T("Meus presets", "My presets"), mine), (T("Padrão", "Built-in"), builtin)):
            if not names:
                continue
            if items:
                items.append(Menu.SEPARATOR)
            items.append(Item(title, None, enabled=False))
            items += [Item(n, act("preset", n), radio=True, checked=lambda it, n=n: ui().get("preset") == n)
                      for n in names]
        return items

    def bri():
        return int((load_state() or {}).get("brightness", 100))

    def recent_items():
        items = [Item(f"{i + 1}.  {recent_label(e, _pt())}", act("recent", i)) for i, e in enumerate(history_list()[:5])]
        return items or [Item(T("Nada aplicado ainda", "Nothing applied yet"), None, enabled=False)]

    def toggle_hotkeys(icon, item):
        a = load_auto()
        a["hotkeys"] = not a.get("hotkeys")
        save_auto(a)
        sync_hotkeys()
        _bump((T("Atalhos ligados", "Shortcuts on") if a["hotkeys"] else T("Atalhos desligados", "Shortcuts off")))

    def quit_app(icon, item):
        icon.stop()
        stop_effect()
        os._exit(0)

    def build():   # refeito quando a pessoa troca o idioma
        fx = [("static", T("Estático", "Static")), ("fluir", T("Fluir", "Flow")), ("respirar", T("Respirar", "Breathe")),
              ("musica", T("Música", "Music")), ("ciclo", T("Ciclo de cores", "Color cycle")),
              ("arcoiris", T("Arco-íris", "Rainbow"))]
        return Menu(
            Item(lambda it: f"{APP_NAME}  ·  {_tray_summary()}", None, enabled=False),
            Item(T("Abrir o EasyRGB", "Open EasyRGB"), lambda i, it: open_ui(url), default=True),
            Menu.SEPARATOR,
            Item(T("Presets", "Presets"), Menu(lambda: presets_items())),
            Item(T("Recentes", "Recent"), Menu(lambda: recent_items())),
            Item(T("Efeito", "Effect"), Menu(*[Item(n, act("effect", k), radio=True,
                                                    checked=lambda it, k=k: ui().get("effect", "static") == k)
                                               for k, n in fx])),
            Item(T("Brilho", "Brightness"), Menu(*[Item(f"{v}%", act("brightness", v), radio=True,
                                                        checked=lambda it, v=v: bri() == v)
                                                   for v in (100, 75, 50, 25)])),
            Item(T("Luzes acesas", "Lights on"), act("toggle"), checked=lambda it: not _lights["off"]),
            Menu.SEPARATOR,
            Item(T("Atalhos de teclado", "Keyboard shortcuts"), toggle_hotkeys, checked=lambda it: bool(load_auto().get("hotkeys"))),
            Menu.SEPARATOR,
            Item(T("Sair do EasyRGB", "Quit EasyRGB"), quit_app),
        )

    img = RES / "tray.png" if (RES / "tray.png").exists() else RES / "icon.ico"   # PNG transparente
    import ctypes
    try:   # menu da bandeja escuro quando o Windows está no modo escuro (uma chamada, sem custo depois)
        ctypes.windll.uxtheme[135](1)   # SetPreferredAppMode(AllowDark); no Windows sem isso, nada muda
    except Exception:
        pass
    icon = pystray.Icon(APP_NAME, Image.open(img), APP_NAME, build())   # ao passar o mouse: só o nome
    _tray.update(icon=icon, rebuild=lambda: setattr(icon, "menu", build()))
    threading.Thread(target=icon.run, daemon=True).start()


# ---------------------------------------------------------------- servidor web local
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", headers=()):
        # replace: o título de uma janela aberta pode trazer meio emoji
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8", "replace")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if not any(h[0].lower() == "cache-control" for h in headers):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for h in headers:
            self.send_header(*h)
        try:
            self.end_headers()
            self.wfile.write(data)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass   # a página fechou antes da resposta: normal, não é erro

    def _trusted(self):
        """Só o app (a janela do EasyRGB, a bandeja, a CLI e o servidor MCP) pode falar com a API.
        Bloqueia sites abertos no navegador (CSRF) e o truque de DNS que faz um site parecer local (rebinding)."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if (self.headers.get("Host") or "").lower() not in hosts:
            return False
        origin = self.headers.get("Origin")
        if origin and origin.lower() not in {f"http://{h}" for h in hosts}:
            return False
        if (self.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
            return False
        return True

    def _deny(self):
        return self._send(403, {"ok": False, "error": "Pedido bloqueado: só o próprio EasyRGB pode usar esta API."})

    def _fail(self, exc):
        code, msg = friendly_error(exc)
        if code >= 500:
            log_error(f"{self.command} {self.path}", exc)
        return self._send(code, {"ok": False, "error": msg})

    def do_GET(self):
        try:
            return self._do_get()
        except Exception as e:   # nunca deixa a página sem resposta
            return self._fail(e)

    def _do_get(self):
        self.path = self.path.split("?", 1)[0]   # ignora ?parâmetros (ex.: /?v=2)
        if not self._trusted():
            return self._deny()
        if self.path in ("/", "/index.html"):
            # o idioma escolhido vai na própria página: ela já nasce traduzida, sem piscar
            html = (RES / "index.html").read_bytes().replace(b"<html ", f'<html data-lang="{ui_lang()}" '.encode(), 1)
            # só o script do próprio app roda (nonce novo a cada abertura); a página não manda nada para fora
            nonce = os.urandom(16).hex()
            html = html.replace(b"<script>", f'<script nonce="{nonce}">'.encode(), 1)
            return self._send(200, html, "text/html", [("Content-Security-Policy",
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")])
        if self.path in ("/icon.png", "/favicon.ico"):
            return self._send(200, (RES / "icon.png").read_bytes(), "image/png")
        if self.path == "/api/state":
            fx_on, fx_kind = screen_effect()
            st = {"app": APP_NAME, "version": VERSION, "palettes": load_palettes(), "user_presets": list(user_presets()),
                  "conflicts": running_conflicts(), "broken": broken_files(),
                  "effect": fx_on, "effect_kind": fx_kind,
                  "connected": openrgb_running(), "connecting": _opening["on"], "devices": [], "last": None, "claude": load_claude(),
                  "folder": str(ROOT), "lang": ui_lang(), "langs": ui_langs(), "off": _lights["off"], "news": has_news(),
                  "pc": load_pc()}
            st["looks"] = preset_looks(layout_now() if st["connected"] else None)
            st["last"] = _read_json(STATE_FILE) or None
            st["preview"] = (shown_look() or None) if _lights["preview"] else None   # testado e ainda não aplicado
            st["night"] = _night["until"] if _night["clock"] is not None else None
            if st["last"]:
                st["last"]["brightness"] = level(st["last"].get("brightness", 100))   # o controle mostra o que está valendo
            if st["connected"]:
                try:
                    st["devices"] = device_info()
                    if st["pc"]:
                        st["pc"]["nicknames"] = nicknames(all_devices(client(autostart=False)))
                    now = layout_of(all_devices(client(autostart=False)))   # a tela vê os números de agora
                    st.update({k: remap_state(st[k], now) for k in ("last", "preview") if isinstance(st[k], dict)})
                except Exception as e:
                    reset_client()
                    st["error"] = str(e)
                st["conflicts"] = running_conflicts()   # depois dos dispositivos: G HUB com ponte não é conflito
                st["bridges"] = [{"key": b.key, "active": b.key in _vend["keys"], "ok": b.ok,
                                  "connects": getattr(b, "connects", 0), "fails": getattr(b, "fails", 0)}
                                 for b in vendors.BRIDGES]
            return self._send(200, st)
        if m := re.fullmatch(r"/api/notes(?:/([a-z]{2,3}))?", self.path):   # "What's new", no idioma da tela
            news_seen()
            return self._send(200, {"text": release_notes(m[1])})
        if self.path == "/api/phone":
            return self._send(200, phone.status(sys.modules[__name__]))
        if self.path == "/api/report":   # relatório para copiar num pedido de ajuda (só a janela do app; o celular não chega aqui)
            return self._send(200, {"text": support_report()})
        if self.path == "/api/history":   # os últimos visuais aplicados (resumo) e, por posição, um deles inteiro
            return self._send(200, {"items": history_summary()})
        if self.path.startswith("/api/history/"):
            items = history_list()
            i = self.path.rsplit("/", 1)[1]
            if not i.isdigit() or int(i) >= len(items):
                return self._send(404, {"ok": False, "error": "Esse visual não existe mais"})
            return self._send(200, {"ok": True, "look": {k: v for k, v in items[int(i)].items() if k != "t"}})
        if self.path == "/api/claude":
            return self._send(200, dict(load_claude(), effect=_effect["on"],
                                        effect_kind=_effect.get("kind") if _effect["on"] else "static",
                                        pc_configured=(load_pc() or {}).get("configured"),
                                        state_rev=_rev["n"], off=_lights["off"]))
        if self.path == "/api/update":
            return self._send(200, updater.status(sys.modules[__name__]))
        if self.path == "/api/ai-apps":   # IAs conhecidas: achadas no PC? conectadas? + config para "Outra IA"
            import mcp_server
            return self._send(200, {"apps": mcp_server.list_clients(), "manual": mcp_server.manual_config()})
        if self.path == "/api/backup":
            return self._send(200, make_backup())
        m = re.fullmatch(r"/lang/([a-z]{2,3})\.json", self.path)
        if m:   # tradução extra (app/lang/<código>.json)
            f = lang_file(m.group(1))
            if not f:
                return self._send(404, {"error": "sem tradução"})
            d = json.loads(f.read_text(encoding="utf-8"))
            return self._send(200, {"name": d.get("name", ""), "strings": {k: v for k, v in d.get("strings", {}).items() if v}})
        if self.path == "/api/detect":
            return self._send(200, detect_system())
        if self.path == "/api/auto":
            return self._send(200, {"auto": load_auto(), "status": _auto["status"],
                                    "game": _auto["game"], "autostart": autostart_installed(),
                                    "known": KNOWN_GAMES, "needs_running": needs_running(),
                                    "hotkey_errors": list(_hk["errors"])})
        if self.path.startswith("/api/cover/"):   # capa de um jogo da Steam, para o cartão do modo jogo
            import games
            f = games.cover_file(self.path.rsplit("/", 1)[1])
            data = f.read_bytes() if f and f.stat().st_size <= IMAGE_MAX_BYTES else b""
            kind = "image/jpeg" if data[:3] == b"\xff\xd8\xff" else "image/png" if data[:4] == b"\x89PNG" else None
            if not kind:   # só devolve o que é mesmo uma imagem
                return self._send(404, {"ok": False})
            return self._send(200, data, kind, headers=[("Cache-Control", "max-age=3600")])
        if self.path == "/api/games":
            return self._send(200, {"games": find_installed_games(force=True)})
        if self.path == "/api/programs":
            return self._send(200, {"programs": automation.open_programs()})
        if self.path == "/api/share":
            L = load_state()
            if not L:
                return self._send(400, {"ok": False, "error": "Aplique um visual antes de compartilhar"})
            return self._send(200, {"code": share_code(L)})
        self._send(404, {"error": "não encontrado"})

    def do_POST(self):
        self.path = self.path.split("?", 1)[0]
        try:
            n = max(0, min(int(self.headers.get("Content-Length") or 0), 2_000_000))
        except ValueError:
            n = 0
        raw = self.rfile.read(n) if n else b""
        if not self._trusted():
            return self._deny()
        # JSON obrigatório: um site não consegue mandar esse tipo de pedido para outro endereço sem permissão
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            return self._send(415, {"ok": False, "error": "Use Content-Type: application/json"})
        try:
            body = read_body(raw)
            if self.path == "/api/connect":
                ok = start_openrgb()
                if ok and not _last and not _lights["off"]:   # primeira conexão desde que o app abriu
                    _restore(1)
                    _bump()
                return self._send(200, {"ok": ok})
            if self.path in ("/api/apply", "/api/preview", "/api/effect", "/api/off"):
                diag("request", path=self.path, effect=body.get("kind"), on=body.get("on"),
                     persist=body.get("persist"), pfx=(body.get("ui") or {}).get("pfx") if isinstance(body.get("ui"), dict) else None)
            if self.path in ("/api/apply", "/api/preview"):
                testing = self.path == "/api/preview"
                if testing and body.get("applied") and load_state():   # descartou: volta o visual salvo ou, num jogo, o dele
                    _lights.update(off=False, preview=0.0)
                    restore_look()
                    return self._send(200, {"ok": True, "report": []})
                _lights.update(off=False, preview=time.time() if testing else 0.0)
                if not testing:
                    chose_colors()
                stop_effect()
                rep = apply(parse_colors(body.get("colors", [])), set_level(_num(body.get("brightness"), 100, 0, 100)),
                            body.get("mode", "gradiente"), body.get("devices"), bool(body.get("save")),
                            overrides=body.get("overrides"), groups=body.get("groups"),
                            persist=not testing, ui=body.get("ui"), hw=body.get("hw"))
                if not testing:
                    push_history()
                return self._send(200, {"ok": True, "report": rep})
            if self.path == "/api/effect":
                # applied: o Aplicar da tela já gravou o visual e agora só liga o efeito
                testing = not (body.get("persist") or body.get("applied"))
                _lights.update(off=_lights["off"] and not body.get("on"), preview=time.time() if testing else 0.0)
                if body.get("on"):
                    bri = set_level(_num(body.get("brightness"), 100, 0, 100))
                    stop_effect()
                    if body.get("persist"):  # uma IA acendeu as luzes: salva o estado também
                        chose_colors()
                        apply(parse_colors(body.get("colors", [])), bri,
                              body.get("mode", "gradiente"), body.get("devices"), False,
                              overrides=body.get("overrides"), groups=body.get("groups"),
                              ui=body.get("ui"), hw=body.get("hw"))
                        push_history()
                    start_effect(parse_colors(body.get("colors", [])), bri,
                                 body.get("mode", "gradiente"), body.get("devices"),
                                 _num(body.get("speed"), 3, 1, 10, float),
                                 body.get("overrides"), body.get("groups"), body.get("kind", "fluir"), body.get("hw"),
                                 body.get("ui"))
                else:
                    stop_effect()
                return self._send(200, {"ok": True, "effect": _effect["on"]})
            if self.path == "/api/off":
                stop_effect()
                turn_off()
                return self._send(200, {"ok": True})
            if self.path == "/api/auto":
                a = save_auto(body)
                sync_hotkeys()
                time.sleep(0.15)   # dá tempo de o Windows dizer se algum atalho já está em uso
                return self._send(200, {"ok": True, "auto": a, "hotkey_errors": list(_hk["errors"])})
            if self.path == "/api/phone":   # {"on": bool} ou {"reset": true} (desconectar os celulares)
                me = sys.modules[__name__]
                if body.get("reset"):
                    phone.disconnect_all(me)
                else:
                    phone.set_on(me, body.get("on") is True)
                return self._send(200, dict(phone.status(me), ok=True))
            if self.path == "/api/quick":
                quick(body.get("action"), body.get("value"))
                return self._send(200, {"ok": True})
            if self.path == "/api/autostart":
                return self._send(200, {"ok": True, "autostart": set_autostart(bool(body.get("on")))})
            if self.path == "/api/quit":   # usado pelo instalador/desinstalador: fecha o app mesmo se ele rodar como administrador
                threading.Thread(target=quit_for_installer, daemon=True).start()
                return self._send(200, {"ok": True})
            if self.path == "/api/open-url":   # abre no navegador padrão (só links do projeto)
                open_external(body.get("url"))
                return self._send(200, {"ok": True})
            if self.path == "/api/image":   # {"image": base64} -> cores; nada é gravado em disco
                import base64
                try:
                    data = base64.b64decode(body.get("image"), validate=True)
                except (TypeError, ValueError):
                    raise ValueError(_BAD_IMAGE) from None
                return self._send(200, {"ok": True, "colors": image_colors(data, *_image_opts(body))})
            if self.path == "/api/wallpaper":   # cores do papel de parede atual (Windows ou Wallpaper Engine)
                colors, source = wallpaper_colors(*_image_opts(body), _wp_source(body))
                return self._send(200, {"ok": True, "colors": colors, "source": source})
            if self.path == "/api/share":
                if body.get("code"):
                    return self._send(200, {"ok": True, "look": read_share_code(body["code"])})
                return self._send(200, {"ok": True, "code": share_code(body)})
            if self.path == "/api/update":   # baixar e instalar a versão nova (só no EasyRGB.exe)
                return self._send(200, install_update())
            if self.path == "/api/lang":
                set_ui_lang(body.get("lang"))
                return self._send(200, {"ok": True})
            if self.path == "/api/restore":
                return self._send(200, {"ok": True, "restored": restore_backup(body)})
            if self.path == "/api/undo":   # "Desfazer tudo" (a interface pede duas confirmações antes)
                if body.get("confirm") != "DESFAZER":
                    raise ValueError("Confirmação ausente")
                res = undo_everything(bool(body.get("delete_data")))
                self._send(200, {"ok": True, "done": res})
                threading.Timer(1.5, quit_app_now).start()   # fecha o EasyRGB no fim
                return
            if self.path == "/api/setup":   # assistente da primeira vez (sem precisar de IA)
                return self._send(200, run_setup(body))
            if self.path == "/api/claude":
                rep, prof = apply_claude(body)
                return self._send(200, {"ok": True, "report": rep, "profile": prof, "effect": _effect["on"],
                                        "effect_kind": _effect.get("kind") if _effect["on"] else "static"})
            if self.path == "/api/mcp":   # "Conectar a uma IA": {"app": "cursor"} (sem app: Claude Desktop)
                import mcp_server
                files = mcp_server.connect_client(body.get("app") or "claude-desktop")
                return self._send(200, {"ok": True, "files": [str(f) for f in files], "apps": mcp_server.list_clients()})
            if self.path == "/api/device":   # IA: um aparelho só: {"device": "teclado", "color": "#FF0000", "brightness": 60}
                rep, names = change_device(body)
                return self._send(200, {"ok": True, "report": rep, "devices": names})
            if self.path == "/api/strip":   # quantas luzes tem a fita desta saída: {"device": 0, "zone": 5, "leds": 24}
                resize_zone(body.get("device"), body.get("zone"), body.get("leds"))
                return self._send(200, {"ok": True})
            if self.path == "/api/zone":   # nome dado pela pessoa, e tirar da lista: {"device": 0, "zone": 5, "name": "Fita", "hidden": false}
                set_zone(body.get("device"), body.get("zone"), body.get("name"), body.get("hidden"))
                return self._send(200, {"ok": True})
            if self.path == "/api/preset":
                name = str(body.get("name") or "").strip()
                if body.get("delete"):
                    delete_user_preset(name)
                elif "rename" in body:
                    rename_user_preset(name, body["rename"])
                else:
                    # sem as cores: o visual de agora, inteiro (uma IA pediu para guardar)
                    look = body.get("look") if "colors" in body else load_state()
                    look = look if isinstance(look, dict) else {}
                    save_user_preset(name, body.get("colors", look.get("palette")), look)
                _bump()   # salvo por uma IA: aparece na tela aberta
                return self._send(200, {"ok": True, "palettes": load_palettes(), "user": list(user_presets()),
                                        "looks": preset_looks(layout_now()), "broken": broken_files()})
        except Exception as e:
            return self._fail(e)
        self._send(404, {"error": "não encontrado"})


class Server(ThreadingHTTPServer):
    """No Windows, SO_REUSEADDR deixa dois servidores na mesma porta; aqui a porta é exclusiva."""
    allow_reuse_address = False
    daemon_threads = True
    request_queue_size = 128   # o padrão (5) faz o Windows recusar pedidos quando vários chegam juntos

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _edge():
    """Navegador baseado em Chromium para o modo "app" (janela própria, sem barra de endereço).
    Edge vem em todo Windows 10/11; Chrome e Brave ficam de reserva. Nenhum: navegador padrão."""
    rel = [("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe"),
           ("BraveSoftware", "Brave-Browser", "Application", "brave.exe")]
    bases = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for r in rel:
        for base in bases:
            if base and Path(base, *r).exists():
                return Path(base, *r)
    return None


def _window_size():
    """Tamanho da janela que cabe em qualquer tela (de notebook 1366x768 a monitor 4K)."""
    try:
        import ctypes
        u = ctypes.windll.user32
        sw, sh = u.GetSystemMetrics(16), u.GetSystemMetrics(17)   # área útil (sem a barra de tarefas)
        return max(400, min(1280, sw - 60)), max(500, min(880, sh - 40))
    except Exception:
        return 1280, 860


def _focus_window(title):
    """Traz para a frente uma janela do EasyRGB que já esteja aberta (em vez de abrir outra)."""
    try:
        import ctypes
        u = ctypes.windll.user32
        hwnd = u.FindWindowW("Chrome_WidgetWin_1", title)
        if hwnd:
            u.ShowWindow(hwnd, 9)   # SW_RESTORE
            u.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def open_ui(url=None):
    """Abre a interface numa janela própria (Edge em modo app, perfil separado, ~0 MB a mais no pacote).
    Sem Edge, abre no navegador padrão."""
    url = url or f"http://127.0.0.1:{UI_PORT}/"
    if _focus_window(APP_NAME):
        return
    edge = _edge()
    if edge:
        profile = Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "EasyRGB" / "janela"
        try:
            subprocess.Popen([str(edge), f"--app={url}", f"--user-data-dir={profile}", "--window-size=%d,%d" % _window_size(),
                              "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
                              "--disable-sync", "--disable-extensions"],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)
            return
        except OSError:
            pass
    webbrowser.open(url)


def _install_error_logging():
    """Erro inesperado em qualquer parte (efeitos, automação, bandeja, atalhos) vai para o log com o detalhe,
    em vez de sumir em silêncio."""
    sys.excepthook = lambda tp, val, tb: log_error("app", val)
    threading.excepthook = lambda a: log_error(f"tarefa {getattr(a.thread, 'name', '?')}", a.exc_value)


def _is_easyrgb():
    """Quem atende na porta da tela é mesmo outro EasyRGB?"""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{UI_PORT}/api/claude", timeout=5) as r:
            return "state_rev" in json.load(r)
    except Exception:
        return False


def _alert(text):
    """Aviso numa janela do Windows, para quando nem dá para abrir a tela."""
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x40030)   # ícone de aviso, por cima das outras janelas


def serve():
    _install_error_logging()
    url = f"http://127.0.0.1:{UI_PORT}/"
    background = "--background" in sys.argv   # iniciado com o Windows: sem janela e sem navegador
    try:
        srv = Server(("127.0.0.1", UI_PORT), Handler)
    except OSError as e:
        if _is_easyrgb():   # já aberto: só mostra a tela dele
            if not background:
                open_ui(url)
            return
        log_error("porta", e)
        if not background:
            _alert(f"Outro programa está usando a porta {UI_PORT}, e o EasyRGB precisa dela. Feche esse programa ou reinicie o "
                   "PC, e abra o EasyRGB de novo." if _pt() else
                   f"Another program is using port {UI_PORT}, which EasyRGB needs. Close that program or restart the PC, then "
                   "open EasyRGB again.")
        return
    print(f"{APP_NAME} v{VERSION} rodando em {url}  (Ctrl+C para sair)")
    try:
        procs = vendors.process_table()
    except Exception:
        procs = {}
    diag("app-start", version=VERSION, exe=FROZEN, background=background, openrgb=openrgb_running(),
         ghub=bool(procs.get("lghub_agent.exe")), saved_layout=saved_layout())
    first_run()
    if job := startup_job(sys.argv):
        threading.Thread(target=job, daemon=True).start()
    if not background and "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: open_ui(url)).start()
    if OPENRGB_EXE.exists():
        shutil.rmtree(ROOT / "OpenRGB", ignore_errors=True)   # a cópia que veio no pacote já está na pasta protegida
    start_auto_engine()
    threading.Thread(target=check_update, daemon=True).start()   # vê se tem versão nova, sem atrasar nada
    threading.Thread(target=vendor_sdks, daemon=True).start()     # kit da Corsair, só se o iCUE existir
    start_tray(url)
    sync_hotkeys()
    try:
        start_power_watch()
    except Exception as e:   # sem os avisos do Windows o app abre normalmente, só não apaga ao dormir
        log_error("energia", e)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------- CLI
def _read_json_arg(argv):
    """JSON de um arquivo ou do stdin ("-"), sempre em UTF-8 (no Windows o padrão do stdin é cp1252)."""
    src = argv[1] if len(argv) > 1 else "-"
    raw = sys.stdin.buffer.read() if src == "-" else Path(src).read_bytes()
    return json.loads(raw.decode("utf-8-sig"))


def _print_report(rep):
    for r in rep:
        print(("  OK   " if r["ok"] else "  ERRO ") + r["device"]
              + (f" ({r['leds']} LEDs)" if r["ok"] else f": {r['error']}"))
    if not rep:
        print("  Nenhum dispositivo RGB foi detectado pelo OpenRGB.")


def cli(argv):
    def opt(name, default=None):
        if name in argv:
            i = argv.index(name)
            return argv[i + 1] if i + 1 < len(argv) else default
        return default

    cmd = argv[0]
    if cmd in ("mcp-claude-desktop", "conectar-ia"):   # conectar-ia [app]: liga o EasyRGB a um app de IA (MCP)
        import mcp_server
        if cmd == "conectar-ia" and len(argv) < 2:
            for c in mcp_server.list_clients():
                print(f"{c['key']:16} {c['name']:26} found={c['found']} connected={c['connected']}")
            print("\nOther AI apps (stdio MCP server):\n" + mcp_server.manual_config()["json"])
            return
        key = argv[1] if cmd == "conectar-ia" else "claude-desktop"
        print("OK:", ", ".join(map(str, mcp_server.connect_client(key))))
        print(next(c["hint"] for c in mcp_server.list_clients() if c["key"] == key))
        return
    if cmd == "autoteste":   # confere se tudo que o app precisa carrega (usado no build do .exe)
        res = {"frozen": FROZEN, "python": sys.version.split()[0]}
        for name, fn in (("openrgb", lambda: __import__("openrgb.utils")), ("pillow", lambda: __import__("PIL.ImageGrab")),
                         ("pystray", lambda: __import__("pystray")), ("pycaw", lambda: __import__("pycaw.pycaw")), ("pyaudiowpatch", lambda: __import__("pyaudiowpatch")),
                         ("audio", lambda: AudioMeter().peak() if "--sem-hardware" not in argv else 0),
                         ("screen", lambda: screen_shot().size if "--sem-hardware" not in argv else 0),
                         ("mcp", lambda: __import__("mcp_server")), ("segno", lambda: __import__("segno")), ("vendors", lambda: vendors.detect_bridges())):
            try:
                fn()
                res[name] = "ok"
            except Exception as e:
                res[name] = f"ERRO: {e!r}"
        for f in ("index.html", "phone.html", "palettes.json", "icon.png", "tray.png"):
            res[f] = "ok" if (RES / f).exists() else "FALTA"
        en = release_notes()
        res["release-notes.md"] = "ok" if en and all(release_notes(c) != en for c in ("pt", "es", "fr", "zh")) else "FALTA"
        print(json.dumps(res, indent=2, ensure_ascii=False))
        sys.exit(0 if all(v == "ok" for k, v in res.items() if k not in ("frozen", "python")) else 1)
    if cmd == "idioma":   # cria/confere uma tradução feita por IA: idioma <código> [--verificar]
        code = (argv[1] if len(argv) > 1 else "").lower()
        if "--verificar" in argv:
            print(json.dumps(lang_check(code), indent=2, ensure_ascii=False))
        else:
            f, todo, total = lang_template(code)
            print(f"OK: {f}\n{todo} of {total} texts to translate. Fill \"name\" (e.g. \"Español\") and every value in "
                  f"\"strings\" (keys = original text, \"english\" = meaning). Then: idioma {code} --verificar")
        return
    if cmd == "diagnostico":   # para agentes de IA: relatório completo de problemas (não fica na interface)
        rep = diagnostics()
        text = lambda d: redact(json.dumps(d, indent=2, ensure_ascii=False, default=str))   # noqa: E731  (pode ser colado num pedido de ajuda)
        out = HERE / "diagnostico.json"
        out.write_text(text(rep), encoding="utf-8")
        print(text({k: v for k, v in rep.items() if k != "log_tail"}))
        print(f"\nFull report (with the last log lines): {out}")
        return
    if cmd == "backup":   # backup [arquivo.json]
        f = Path(argv[1]) if len(argv) > 1 else HERE / f"backup-{time.strftime('%Y%m%d-%H%M')}.json"
        b = make_backup()
        f.write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")
        print("OK:", f, *(["\nLeft out (damaged file):", ", ".join(b["missing"])] if b.get("missing") else []))
        return
    if cmd == "restaurar":   # restaurar arquivo.json
        print("OK:", restore_backup(json.loads(Path(argv[1]).read_text(encoding="utf-8")), apply_now=False))
        return
    if cmd == "sair":   # usado pelo instalador e pelo desinstalador
        ask_running_app_to_quit()
        if "--openrgb" in argv[1:] and openrgb_open():
            stop_openrgb(ask=False)
        return
    if cmd in ("desinstalar", "celular"):   # usado pelo desinstalador ("celular remover": o das versões até a 1.4)
        remove_from_windows()
        return
    if cmd == "bibliotecas":   # usado pelo instalador: instala as bibliotecas para este Python
        ok = ensure_libs()
        print(("OK: bibliotecas em " if ok else "ERRO ao instalar as bibliotecas em ") + str(LIB))
        sys.exit(0 if ok else 1)
    if cmd == "listar":
        client()
        for d in device_info():
            print(f"[{d['id']}] {d['name']} ({d['type']})")
            print(f"     efeitos do chip: {', '.join(e['name'] for e in d['effects']) or 'nenhum'}")
            for z in d["zones"]:
                print(f"     - zona {z['name']}: {z['leds']} LEDs")
    elif cmd == "detectar":
        print(json.dumps(detect_system(), indent=2, ensure_ascii=False))
    elif cmd == "conectar":
        print("OpenRGB conectado." if start_openrgb() else "Não consegui abrir o OpenRGB.")
    elif cmd == "configurar":
        p = save_pc(_read_json_arg(argv))
        print(f"Perfil do PC salvo em {PC_FILE} ({len(p.get('nicknames') or {})} apelidos). O app atualiza sozinho.")
    elif cmd == "automacao":
        if len(argv) > 1:
            a = save_auto(_read_json_arg(argv))
            print(f"Automação salva: {len(a['games'])} jogos, {len(a['schedule'])} horários. O app aplica sozinho.")
        else:
            print(json.dumps(load_auto(), indent=2, ensure_ascii=False))
    elif cmd == "jogos":
        print(json.dumps(find_installed_games(), indent=2, ensure_ascii=False))
    elif cmd == "iniciar-com-windows":
        on = (argv[1] if len(argv) > 1 else "sim").lower() not in ("nao", "não", "off", "0", "false")
        print("Inicia com o Windows: " + ("sim" if set_autostart(on) else "não"))
    elif cmd == "compartilhar":
        L = load_state()
        print(share_code(L) if L else "Aplique um visual antes de compartilhar.")
    elif cmd == "importar":
        look = read_share_code(argv[1] if len(argv) > 1 else "")
        rep = apply_saved(persist=True, palette=look["colors"], mode=look["mode"], brightness=look["brightness"],
                          overrides={}, hw={}, ui={"effect": look["effect"], "speed": look["speed"],
                                                    "links": look["links"]})
        print(f"Importado: {look.get('name') or 'visual'} -> {' '.join(look['colors'])}")
        _print_report(rep)
    elif cmd == "desligar":
        turn_off()
        print("Tudo apagado.")
    elif cmd == "aplicar":
        arg = argv[1] if len(argv) > 1 else ""
        pal = parse_colors(arg)
        label = "paleta personalizada"
        if not pal:
            label, hexes = find_preset(arg)
            if not hexes:
                sys.exit(f"Não achei preset nem cores em: {arg!r}. Presets: {', '.join(load_palettes())}")
            pal = parse_colors(hexes)
        rep = apply(pal, int(opt("--brilho", 100)), opt("--modo", "gradiente"), save="--gravar" in argv)
        print(f"Aplicado: {label} -> {' '.join(to_hex(c) for c in pal)}")
        _print_report(rep)
    elif cmd in ("ia", "ai", "claude"):
        prof = _read_json_arg(argv)
        import urllib.error
        import urllib.request
        try:  # com o app aberto, vai por ele: a tela atualiza sozinha e o efeito "fluir" funciona
            req = urllib.request.Request(f"http://127.0.0.1:{UI_PORT}/api/claude", data=json.dumps(prof).encode(),
                                         headers={"Content-Type": "application/json"})
            res = json.loads(urllib.request.urlopen(req, timeout=60).read())
            rep, via = res["report"], "app aberto"
        except urllib.error.HTTPError as e:
            sys.exit("ERRO: " + json.loads(e.read() or b"{}").get("error", str(e)))
        except OSError:
            rep, _ = apply_claude(prof, allow_effect=False)
            via = "direto no OpenRGB"
        print(f"Perfil de IA aplicado ({via}): {prof.get('name')} -> {' '.join(prof.get('colors', []))}")
        _print_report(rep)
    else:
        print(__doc__)


if __name__ == "__main__":
    if "--mcp" in sys.argv:   # servidor MCP para apps de IA (Claude Desktop, Cursor...): fala pelo stdin/stdout
        import mcp_server
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")
        mcp_server.serve()
        sys.exit(0)
    if sys.stderr is None or sys.stdout is None:   # aberto com pythonw (sem janela): erros vão para o log
        _log = open(HERE / "easyrgb.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = _log
        print(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {APP_NAME} v{VERSION}")
    ensure_libs()   # Python novo no PC: instala as bibliotecas para ele (só na primeira vez)
    if FROZEN and not sys.argv[1:] and not OPENRGB_EXE.exists():
        setup()   # EasyRGB.exe aberto pela primeira vez: instala OpenRGB e driver (pede admin uma vez)
    args = [a for a in sys.argv[1:] if a not in ("--no-browser", "--background", "--updated")]
    if args:
        cli(args)
    else:
        serve()
