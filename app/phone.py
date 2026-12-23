# Copyright (C) 2026 lucianookdp. SPDX-License-Identifier: GPL-3.0-or-later.
"""Controlar pelo celular: um segundo servidor, na rede de casa, só enquanto a opção está ligada.

Segurança: ele não repassa nada para a API do app. Só existem as rotas escritas aqui (luzes e presets), cada
campo é conferido, e todo pedido precisa da chave que vai no QR code. A conexão é HTTP (sem criptografia)."""
import base64
import hmac
import io
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler

PORT = 6751
RULE = "EasyRGB (celular)"
MAX_BODY = 2_000_000
FAILS_PER_IP, FAILS_TOTAL, FAIL_WINDOW = 10, 60, 300

DOMAIN, PRIVATE, PUBLIC = 1, 2, 4   # perfis do Firewall do Windows (NET_FW_PROFILE_TYPE2)

rc = None        # o módulo rgb_controller (vem no sync/status, para não importar em círculo)
_srv = None
_why = ""        # ligado, mas com a porta fechada: "publica" (rede), "firewall" ou "porta" (já em uso)
_lock = threading.Lock()      # ligar/desligar o servidor e a chave
_write = threading.Lock()     # um comando do celular por vez
_guard = threading.Lock()     # _fails e _clients são usados por várias conexões ao mesmo tempo
_fails = {}                   # ip -> [horários das chaves erradas]
_clients = {}                 # ip -> {"name", "seen"}
_devices = {"at": 0.0, "v": []}


# ---------------------------------------------------------------- opção e chave
def _file():
    return rc.HERE / "phone.json"   # fora do backup de propósito: a chave não vai para "Exportar configurações"


def config():
    c = rc._read_json(_file())
    tok = c.get("token")
    return {"on": c.get("on") is True, "token": tok if isinstance(tok, str) and len(tok) >= 24 else ""}


def _save(cfg):
    rc._save(_file(), json.dumps(cfg))


def enabled(module):
    global rc
    rc = module
    return config()["on"]


def sync(module):
    """Abre ou fecha a porta conforme a opção, a rede de agora e o firewall. O app chama de poucos em poucos segundos:
    o notebook que sai de casa para um café fecha a porta sozinho. Sem a regra pronta ela não abre, senão o Windows
    pergunta à pessoa e cria uma regra que vale em rede pública."""
    global rc, _srv, _why
    rc = module
    with _lock:
        cfg = config()
        _why = "" if not cfg["on"] else "publica" if _profile() == PUBLIC else "" if firewall_ok() else "firewall"
        if _srv and (not cfg["on"] or _why):
            _srv.shutdown()
            _srv.server_close()
            _srv = None
            _clients.clear()
        if _srv or not cfg["on"] or _why:
            return
        if not cfg["token"]:
            _save(dict(cfg, token=secrets.token_urlsafe(24)))
        try:
            _srv = rc.Server(("0.0.0.0", PORT), PhoneHandler)
        except OSError:
            _why = "porta"
            return
        threading.Thread(target=_srv.serve_forever, daemon=True, name="celular").start()


def set_on(module, on):
    global rc
    rc = module
    if _rules()[1] or (on and not firewall_ok()):
        firewall(True)
    _save(dict(config(), on=bool(on)))
    sync(rc)
    if on and _why == "porta":
        _save(dict(config(), on=False))
        raise ValueError("Não consegui abrir a porta do celular. Outro programa está usando.")


def disconnect_all(module):
    """Chave nova: todo celular conectado precisa escanear o QR code outra vez."""
    global rc
    rc = module
    _save(dict(config(), token=secrets.token_urlsafe(24)))
    _clients.clear()


def remove(module):
    """'Desfazer tudo' e desinstalação: desliga e apaga a chave. A regra do firewall sai no rc.remove_from_windows."""
    global rc
    rc = module
    try:
        _file().unlink()
    except OSError:
        pass
    sync(rc)


# ---------------------------------------------------------------- rede e firewall do Windows
def _profile():
    """Perfil que o firewall está usando agora. Várias redes ao mesmo tempo (casa e VPN) vêm somadas."""
    try:
        import comtypes
        from comtypes.automation import IDispatch
        comtypes.CoInitialize()
        policy = comtypes.CoCreateInstance(comtypes.GUID.from_progid("HNetCfg.FwPolicy2"), IDispatch)
        return policy.Invoke(1, _invkind=2)   # CurrentProfileTypes
    except Exception:
        return PRIVATE   # sem resposta: a regra do firewall, que só vale em rede privada, continua protegendo


def _firewall_rules():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters"
                                                       r"\FirewallPolicy\FirewallRules") as k:
            return [str(winreg.EnumValue(k, i)[1]) for i in range(winreg.QueryInfoKey(k)[1])]
    except (ImportError, OSError):
        return []


def _rules():
    """(tem a regra do celular?, [regras que o Windows criou para o EasyRGB.exe quando a pessoa respondeu ao aviso dele]).
    Essas valem para o programa inteiro: "Permitir" libera até em rede pública e "Cancelar" bloqueia tudo."""
    exe = f"|app={sys.executable}|".lower() if rc.FROZEN else None   # no código-fonte o programa é o Python, não o EasyRGB
    rules = [r for r in _firewall_rules() if "|Active=TRUE|" in r]
    return (any(f"|Name={RULE}|" in r and "|Action=Allow|" in r for r in rules),
            [r for r in rules if exe and exe in r.lower()])


def firewall_ok():
    own, program = _rules()
    return os.name != "nt" or (own and not any("|Action=Block|" in r for r in program))


def firewall_script(add):
    """Só a regra restrita: a porta do celular, em rede privada, para a rede local. Tira as do programa inteiro."""
    ps = f"netsh advfirewall firewall delete rule name='{RULE}' | Out-Null\n"
    if rc.FROZEN:
        ps += (f"Get-NetFirewallApplicationFilter -Program '{rc._ps(sys.executable)}' -ErrorAction SilentlyContinue"
               " | Remove-NetFirewallRule\n")
    if add:
        ps += (f"netsh advfirewall firewall add rule name='{RULE}' dir=in action=allow protocol=TCP "
               f"localport={PORT} profile=private remoteip=localsubnet | Out-Null\n")
    return ps


def firewall(add):
    """Cria (ou tira) a regra. Pede administrador."""
    if os.name == "nt":
        rc.as_admin(firewall_script(add))


# ---------------------------------------------------------------- o que a tela do PC mostra
def lan_ip():
    """O endereço deste PC na rede de casa (não envia nada: só pergunta ao Windows por onde sairia)."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    home = [ip for ip in found if ipaddress.ip_address(ip).is_private and not ip.startswith(("127.", "169.254."))]
    # VPN e máquinas virtuais costumam usar 10.x e 172.x: o roteador de casa quase sempre é 192.168.x
    return next((ip for ip in home if ip.startswith("192.168.")), home[0] if home else "")


def status(module):
    sync(module)   # a pessoa pode ter acabado de marcar a rede como Privada
    cfg = config()
    out = {"on": cfg["on"], "why": _why, "url": "", "qr": "", "clients": []}
    if not _srv:
        return out
    ip = lan_ip()
    if ip:
        out["url"] = f"http://{ip}:{PORT}/m/{cfg['token']}/"
        import segno
        out["qr"] = segno.make(out["url"], error="m").svg_inline(scale=5, border=3, dark="#000", light="#fff")
    now = time.time()
    with _guard:
        seen = sorted(_clients.items(), key=lambda kv: -kv[1]["seen"])
    out["clients"] = [{"ip": ip, "name": c["name"], "online": now - c["seen"] < 15} for ip, c in seen]
    return out


# ---------------------------------------------------------------- idioma da página do celular
def language():
    code = rc.ui_lang()
    if not code and os.name == "nt":
        import ctypes
        import locale
        code = (locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage()) or "en").split("_")[0]
    return code or "en"


def dictionary(code):
    """{texto em português: texto no idioma}. Sem tradução do idioma: inglês (igual à tela do PC)."""
    if code == "pt":
        return {}
    out = dict(rc.ui_strings())
    f = rc.lang_file(code) if code != "en" else None
    if f:
        out.update({k: v for k, v in rc._read_json(f).get("strings", {}).items() if v})
    return out


# ---------------------------------------------------------------- estado e comandos
def current(live=True):
    """live: o que os aparelhos mostram agora (vale também o modo jogo e a pré-visualização feita no PC).
    live=False: o visual salvo da pessoa. É dele que saem as mudanças do celular que ficam gravadas."""
    L = dict(rc.load_state() or {})
    if live and (shown := rc.shown_look()):
        L.update(shown, ui=shown["ui"] or L.get("ui") or {})
    L.setdefault("palette", ["#FF2E88", "#9B3DFF", "#00D9C8"])
    L.setdefault("brightness", 100)
    L.setdefault("mode", "gradiente")
    L["ui"] = dict(L.get("ui") or {})
    return L


def device_list():
    if time.time() - _devices["at"] > 10:
        try:
            names = rc.nicknames(rc.all_devices(rc.client(autostart=False)))
            _devices["v"] = [{"id": d["id"], "name": str(names.get(str(d["id"])) or d["name"]), "type": d["type"]}
                             for d in rc.device_info()]
        except Exception:
            rc.reset_client()
            _devices["v"] = []
        _devices["at"] = time.time()
    return _devices["v"]


def state():
    L = current()
    ui = L["ui"]
    connected = rc.openrgb_running()
    return {"off": bool(rc._lights["off"]), "connected": connected, "colors": L["palette"], "mode": L["mode"],
            "brightness": rc.level(L["brightness"]), "effect": ui.get("effect") or "static", "music": ui.get("music") if ui.get("music") in rc.MUSIC_STYLES else "fluxo", "speed": ui.get("speed", 3),
            "pfx": ui.get("pfx") or {}, "pbri": ui.get("pbri") or {}, "pspd": ui.get("pspd") or {},
            "devices": device_list() if connected else [], "presets": rc.load_palettes(),
            "user": list(rc.user_presets()), "back": len(rc.history_list()) > 1}


def _awake():
    """Quem mexe pelo celular quer ver a luz, mesmo com o PC bloqueado ou o monitor desligado."""
    rc._away.clear()
    rc._lights["away"] = False
    rc._lights["off"] = False


def _paint(L, **changes):
    _awake()
    rc.apply_saved(L, persist=True, **changes)
    rc.push_history()   # cada mudança do celular entra na lista de recentes, e o "Desfazer" volta por ela
    rc._bump()   # a tela do PC recarrega sozinha (sem notificação)


def cmd_look(body):
    """Muda cores, brilho, modo, efeito ou velocidade. Com "device", mexe só naquele periférico."""
    L = current(live=False)
    ui = L["ui"]
    colors = None
    if "preset" in body:   # vem sozinho: o celular manda cada toque num pedido
        if str(body["preset"]) not in rc.load_palettes():
            raise ValueError("Esse preset não existe mais")
        return _paint(L, preset=str(body["preset"]))
    if "colors" in body:
        colors = rc.parse_colors(body["colors"] if isinstance(body["colors"], list) else [])[:12]
        if not colors:
            raise ValueError("Paleta vazia: escolha pelo menos uma cor.")
        colors = [rc.to_hex(c) if not isinstance(c, str) else c for c in colors]
        ui.pop("preset", None)
    if colors:
        L.update(palette=colors, overrides={}, hw={})
    effect = body.get("effect")
    if "device" in body:
        dev = next((d for d in device_list() if d["id"] == body["device"]), None)
        if not dev:
            raise ValueError("Esse aparelho não está mais conectado.")
        key = str(dev["id"])
        for field, name, lo, hi in (("brightness", "pbri", 5, 100), ("speed", "pspd", 1, 10)):
            if field in body:
                ui[name] = dict(ui.get(name) or {}, **{key: rc._num(body[field], hi, lo, hi)})
        if effect is not None:
            pfx = dict(ui.get("pfx") or {})
            pfx.pop(key, None)
            if effect == "static" or effect in rc.EFFECTS:
                pfx[key] = effect
            ui["pfx"] = pfx   # "" = igual ao computador
    else:
        if "brightness" in body:
            L["brightness"] = rc.set_level(rc._num(body["brightness"], 100, 5, 100))
        if "speed" in body:
            ui["speed"] = rc._num(body["speed"], 3, 1, 10)
        if effect == "static" or effect in rc.EFFECTS:
            ui["effect"] = effect
    if body.get("music") in rc.MUSIC_STYLES:
        ui["music"] = body["music"]
    if body.get("mode") in ("gradiente", "alternado", "zona"):
        L["mode"] = body["mode"]
    # num jogo com visual próprio, o que a pessoa pediu agora vale, mesmo que seja igual ao salvo
    asked = {"brightness": "brightness" in body and "device" not in body, "mode": "mode" in body,
             "ui": bool({"effect", "speed", "music", "device"} & set(body))}
    _paint(L, **{k: L[k] for k, yes in asked.items() if yes})


def cmd_power(body):
    if body.get("on"):
        _paint(current(live=False))
    else:
        rc.stop_effect()
        rc.turn_off()
        rc._bump()


def cmd_preset(body):
    """Guarda o visual de agora como um preset da pessoa."""
    look = current()
    rc.save_user_preset(body.get("name"), look["palette"], look)
    rc._bump()


def cmd_image(body):
    try:
        data = base64.b64decode(body.get("image"), validate=True)
    except (TypeError, ValueError):
        raise ValueError(rc._BAD_IMAGE) from None
    cmd_look({"colors": rc.image_colors(data)})


def cmd_back(body):
    """Volta ao visual anterior. Só mexe nas luzes: nada de configurações."""
    _awake()
    rc.undo_look()
    rc._bump()


COMMANDS = {"look": cmd_look, "power": cmd_power, "preset": cmd_preset, "image": cmd_image, "back": cmd_back}


# ---------------------------------------------------------------- servidor
def _device_name(agent):
    for part, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android")):
        if part in agent:
            return name
    return "Navegador"


def _icon(size):
    """Ícone da tela inicial: o do app sobre o fundo escuro (no iPhone, transparência vira preto)."""
    from PIL import Image
    im = Image.new("RGBA", (size, size), (9, 9, 11, 255))
    inner = int(size * 0.72)
    with Image.open(rc.RES / "icon.png") as src:
        logo = src.convert("RGBA").resize((inner, inner), Image.LANCZOS)
    im.alpha_composite(logo, ((size - inner) // 2,) * 2)
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "PNG")
    return buf.getvalue()


def blocked(ip, now=None):
    now = now or time.time()
    with _guard:
        for k in list(_fails):
            _fails[k] = [t for t in _fails[k] if now - t < FAIL_WINDOW]
            if not _fails[k]:
                del _fails[k]
        if len(_fails.get(ip, ())) >= FAILS_PER_IP:
            return True
        # muitas chaves erradas de vários endereços: só entra quem já tinha a chave certa
        return sum(map(len, _fails.values())) >= FAILS_TOTAL and ip not in _clients


class PhoneHandler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *a):   # o endereço leva a chave: nada vai para o log
        pass

    def _send(self, code, body, ctype="application/json", headers=()):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("" if ctype.startswith("image/") else "; charset=utf-8"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for h in headers:
            self.send_header(*h)
        try:
            self.end_headers()
            self.wfile.write(data)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def _page(self, code, paired=True):
        nonce = secrets.token_hex(16)
        lang = language()
        # "<" escapado: um texto de tradução não consegue fechar o <script>
        data = json.dumps({"lang": lang, "paired": paired, "t": dictionary(lang)}, ensure_ascii=False).replace("<", "\\u003c")
        html = (rc.RES / "phone.html").read_text(encoding="utf-8")
        html = html.replace("<script>", f'<script nonce="{nonce}">').replace("/*BOOT*/null", data)
        self._send(code, html.encode(), "text/html", [("Content-Security-Policy",
            f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src 'self' blob: data:; "
            "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")])

    def _route(self):
        """Confere quem pede. Devolve o nome da rota, ou None se já respondeu."""
        ip = self.client_address[0]
        addr = ipaddress.ip_address(ip)
        host = (self.headers.get("Host") or "").lower()
        name, _, port = host.rpartition(":")
        origin = self.headers.get("Origin")
        try:
            ipaddress.ip_address(name)   # um site com nome não consegue se passar por este PC (DNS rebinding)
        except ValueError:
            name = ""
        if not addr.is_private or not name or port != str(self.server.server_address[1]) \
                or (origin and origin.lower() != f"http://{host}"):
            self._send(403, {"ok": False})
            return None
        m = re.match(r"/m/([^/?]+)/([a-z0-9.\-]*)(?:\?.*)?$", self.path)
        if not m:
            self._send(404, {"ok": False})
            return None
        if self.command == "GET" and (m[2] == "manifest.webmanifest" or re.fullmatch(r"icon-(180|192|512)\.png", m[2])):
            return m[2]   # ícone e manifest não têm nada secreto: um ícone antigo não gasta tentativas com eles
        if blocked(ip):
            self._send(429, {"ok": False, "error": "Muitas tentativas. Espere alguns minutos."})
            return None
        cfg = config()
        if not cfg["on"] or not cfg["token"] or not hmac.compare_digest(m[1].encode(), cfg["token"].encode()):
            with _guard:
                _fails.setdefault(ip, []).append(time.time())
            if self.command == "GET" and not m[2]:
                self._page(401, paired=False)   # ícone antigo: a página explica o que fazer
            else:
                self._send(401, {"ok": False})
            return None
        with _guard:
            _fails.pop(ip, None)
            _clients[ip] = {"name": _device_name(self.headers.get("User-Agent") or ""), "seen": time.time()}
        return m[2]

    def _fail(self, route, exc):
        code, msg = rc.friendly_error(exc)
        if code >= 500:
            rc.log_error(f"celular {self.command} {route}", exc)
        self._send(code, {"ok": False, "error": msg})

    def do_GET(self):
        route = None
        try:
            route = self._route()
            if route is None:
                return
            if route == "":
                return self._page(200)
            if route == "state":
                return self._send(200, state())
            if route == "manifest.webmanifest":
                return self._send(200, {
                    "name": "EasyRGB", "short_name": "EasyRGB", "start_url": "./", "scope": "./",
                    "display": "standalone", "background_color": "#09090b", "theme_color": "#09090b",
                    "icons": [{"src": f"icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png"} for n in (192, 512)],
                }, "application/manifest+json")
            m = re.fullmatch(r"icon-(180|192|512)\.png", route)
            if m:
                return self._send(200, _icon(int(m[1])), "image/png")
            self._send(404, {"ok": False})
        except Exception as e:
            self._fail(route, e)

    def do_POST(self):
        route = None
        try:
            try:
                n = max(0, min(int(self.headers.get("Content-Length") or 0), MAX_BODY))
            except ValueError:
                n = 0
            raw = self.rfile.read(n) if n else b""
            route = self._route()
            if route is None:
                return
            if route not in COMMANDS:
                return self._send(404, {"ok": False})
            if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
                return self._send(415, {"ok": False})
            try:
                body = json.loads(raw or b"{}")
                assert isinstance(body, dict)
            except (ValueError, AssertionError, RecursionError):
                return self._send(400, {"ok": False, "error": "Corpo do pedido não é um JSON válido"})
            with _write:
                COMMANDS[route](body)
                return self._send(200, dict(state(), ok=True))
        except Exception as e:
            self._fail(route, e)
