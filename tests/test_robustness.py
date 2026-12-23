"""Bateria de robustez: o que pode dar errado no PC de quem baixa o EasyRGB.

Arquivos corrompidos, pedidos estranhos na API, hardware diferente, códigos inválidos, efeitos com qualquer
número de LEDs, scripts do instalador e o servidor MCP recebendo lixo. Nada aqui mexe no hardware real nem
nos arquivos do usuário: tudo roda numa pasta temporária com dispositivos simulados.
"""
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["EASYRGB_NO_VENDORS"] = "1"
os.environ["EASYRGB_NO_EXIT"] = "1"
import rgb_controller as rc  # noqa: E402
import updater  # noqa: E402
from test_core import FakeClient, FakeDev, FakeMode, FakeZone, HAS_LIB, fake_pc  # noqa: E402

DATA_FILES = {"STATE_FILE": "last_state.json", "CLAUDE_FILE": "claude_color.json", "PC_FILE": "pc.json",
              "AUTO_FILE": "automations.json", "USER_PRESETS_FILE": "my_presets.json"}
GARBAGE = ["", "{", "[]", "null", '"texto"', "123", '{"palette": 5, "ui": null, "devices": "x"}',
           '{"games": "x", "schedule": {"a": 1}}', "\x00\xff lixo", '{"mcpServers": 1}']


class Isolated(unittest.TestCase):
    """Pasta de dados temporária: nada toca nos arquivos reais do usuário."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        shutil.copy(APP / "palettes.json", self.tmp / "palettes.json")
        self.patches = [mock.patch.object(rc, "HERE", self.tmp),
                        mock.patch.object(tempfile, "tempdir", str(self.tmp)),   # as sobras de atualização também
                        mock.patch.object(rc, "PALETTES_FILE", self.tmp / "palettes.json")]
        self.patches += [mock.patch.object(rc, k, self.tmp / v) for k, v in DATA_FILES.items()]
        # nenhum teste (nem uma tarefa que sobre dele) pode abrir ou falar com o OpenRGB de verdade
        self.patches += [mock.patch.object(rc, n, return_value=False) for n in ("openrgb_running", "openrgb_open", "start_openrgb")]
        # nenhum teste pode registrar/remover a tarefa de inicialização do Windows de verdade
        self.patches.append(mock.patch.object(rc, "set_autostart", return_value=False))
        for p in self.patches:
            p.start()
        rc._hw_cache.clear()
        if hasattr(rc, "_pc_cache"):
            rc._pc_cache.update(key=None, v=None)
        rc._layout_mem.update(saved=None, file=None, applied=None, seen=None)
        rc._night.update(clock=None, v=None, until=None, todo=False)

    def tearDown(self):
        rc._layout_mem.update(saved=None, file=None, applied=None, seen=None)
        rc._night.update(clock=None, v=None, until=None, todo=False)
        rc.stop_effect()
        for p in self.patches:
            p.stop()
        if hasattr(rc, "_pc_cache"):
            rc._pc_cache.update(key=None, v=None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, text):
        (self.tmp / name).write_bytes(text.encode("utf-8", errors="surrogateescape"))


# ------------------------------------------------------------------ arquivos corrompidos
class TestCorruptFiles(Isolated):
    """Arquivo salvo pela metade (PC desligou), editado à mão ou de uma versão antiga: o app tem que abrir."""

    def test_loaders_survive_garbage(self):
        loaders = [rc.load_state, rc.load_auto, rc.load_palettes, rc.load_pc, rc.load_claude, rc.user_presets]
        for name in DATA_FILES.values():
            for g in GARBAGE:
                self.write(name, g)
                for fn in loaders:
                    with self.subTest(file=name, content=g[:20], fn=fn.__name__):
                        fn()   # não pode lançar exceção

    def test_auto_always_has_the_expected_shape(self):
        for g in GARBAGE:
            self.write("automations.json", g)
            a = rc.load_auto()
            with self.subTest(content=g[:20]):
                self.assertIsInstance(a, dict)
                self.assertIsInstance(a.get("games", []), list)
                self.assertIsInstance(a.get("schedule", []), list)

    def test_palettes_ignore_broken_user_presets(self):
        for g in GARBAGE:
            self.write("my_presets.json", g)
            pal = rc.load_palettes()
            with self.subTest(content=g[:20]):
                self.assertIn("GTA VI", pal)
                self.assertTrue(all(isinstance(v, list) for v in pal.values()))

    def test_backup_restore_roundtrip_and_rejects_junk(self):
        rc.save_user_preset("Meu", ["#FF0000", "#0000FF"])
        b = rc.make_backup()
        self.assertEqual(b["easyrgb_backup"], 1)
        for junk in (None, [], "x", {"easyrgb_backup": 2}, {"look": {}}):
            with self.subTest(junk=junk), self.assertRaises(ValueError):
                rc.restore_backup(junk, apply_now=False)
        with mock.patch.object(rc, "sync_hotkeys"):
            done = rc.restore_backup(b, apply_now=False)
        self.assertIn("my_presets", done)
        self.assertTrue((self.tmp / "antes-de-restaurar.json").exists())

    # o app lia o arquivo estragado como vazio e gravava por cima: os presets da pessoa sumiam de vez
    def test_saving_keeps_a_copy_of_the_broken_file(self):
        good = json.dumps({"Meu": ["#FF0000"], "Outro": ["#0000FF"]})
        for n, text in enumerate((good[:20], good[:-1] + ",}", f"[{good}]"), 1):   # cortado, vírgula a mais, lista
            self.write("my_presets.json", text)
            rc.save_user_preset("Novo", ["#00FF00"])
            kept = self.tmp / f"my_presets.estragado-{n}.json"
            with self.subTest(content=text):
                self.assertEqual(rc.user_presets(), {"Novo": ["#00FF00"]})
                self.assertTrue(kept.exists(), "o arquivo antigo foi apagado")
                self.assertEqual(kept.read_text(encoding="utf-8"), text)
        rc.save_user_preset("Mais um", ["#0000FF"])   # arquivo bom: não deixa cópia
        self.assertEqual(len(list(self.tmp.glob("*.estragado-*"))), 3)

    def test_saving_keeps_a_preset_the_app_cannot_use(self):
        self.write("my_presets.json", json.dumps({"Com erro": ["#GG0000"], "Bom": ["#FF0000"]}))
        rc.save_user_preset("Novo", ["#00FF00"])
        rc.delete_user_preset("Bom")
        self.assertEqual(rc._read_json(rc.USER_PRESETS_FILE), {"Com erro": ["#GG0000"], "Novo": ["#00FF00"]})

    def test_full_disk_says_so_and_keeps_the_file(self):
        rc._save(rc.STATE_FILE, '{"palette": ["#FF0000"]}')
        real = open

        def full(path, mode="r", **k):
            f = real(path, mode, **k)
            if "w" in mode:
                f.close()
                raise OSError(28, "No space left on device")
            return f
        with mock.patch("storage.open", full, create=True), self.assertRaises(RuntimeError) as e:
            rc._save(rc.STATE_FILE, '{"palette": ["#00FF00"]}')
        self.assertEqual(rc.friendly_error(e.exception), (400, "Não consegui salvar: o disco está cheio ou o Windows bloqueou a pasta do EasyRGB."))
        self.assertEqual([f.name for f in self.tmp.glob("last_state*")], ["last_state.json"])
        self.assertEqual(rc.load_state()["palette"], ["#FF0000"])

    def test_file_with_a_bom_is_not_broken(self):   # o PowerShell põe essa marca no começo do arquivo
        self.write("my_presets.json", "\ufeff" + json.dumps({"Meu": ["#FF0000"]}))
        self.assertEqual(rc.user_presets(), {"Meu": ["#FF0000"]})
        self.write("pc.json", "\ufeff" + json.dumps({"nicknames": {"0": "Placa"}}))
        self.assertEqual(rc.load_pc(), {"nicknames": {"0": "Placa"}})

    def test_text_reaches_the_disk_before_the_swap(self):   # senão, faltar luz logo depois deixa o arquivo vazio
        order = []
        with mock.patch.object(rc.os, "fsync", side_effect=lambda fd: order.append("disco")), \
             mock.patch.object(rc.os, "replace", side_effect=lambda a, b: order.append("troca")):
            rc._save(self.tmp / "my_presets.json", "{}")
        self.assertEqual(order, ["disco", "troca"])

    def test_screen_knows_which_file_is_broken(self):
        srv = rc.Server(("127.0.0.1", 0), rc.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def broken(path, body=None):
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}",
                                         data=body and json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r).get("broken")
        self.assertEqual(broken("/api/state"), [])
        self.write("my_presets.json", "{")
        self.assertEqual(broken("/api/state"), ["my_presets.json"])
        self.assertEqual(broken("/api/preset", {"name": "Novo", "colors": ["#00FF00"]}), [])   # salvou: o aviso some


# ------------------------------------------------------------------ API recebendo qualquer coisa
POST_ROUTES = ["/api/apply", "/api/preview", "/api/effect", "/api/off", "/api/auto", "/api/quick", "/api/share",
               "/api/restore", "/api/claude", "/api/preset", "/api/setup", "/api/undo", "/api/autostart",
               "/api/update", "/api/mcp", "/api/connect"]
BAD_BODIES = [{}, {"colors": "zz"}, {"colors": ["#GGGGGG", None, 5]}, {"colors": ["#FF0000"], "brightness": "abc"},
              {"colors": ["#FF0000"], "devices": "x"}, {"colors": ["#FF0000"], "overrides": [1, 2]},
              {"colors": ["#FF0000"], "groups": "x"}, {"colors": ["#FF0000"], "on": True, "kind": "inexistente"},
              {"colors": ["#FF0000"], "on": True, "speed": "rapido"}, {"action": "nada", "value": {"x": 1}},
              {"code": "EASYRGB1-!!!"}, {"name": "x" * 5000, "colors": ["#FF0000"] * 500},
              {"games": "x"}, {"confirm": "nao"}, {"app": "inexistente"}]


class ApiServer(Isolated):
    """O servidor do app de verdade, numa porta livre, com aparelhos simulados."""

    def setUp(self):
        super().setUp()
        self.devs = fake_pc()
        self.more = [mock.patch.object(rc, "client", return_value=FakeClient(self.devs)),
                     mock.patch.object(rc, "openrgb_running", return_value=True),
                     mock.patch.object(rc, "start_openrgb", return_value=True),
                     mock.patch.object(rc, "autostart_installed", return_value=False),
                     mock.patch.object(rc, "set_autostart", return_value=False),
                     mock.patch.object(rc, "install_update", return_value={"ok": False, "error": "teste"}),
                     mock.patch.object(rc, "undo_everything", return_value=[]),
                     mock.patch.object(rc, "sync_hotkeys")]
        for p in self.more:
            p.start()
        self.srv = rc.Server(("127.0.0.1", 0), rc.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        rc.stop_effect()   # antes de tirar os aparelhos simulados
        for p in self.more:
            p.stop()
        super().tearDown()

    def raw(self, path, data=None, ctype="application/json"):
        req = urllib.request.Request(self.base + path, data=data, headers={"Content-Type": ctype},
                                     method="GET" if data is None else "POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def alive(self):
        code, body = self.raw("/api/state")
        self.assertEqual(code, 200)
        json.loads(body)


class TestApiFuzz(ApiServer):
    def test_every_route_answers_bad_input_with_json(self):
        import mcp_server
        with mock.patch.object(mcp_server, "connect_client", side_effect=ValueError("app desconhecido")):
            for route in POST_ROUTES:
                for body in BAD_BODIES:
                    with self.subTest(route=route, body=str(body)[:60]):
                        code, data = self.raw(route, json.dumps(body).encode())
                        self.assertIn(code, (200, 400, 404), data)   # 500 = erro do app, não do pedido
                        out = json.loads(data)   # sempre JSON, nunca conexão cortada
                        if code != 200:
                            self.assertIn("error", out)
        self.alive()

    def test_body_that_is_not_json_or_not_an_object(self):
        for data in (b"{quebrado", b"\xff\xfe\x00", b"[1,2,3]", b'"so texto"', b"null", b""):
            for route in ("/api/apply", "/api/effect", "/api/preset", "/api/claude"):
                with self.subTest(route=route, data=data):
                    code, out = self.raw(route, data)
                    self.assertIn(code, (200, 400), out)
                    json.loads(out)
        self.alive()

    def test_unknown_routes_and_methods(self):
        for path in ("/nada", "/api/nada", "/../app/pc.json", "/api/state/../../x", "/%00"):
            with self.subTest(path=path):
                code, _ = self.raw(path)
                self.assertIn(code, (200, 404))
        code, _ = self.raw("/api/nada", b"{}")
        self.assertEqual(code, 404)
        self.alive()

    def test_many_requests_at_once(self):
        errors = []

        def hit(i):
            try:
                body = json.dumps({"colors": ["#FF0000", "#00FF00"], "brightness": 10 + i % 90}).encode()
                code, _ = self.raw("/api/preview", body)
                if code != 200:
                    errors.append(code)
                code, _ = self.raw("/api/state")
                if code != 200:
                    errors.append(code)
            except Exception as e:   # noqa: BLE001
                errors.append(repr(e))
        threads = [threading.Thread(target=hit, args=(i,)) for i in range(24)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(errors, [])
        self.alive()

    def test_path_traversal_does_not_leak_files(self):
        (self.tmp / "segredo.txt").write_text("nao pode vazar", encoding="utf-8")
        for path in ("/../segredo.txt", "/..%2fsegredo.txt", "/app/../segredo.txt", "/segredo.txt"):
            with self.subTest(path=path):
                _, body = self.raw(path)
                self.assertNotIn(b"nao pode vazar", body)

    # falhas achadas na bateria de 03/12/2026, cada uma com o seu teste
    def test_reader_never_sees_half_written_state(self):
        rc._save(rc.STATE_FILE, '{"palette": ["#111111"]}')
        lost, stop = [], threading.Event()

        def read():
            while not stop.is_set():
                if not rc._read_json(rc.STATE_FILE):
                    lost.append(1)
        th = threading.Thread(target=read)
        th.start()
        for i in range(150):
            rc._save(rc.STATE_FILE, json.dumps({"palette": ["#111111"] * (i + 1)}))
        stop.set()
        th.join()
        self.assertEqual(lost, [])
        self.assertEqual(list(self.tmp.glob("*.tmp")), [])

    def test_damaged_backup_changes_nothing(self):
        rc._save(rc.PC_FILE, '{"summary": "meu"}')
        with self.assertRaises(ValueError):
            rc.restore_backup({"easyrgb_backup": 1, "pc": {"summary": "outro"}, "automations": "x"}, apply_now=False)
        self.assertEqual(rc._read_json(rc.PC_FILE)["summary"], "meu")

    def test_junk_values_are_refused_without_internal_errors(self):
        rc.save_auto({"games": [None, "x", {"process": "a.exe"}], "schedule": None})
        self.assertEqual([g["process"] for g in rc.load_auto()["games"]], ["a.exe"])
        for route, body in (("/api/lang", {"lang": ["en"]}), ("/api/quick", {"action": "preset", "value": "apagado"}),
                            ("/api/apply", {"colors": True}), ("/api/preset", {"name": 5, "colors": 7})):
            with self.subTest(route=route):
                self.assertEqual(self.raw(route, json.dumps(body).encode())[0], 400)
        self.assertEqual(self.raw("/api/preview", b'{"colors": ["#FF0000"], "brightness": 1e999}')[0], 200)

    def test_page_only_runs_its_own_script(self):
        seen = set()
        for _ in range(2):
            with urllib.request.urlopen(self.base + "/", timeout=15) as r:
                csp, html = r.headers["Content-Security-Policy"], r.read().decode("utf-8")
            nonce = re.search(r"script-src 'nonce-([0-9a-f]{32})';", csp).group(1)
            self.assertEqual(html.count("<script"), 1)
            self.assertIn(f'<script nonce="{nonce}">', html)
            self.assertIn("frame-ancestors 'none'", csp)
            self.assertNotIn("http", csp)   # nada vem de fora: a tela abre igual sem internet
            self.assertEqual(re.findall(r"""<(?:link|img|script)[^>]*(?:href|src)=["']?(?:https?:)?//[^>]*>""", html), [])
            seen.add(nonce)
        self.assertEqual(len(seen), 2)

    def test_server_messages_are_translated(self):
        known = rc.ui_strings()
        for exc in (OSError("x"), KeyError("x"), urllib.error.URLError("sem rede")):
            self.assertIn(rc.friendly_error(exc)[1], known)


# ------------------------------------------------------------------ hardware de todo tipo
def random_pc(rng):
    """PC inventado: tipos, zonas e LEDs variados (inclui zona sem LED e dispositivo de 1 LED)."""
    devs = []
    for i in range(rng.randint(1, 6)):
        zones = [FakeZone(f"Z{z}", rng.choice([0, 1, 1, 3, 8, 22, 94])) for z in range(rng.randint(1, 5))]
        modes = [FakeMode("Direct", 32, 1), FakeMode("Static", 32, 1)]
        if rng.random() < 0.5:
            modes.append(FakeMode("Breathing", 1, 1, 0, 10))
        devs.append(FakeDev(f"Dev{i} ção ✨", rng.choice([0, 1, 2, 4, 5, 6, 13, 19]), zones, modes))
    return devs


class TestAnyHardware(Isolated):
    def test_plan_colors_for_random_pcs(self):
        rng = random.Random(42)
        for _ in range(300):
            devs = random_pc(rng)
            ids = [i for i in range(len(devs)) if rng.random() < 0.85]
            pal = [tuple(rng.randrange(256) for _ in range(3)) for _ in range(rng.randint(1, 6))]
            mode = rng.choice(["gradiente", "alternado", "zona"])
            ov = {str(i): {str(z): "#123456" for z in range(rng.randint(0, 3))} for i in ids if rng.random() < 0.3}
            groups = [{"ids": ids[:rng.randint(0, len(ids))], "mode": rng.choice(["mirror", "span", "separate"])}]
            plan = rc.plan_colors(devs, ids, pal, mode, rng.choice([0.0, 0.37]), ov, groups)
            for i in ids:
                n = sum(len(z.leds) for z in devs[i].zones)
                self.assertEqual(len(plan.get(i, [])), n)
                for c in plan.get(i, []):
                    self.assertTrue(all(0 <= v <= 255 for v in c))

    @unittest.skipUnless(HAS_LIB, "precisa da biblioteca openrgb-python")
    def test_apply_on_random_pcs(self):
        rng = random.Random(7)
        for _ in range(60):
            devs = random_pc(rng)
            with mock.patch.object(rc, "client", return_value=FakeClient(devs)):
                rep = rc.apply([(255, 0, 0), (0, 0, 255)], rng.randint(0, 100), rng.choice(["gradiente", "zona"]),
                               persist=False)
            self.assertTrue(all(r["ok"] for r in rep), rep)

    def test_zero_devices(self):
        with mock.patch.object(rc, "client", return_value=FakeClient([])):
            self.assertEqual(rc.plan_colors([], [], [(1, 2, 3)], "gradiente", 0, {}, []), {})
            if HAS_LIB:
                self.assertEqual(rc.apply([(1, 2, 3)], persist=False), [])


class TestEffectsMatrix(unittest.TestCase):
    """Todo efeito, com qualquer quantidade de LEDs, paleta e velocidade, devolve cores válidas."""

    def test_every_effect_every_size(self):
        ctx = {"level": 0.7, "shift": 0.2, "stars": {}, "keys": None, "dir": "centro", "shot": None, "idx": 0}
        for kind in list(rc.EFFECTS) + ["static", "desconhecido"]:
            for n in (0, 1, 2, 7, 94):
                for pal in ([(255, 0, 0)], [(255, 0, 0), (0, 0, 255)], rc.RAINBOW):
                    for speed in (1, 3, 10):
                        cols = [(10, 20, 30)] * n
                        pos = [((i + 0.5) / max(1, n), 0.5) for i in range(n)]
                        for kb in (False, True):
                            with self.subTest(kind=kind, n=n, pal=len(pal), speed=speed, kb=kb):
                                out = rc.effect_colors(kind, pal, cols, pos, kb, 2.5, speed, dict(ctx, idx=n))
                                self.assertEqual(len(out), n)
                                for c in out:
                                    self.assertEqual(len(c), 3)
                                    self.assertTrue(all(isinstance(v, int) and 0 <= v <= 255 for v in c), c)

    def test_effect_map_ignores_junk(self):
        m = rc.effect_map("nada", {"pfx": {"1": "onda", "x": 5, "2": None}, "fxdevs": "x"}, [0, 1, 2])
        self.assertEqual(m, {0: "static", 1: "onda", 2: "static"})


# ------------------------------------------------------------------ códigos de compartilhar
class TestShareCodeFuzz(unittest.TestCase):
    def test_garbage_codes_raise_value_error(self):
        import base64
        bad = ["", "x", "EASYRGB1-", "EASYRGB1-!!!!", "EASYRGB1-" + "A" * 10000, "MEURGB1-%%%",
               "EASYRGB1-" + base64.urlsafe_b64encode(b"nao e json").decode(),
               "EASYRGB1-" + base64.urlsafe_b64encode(b'{"c": []}').decode(),
               "EASYRGB1-" + base64.urlsafe_b64encode(b'[1, 2]').decode(),
               "EASYRGB1-" + base64.urlsafe_b64encode(b'{"c": ["#FF0000"], "b": "muito"}').decode()]
        for code in bad:
            with self.subTest(code=code[:30]), self.assertRaises(ValueError):
                rc.read_share_code(code)

    def test_roundtrip_with_unicode_name(self):
        code = rc.share_code({"palette": ["#FF0000", "#00FF00"], "mode": "zona", "brightness": 55, "name": "Pôr do Sol ✨",
                              "ui": {"effect": "onda", "speed": 7}})
        look = rc.read_share_code(code)
        self.assertEqual(look["colors"], ["#FF0000", "#00FF00"])
        self.assertEqual(look["brightness"], 55)


# ------------------------------------------------------------------ servidor MCP recebendo lixo
class TestMcpFuzz(unittest.TestCase):
    def setUp(self):
        import mcp_server
        self.m = mcp_server
        st = {"connected": True, "palettes": {"GTA VI": ["#F1047A", "#BB08F7"]},
              "devices": [{"id": 0, "name": "Board", "type": "MOTHERBOARD", "zones": [{"name": "A", "leds": 6}]}],
              "last": {"palette": ["#111111"], "ui": {}}, "pc": None}
        self.p = [mock.patch.object(mcp_server, "_call", side_effect=lambda path, body=None, timeout=60:
                                    st if path == "/api/state" else {"ok": True, "report": []}),
                  mock.patch.object(mcp_server, "ensure_app")]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def test_server_survives_any_line(self):
        """Uma linha estragada não pode derrubar o servidor: o programa de IA perderia o EasyRGB até reabrir."""
        half = json.dumps("\ud83d")
        lines = ["", "null", "[" * 100000, '{"id": 1, "method": "tools/call", "params": {"name": []}}', f'{{"id": 2, "method": {half}}}',
                 f'{{"id": {half}, "method": "ping"}}', '{"id": 3, "method": "tools/call", "params": {"name": "easyrgb_set_brightness"}}',
                 '{"id": 4, "method": "ping"}']
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")   # como a saída de verdade: meio emoji não passa
        self.m.serve(io.StringIO("\n".join(lines)), out)
        out.seek(0)
        ans = {str(a.get("id")): a for a in map(json.loads, out.read().splitlines())}
        self.assertEqual(ans["4"]["result"], {})
        self.assertIn("5 to 100", ans["3"]["result"]["content"][0]["text"])

    def test_tools_never_crash(self):
        weird = [None, {}, {"colors": "x"}, {"colors": [1, 2]}, {"preset": 5}, {"brightness": "x"}, {"percent": "abc"},
                 {"on": "talvez"}, {"peripheral_effects": "onda"}, {"effect": ["x"]}, {"speed": -5}]
        for tool in [t["name"] for t in self.m.TOOLS]:
            for args in weird:
                with self.subTest(tool=tool, args=args):
                    r = self.m.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                       "params": {"name": tool, "arguments": args}})
                    self.assertIn("result", r)   # erro vira resposta para a IA, não queda do servidor
                    self.assertIn("content", r["result"])

    def test_protocol_garbage(self):
        for msg in ({}, {"id": 1}, {"id": 1, "method": None}, {"id": 1, "method": "tools/call"},
                    {"id": 1, "method": "tools/call", "params": "x"}, {"id": "abc", "method": "ping"}):
            with self.subTest(msg=msg):
                r = self.m.handle(msg)
                self.assertTrue(r is None or "result" in r or "error" in r)


# ------------------------------------------------------------------ instalador e scripts
class TestInstallScripts(unittest.TestCase):
    def test_powershell_scripts_parse(self):
        ps1 = sorted(ROOT.glob("*.ps1"))
        self.assertTrue(ps1)
        if not shutil.which("powershell"):
            self.skipTest("sem PowerShell")
        for f in ps1:
            cmd = ("$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile("
                   f"'{f}',[ref]$null,[ref]$e); $e.Count")
            out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), text=True,
                                 timeout=60).stdout.strip()
            with self.subTest(script=f.name):
                self.assertEqual(out, "0")

    def test_batch_file_uses_windows_line_endings(self):
        raw = (ROOT / "EasyRGB.bat").read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))   # cmd.exe se perde com LF sozinho

    def test_inno_setup_references_existing_files(self):
        iss = ROOT / "installer" / "EasyRGB.iss"
        if not iss.exists():
            self.skipTest("sem instalador")
        import re
        text = iss.read_text(encoding="utf-8", errors="ignore")
        for src in re.findall(r'Source:\s*"([^"]+)"', text):
            if "{" in src or "dist" in src.lower():
                continue   # gerados no build
            with self.subTest(src=src):
                self.assertTrue((iss.parent / src).exists() or (ROOT / src).exists(), src)

    def test_build_script_compiles(self):
        for f in (ROOT / "tools").glob("*.py"):
            with self.subTest(f=f.name):
                compile(f.read_text(encoding="utf-8"), str(f), "exec")

    def test_prompts_match_everywhere(self):
        """O prompt de configuração do README é o mesmo do START-HERE, que tem também a versão em português."""
        start = (ROOT / "START-HERE.txt").read_text(encoding="utf-8")
        prompt = re.search(r"Set up EasyRGB on my PC[^`\n]*", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIsNotNone(prompt, "o prompt saiu do README")
        self.assertIn(prompt[0].strip(), start)
        self.assertIn("Configure o EasyRGB no meu PC", start)


# ------------------------------------------------------------------ código: sem erro bobo
class TestCodeHygiene(unittest.TestCase):
    def test_python_compiles_without_warnings(self):
        import warnings
        for f in list(APP.glob("*.py")) + list((ROOT / "tests").glob("*.py")) + list((ROOT / "tools").glob("*.py")):
            with self.subTest(f=f.name), warnings.catch_warnings():
                warnings.simplefilter("error")   # ex.: "\W" num texto vira erro no Python novo
                compile(f.read_text(encoding="utf-8"), str(f), "exec")

    def test_no_command_flashes_a_window(self):
        """Toda janela de comando que o app abre fica escondida: uma janela piscando tira o foco do jogo."""
        import ast
        for f in list(APP.glob("*.py")) + list((ROOT / "tests").glob("*.py")):
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and                         n.func.attr in ("run", "Popen", "call", "check_output") and                         getattr(n.func.value, "id", "") == "subprocess":
                    if any(k.arg == "creationflags" for k in n.keywords):
                        continue
                    first = n.args[0] if n.args else None
                    cmd = ast.unparse(first) if first is not None else ""
                    if "Edge" in cmd or "edge" in cmd:
                        continue   # a janela do app é para aparecer
                    with self.subTest(file=f.name, line=n.lineno):
                        self.fail(f"subprocess sem creationflags (pode piscar janela): {cmd[:60]}")

    def test_no_function_is_defined_twice(self):
        """A segunda apaga a primeira em silêncio: foi assim que o app passou a confundir OpenRGB aberto com pronto."""
        import ast
        for f in list(APP.glob("*.py")) + list((ROOT / "tests").glob("*.py")):
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for scope in [tree] + [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
                names = [n.name for n in scope.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
                with self.subTest(file=f.name, scope=getattr(scope, "name", None)):
                    self.assertEqual([n for n in names if names.count(n) > 1], [])

    def test_javascript_parses(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("sem Node.js")
        import re
        html = (APP / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
        self.assertTrue(scripts)
        tmp = Path(tempfile.mkdtemp())
        try:
            for i, s in enumerate(scripts):
                f = tmp / f"s{i}.js"
                f.write_text(s, encoding="utf-8")
                r = subprocess.run([node, "--check", str(f)], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), text=True, timeout=60)
                with self.subTest(script=i):
                    self.assertEqual(r.returncode, 0, r.stderr[-800:])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_json_resources_are_valid(self):
        for f in [APP / "palettes.json"] + list((APP / "lang").glob("*.json") if (APP / "lang").exists() else []):
            with self.subTest(f=f.name):
                data = json.loads(f.read_text(encoding="utf-8"))
                self.assertIsInstance(data, dict)
        for name, cols in json.loads((APP / "palettes.json").read_text(encoding="utf-8")).items():
            with self.subTest(preset=name):
                self.assertTrue(cols)
                self.assertEqual(len(rc.parse_colors(cols)), len(cols))


# ------------------------------------------------------------------ segurança
class TestSecurity(ApiServer):
    """Um site aberto no navegador não pode mandar comandos para o EasyRGB (CSRF / DNS rebinding)."""

    def req(self, path, body=None, headers=None):
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers=h, method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_lights_button_turns_off_and_on(self):
        """O menu, o atalho e a bandeja usam o mesmo registro: apagou de um jeito, acende de qualquer outro."""
        (self.tmp / "last_state.json").write_text(json.dumps({"palette": ["#FF0000"], "brightness": 100,
                                                              "mode": "gradiente", "devices": [0], "ui": {}}))
        off = lambda: json.load(urllib.request.urlopen(self.base + "/api/claude", timeout=15))["off"]
        self.req("/api/quick", {"action": "toggle"})
        self.assertTrue(off())
        self.req("/api/quick", {"action": "toggle"})
        self.assertFalse(off())
        self.req("/api/off", {})
        self.assertTrue(off())
        self.req("/api/quick", {"action": "toggle"})
        self.assertFalse(off())

    def test_listens_only_on_this_pc(self):
        src = (APP / "rgb_controller.py").read_text(encoding="utf-8")
        self.assertIn('Server(("127.0.0.1", UI_PORT)', src)
        self.assertNotIn('"0.0.0.0"', src)

    def test_websites_are_blocked(self):
        port = self.srv.server_address[1]
        evil = [{"Origin": "http://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"},
                {"Host": f"evil.example:{port}"}, {"Host": "127.0.0.1"}, {"Origin": f"http://127.0.0.1:{port + 1}"}]
        for h in evil:
            with self.subTest(headers=h):
                self.assertEqual(self.req("/api/state", headers=h), 403)
                self.assertEqual(self.req("/", headers=h) if "Host" in h else 403, 403)
                self.assertEqual(self.req("/api/apply", {"colors": ["#FF0000"]}, h), 403)

    def test_destructive_actions_cannot_come_from_a_site(self):
        with mock.patch.object(rc, "undo_everything") as undo, mock.patch.object(rc, "install_update") as upd:
            self.assertEqual(self.req("/api/undo", {"confirm": "DESFAZER", "delete_data": True},
                                      {"Origin": "https://evil.example"}), 403)
            self.assertEqual(self.req("/api/update", {}, {"Origin": "https://evil.example"}), 403)
            undo.assert_not_called()
            upd.assert_not_called()

    def test_form_posts_are_refused(self):
        """Um <form> de outro site só manda text/plain ou form-urlencoded: o EasyRGB exige JSON."""
        for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
            with self.subTest(ctype=ctype):
                self.assertEqual(self.req("/api/off", {}, {"Content-Type": ctype}), 415)

    def test_the_app_itself_still_works(self):
        port = self.srv.server_address[1]
        for h in ({}, {"Origin": f"http://127.0.0.1:{port}"}, {"Origin": f"http://localhost:{port}",
                                                               "Host": f"localhost:{port}"},
                  {"Sec-Fetch-Site": "same-origin"}):
            with self.subTest(headers=h):
                self.assertEqual(self.req("/api/state", headers=h), 200)
                self.assertEqual(self.req("/api/preview", {"colors": ["#FF0000"]}, h), 200)

    def test_huge_or_negative_content_length(self):
        import http.client
        port = self.srv.server_address[1]
        for cl in ("-5", "abc", "99999999999"):
            with self.subTest(cl=cl):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                c.putrequest("POST", "/api/apply")
                c.putheader("Content-Type", "application/json")
                c.putheader("Content-Length", cl)
                c.endheaders()
                c.send(b"{}")
                try:
                    self.assertIn(c.getresponse().status, (200, 400, 500))
                except (ConnectionError, http.client.HTTPException, TimeoutError):
                    pass   # o servidor pode recusar a conexão; o importante é continuar de pé
                c.close()
        self.alive()


class TestAiKeepsSettings(ApiServer):
    """A ferramenta da IA promete manter o que não foi citado: do visual salvo, só muda o que foi pedido."""

    def setUp(self):
        super().setUp()
        import mcp_server
        self.ai = mcp_server
        p = mock.patch.object(mcp_server, "BASE", self.base)
        p.start()
        self.addCleanup(p.stop)
        self.look = {"palette": ["#112233", "#445566"], "brightness": 80, "mode": "zona", "devices": [0, 1, 3],
                     "overrides": {"3": {"L5": "#FFFFFF"}}, "groups": [{"ids": [1, 2], "mode": "span"}],
                     "hw": {"1": {"mode": "Chase", "speed": 70}},
                     "ui": {"links": {"DRAM": "span"}, "effect": "static", "speed": 7, "dir": "cima", "music": "piscar",
                            "preset": "Fire", "pfx": {"3": "onda"}, "pbri": {"3": 40}, "pspd": {"3": 9}},
                     "layout": rc.layout_of(self.devs)}

    def after(self, **args):
        """O visual salvo depois do pedido da IA."""
        rc._save(rc.STATE_FILE, json.dumps(self.look))
        self.answer = self.ai.tool_apply(args)
        return json.loads(rc.STATE_FILE.read_text(encoding="utf-8"))

    def test_each_request_changes_only_itself(self):
        for args, change in (({"brightness": 60}, {"brightness": 60}), ({"mode": "alternado"}, {"mode": "alternado"}),
                             ({"effect": "respirar"}, {"ui": {**self.look["ui"], "effect": "respirar"}}),
                             ({"speed": 2}, {"ui": {**self.look["ui"], "speed": 2}}),
                             ({"direction": "baixo"}, {"ui": {**self.look["ui"], "dir": "baixo"}}),
                             ({"peripheral_effects": {"placa": "ciclo"}},
                              {"ui": {**self.look["ui"], "pfx": {"3": "onda", "0": "ciclo"}}}),
                             ({"colors": ["#FF0000"]}, {"palette": ["#FF0000"], "ui": {**self.look["ui"], "preset": None}})):
            with self.subTest(args=args):
                self.assertEqual(self.after(**args), {**self.look, **change})

    def test_preset_by_name_and_answer_to_the_ai(self):
        name, colors = next(iter(rc.load_palettes().items()))
        saved = self.after(preset=name.upper(), brightness=30)
        self.assertEqual((saved["palette"], saved["brightness"], saved["ui"]["preset"]), (colors, 30, name))
        self.assertEqual((self.answer["applied"], self.answer["colors"], self.answer["effect"]), (name, colors, "static"))
        self.assertEqual(rc.load_claude()["active"]["name"], name)   # a tela aberta percebe e se atualiza

    def test_bad_requests_change_nothing(self):
        for args in ({"effect": "explodir"}, {"preset": "não existe"}):
            with self.subTest(args=args), self.assertRaises(RuntimeError):
                self.after(**args)
            self.assertEqual(json.loads(rc.STATE_FILE.read_text(encoding="utf-8")), self.look)

    def test_first_look_needs_colors(self):
        with self.assertRaises(RuntimeError):
            self.ai.tool_apply({"brightness": 50})
        self.ai.tool_apply({"colors": ["#FF0000"]})
        self.assertEqual(rc.load_state()["palette"], ["#FF0000"])


class TestErrorMessages(ApiServer):
    """Erro vira mensagem que a pessoa entende; o detalhe técnico fica só no log."""

    def test_friendly_messages(self):
        self.assertEqual(rc.friendly_error(ValueError("Dê um nome ao preset")), (400, "Dê um nome ao preset"))
        code, msg = rc.friendly_error(ConnectionResetError())
        self.assertEqual(code, 503)
        self.assertIn("OpenRGB", msg)
        code, msg = rc.friendly_error(KeyError("x"))
        self.assertEqual(code, 500)
        self.assertNotIn("KeyError", msg)

    def test_unexpected_error_is_logged_not_shown(self):
        with mock.patch.object(rc, "apply", side_effect=KeyError("detalhe interno")):
            code, data = self.raw("/api/apply", json.dumps({"colors": ["#FF0000"]}).encode())
        out = json.loads(data)
        self.assertEqual(code, 500)
        self.assertNotIn("detalhe interno", out["error"])
        log = (self.tmp / "easyrgb.log").read_text(encoding="utf-8")
        self.assertIn("detalhe interno", log)
        self.assertIn("POST /api/apply", log)

    def test_odd_numbers_are_accepted(self):
        for bri in ("80", 80.6, "abc", None, -10, 999):
            with self.subTest(bri=bri):
                code, _ = self.raw("/api/preview", json.dumps({"colors": ["#FF0000"], "brightness": bri}).encode())
                self.assertEqual(code, 200)

    def test_openrgb_down_gives_a_clear_message(self):
        with mock.patch.object(rc, "client", side_effect=ConnectionRefusedError()):
            code, data = self.raw("/api/apply", json.dumps({"colors": ["#FF0000"]}).encode())
        self.assertEqual(code, 503)
        self.assertIn("Procurar de novo", json.loads(data)["error"])


class TestUpdateSafety(Isolated):
    def test_only_downloads_from_the_official_repo(self):
        info = {"available": True, "can_install": True, "latest": "9.9.9",
                "url": "https://evil.example/EasyRGB-windows.zip"}
        with mock.patch.object(rc, "check_update", return_value=info), mock.patch.object(rc, "FROZEN", True), \
             mock.patch("urllib.request.urlopen") as net:
            with self.assertRaises(RuntimeError):
                rc.install_update()
            net.assert_not_called()

    def test_zip_cannot_write_outside_its_folder(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../../fora.txt", "x")
            z.writestr("EasyRGB/EasyRGB.exe", "x")
        info = {"available": True, "can_install": True, "latest": "9.9.9",
                "url": f"https://github.com/{rc.REPO}/releases/download/v9.9.9/EasyRGB-windows.zip"}
        with mock.patch.object(rc, "check_update", return_value=info), mock.patch.object(rc, "FROZEN", True), \
             mock.patch.object(rc, "ROOT", self.tmp), \
             mock.patch("urllib.request.urlopen", return_value=FakeDownload(buf.getvalue())), \
             mock.patch.object(updater, "_run_after_exit") as run:
            with self.assertRaises(RuntimeError):
                rc.install_update()
            run.assert_not_called()


class FakeDownload:
    """Resposta de download falsa (o conteúdo de um zip)."""
    def __init__(self, data, length=None):
        import io
        self.b, self.length = io.BytesIO(data), length or len(data)

    def read(self, *a):
        return self.b.read(*a)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestSourceUpdate(Isolated):
    """Quem roda pelo código (zip do GitHub ou pasta clonada) também atualiza sozinho, sem perder os dados."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "EasyRGB"
        (self.root / "app").mkdir(parents=True)
        (self.root / "app" / "rgb_controller.py").write_text("velho", encoding="utf-8")
        (self.root / "app" / "pc.json").write_text('{"meu": "perfil"}', encoding="utf-8")
        self.info = {"available": True, "can_install": True, "latest": "9.9.9", "tag": "v9.9.9"}
        self.p2 = [mock.patch.object(rc, "ROOT", self.root), mock.patch.object(rc, "FROZEN", False),
                   mock.patch.object(rc, "check_update", return_value=self.info),
                   mock.patch.object(updater, "_run_after_exit")]
        for x in self.p2:
            x.start()

    def tearDown(self):
        for x in self.p2:
            x.stop()
        super().tearDown()

    def zip_of(self, files):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, text in files.items():
                z.writestr(name, text)
        return buf.getvalue()

    def test_zip_update_replaces_code_and_keeps_data(self):
        data = self.zip_of({"EasyRGB-9.9.9/app/rgb_controller.py": "novo", "EasyRGB-9.9.9/README.md": "leia"})
        with mock.patch("urllib.request.urlopen", return_value=FakeDownload(data)) as net:
            out = rc.install_update()
        self.assertTrue(out["ok"])
        self.assertIn(f"github.com/{rc.REPO}/archive/refs/tags/v9.9.9.zip", net.call_args[0][0].full_url)
        self.assertEqual((self.root / "app" / "rgb_controller.py").read_text(encoding="utf-8"), "novo")
        self.assertEqual((self.root / "README.md").read_text(encoding="utf-8"), "leia")
        self.assertEqual(json.loads((self.root / "app" / "pc.json").read_text(encoding="utf-8")), {"meu": "perfil"})
        updater._run_after_exit.assert_called_once()   # fecha e abre de novo com o código novo

    def test_zip_update_rejects_tricks(self):
        bad = self.zip_of({"../../fora.txt": "x", "EasyRGB-9.9.9/app/rgb_controller.py": "novo"})
        with mock.patch("urllib.request.urlopen", return_value=FakeDownload(bad)), self.assertRaises(RuntimeError):
            rc.install_update()
        self.assertEqual((self.root / "app" / "rgb_controller.py").read_text(encoding="utf-8"), "velho")
        self.info["tag"] = "v1; rm -rf /"
        with mock.patch("urllib.request.urlopen") as net, self.assertRaises(RuntimeError):
            rc.install_update()
        net.assert_not_called()

    def test_git_folder_uses_git_pull(self):
        (self.root / ".git").mkdir()
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd[3:])
            return subprocess.CompletedProcess(cmd, 0, stdout="main" if "rev-parse" in cmd else "", stderr="")
        with mock.patch("shutil.which", return_value="git"), \
             mock.patch.object(rc.subprocess, "run", side_effect=fake_run):
            self.assertTrue(rc.install_update()["ok"])
        self.assertIn(["pull", "--ff-only", "origin", "main"], calls)

    def test_git_folder_with_local_changes_is_not_touched(self):
        (self.root / ".git").mkdir()

        def fake_run(cmd, **kw):
            out = " M app/index.html" if "status" in cmd else ""
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
        with mock.patch("shutil.which", return_value="git"), \
             mock.patch.object(rc.subprocess, "run", side_effect=fake_run) as run, self.assertRaises(RuntimeError):
            rc.install_update()
        self.assertFalse(any("pull" in c[0][0] for c in run.call_args_list))
        updater._run_after_exit.assert_not_called()


class TestVendorKeepalive(Isolated):
    """O G HUB volta ao perfil dele depois de ficar ocioso: o EasyRGB repinta o teclado quando a pessoa volta."""

    def setUp(self):
        super().setUp()
        kb = FakeDev("PRO Gaming Keyboard", 5, [FakeZone("Keyboard", 2)], [FakeMode("Direct", 32, 1)])
        kb.leds = [type("L", (), {"name": "Key: A"})(), type("L", (), {"name": "Key: S"})()]
        kb.metadata = type("M", (), {"vendor": "Logitech"})()
        self.devs = fake_pc()[:1] + [kb]
        (self.tmp / "last_state.json").write_text(json.dumps({
            "palette": ["#F1047A", "#0B32F4"], "brightness": 100, "mode": "gradiente", "devices": None,
            "overrides": {}, "groups": [], "hw": {}, "ui": {"effect": "static", "pfx": {}}}), encoding="utf-8")
        self.applied = []
        self.p3 = [mock.patch.object(rc, "client", return_value=FakeClient(self.devs)),
                   mock.patch.object(rc, "vendor_route", side_effect=lambda d: object() if d is kb else None),
                   mock.patch.object(rc, "apply", side_effect=lambda *a, **k: self.applied.append((a, k)) or [])]
        for x in self.p3:
            x.start()
        rc._lights.update(off=False, preview=0.0, keep=0.0, idle=False)
        rc._auto["game"] = None
        rc._effect["on"] = False

    def tearDown(self):
        for x in self.p3:
            x.stop()
        rc._lights.update(off=False, preview=0.0, keep=0.0, idle=False)
        super().tearDown()

    def run_at(self, t, idle=0):
        with mock.patch.object(rc, "idle_seconds", return_value=idle):
            return rc.vendor_keepalive(now=t)

    def test_repaints_only_the_vendor_device_every_10s(self):
        self.assertTrue(self.run_at(1000))
        self.assertEqual(self.applied[-1][0][3], [1])   # só o teclado do G HUB, não a placa
        self.assertFalse(self.applied[-1][1]["persist"])
        self.assertFalse(self.run_at(1005))
        self.assertTrue(self.run_at(1011))

    def test_forced_repaint_skips_the_10s_wait(self):
        self.assertTrue(self.run_at(1000))
        with mock.patch.object(rc, "idle_seconds", return_value=0):
            self.assertTrue(rc.vendor_keepalive(now=1002, force=True))   # o G HUB pode ter reassumido agora

    def test_respects_idle_and_repaints_on_return(self):
        self.assertTrue(self.run_at(1000))
        self.assertFalse(self.run_at(1011, idle=300))   # ocioso: o G HUB pode apagar
        self.assertTrue(self.run_at(1012, idle=0))      # voltou: repinta na hora

    def test_never_fights_the_person(self):
        rc._lights.update(off=False, preview=995.0)
        self.assertFalse(self.run_at(1000))             # pré-visualizando na tela
        rc._lights["preview"] = 0.0
        rc._effect["on"] = True
        (self.tmp / "last_state.json").write_text(json.dumps({
            "palette": ["#F1047A"], "ui": {"effect": "static", "pfx": {"1": "onda"}}}), encoding="utf-8")
        self.assertFalse(self.run_at(1000))             # o efeito já está pintando o teclado
        self.assertEqual(self.applied, [])

    def test_lights_off_stay_off(self):
        """Apagou as luzes e o G HUB reacendeu o teclado com o perfil dele: apaga de novo, nunca acende o visual."""
        rc._lights["off"] = True
        with mock.patch.object(rc, "vendor_off", return_value=True) as off:
            self.assertTrue(self.run_at(1000))
            rc.restore_look()
        self.assertEqual(off.call_count, 2)
        self.assertEqual(self.applied, [])
        self.assertTrue(rc._lights["off"])

    def test_game_mode_keeps_the_game_palette(self):
        rc._auto["game"] = {"process": "cs2.exe", "look": {"palette": ["#FF0000"], "overrides": {}, "hw": {}}}
        try:
            self.assertTrue(self.run_at(1000))
            self.assertEqual(self.applied[-1][0][0], [(255, 0, 0)])   # paleta do jogo, não a salva
            with mock.patch.object(rc, "apply_saved") as saved:
                rc.restore_look()                                       # G HUB reabriu durante o jogo
            self.assertEqual(saved.call_args[1]["palette"], ["#FF0000"])
        finally:
            rc._auto["game"] = None

    def test_restore_outside_game_uses_saved_look(self):
        with mock.patch.object(rc, "apply_saved") as saved:
            self.assertTrue(rc.restore_look())
        saved.assert_called_once_with()

    def test_turning_off_blocks_until_turned_on(self):
        with mock.patch.object(rc, "start_effect"):
            rc._lights["off"] = True
            rc.apply_saved()
        self.assertFalse(rc._lights["off"])


class TestDeviceLayout(Isolated):
    """Os efeitos são salvos pelo número do aparelho, mas a lista muda: ao ligar o PC o OpenRGB acha o teclado
    uns 15 s depois, e um teclado que reconecta no USB volta no fim. A onda do teclado nunca pode cair em outro
    aparelho (foi o que deixou o teclado "uma cor por vez" e depois parado no azul)."""

    BOARD, RAM, KB = "asrock x570", "ene dram", "pro gaming keyboard logitech"

    def state(self, **kw):
        s = {"palette": ["#F1047A", "#BB08F7", "#0B32F4"], "brightness": 100, "mode": "gradiente", "devices": None,
             "overrides": {"3": {"0": "#FFFFFF"}}, "groups": [{"ids": [1, 2], "mode": "mirror"}], "hw": {},
             "ui": {"effect": "static", "pfx": {"3": "onda"}, "pspd": {"3": 4}, "pbri": {"3": 60}},
             "layout": [self.BOARD, self.RAM, self.RAM, self.KB]}
        s.update(kw)
        (self.tmp / "last_state.json").write_text(json.dumps(s), encoding="utf-8")
        return s

    def test_keyboard_not_found_yet_gets_nothing(self):
        L = rc.remap_state(self.state(), [self.BOARD, self.RAM, self.RAM, "virtual:logitech (g hub)"])
        self.assertEqual(L["ui"]["pfx"], {})              # a onda não vai para o "todas as luzes Logitech"
        self.assertEqual(L["overrides"], {})
        self.assertEqual(L["groups"], [{"ids": [1, 2], "mode": "mirror"}])

    def test_reordered_list_follows_each_device(self):
        L = rc.remap_state(self.state(), [self.KB, self.BOARD, self.RAM, self.RAM])
        self.assertEqual(L["ui"]["pfx"], {"0": "onda"})
        self.assertEqual(L["ui"]["pspd"], {"0": 4})
        self.assertEqual(L["ui"]["pbri"], {"0": 60})
        self.assertEqual(L["overrides"], {"0": {"0": "#FFFFFF"}})
        self.assertEqual(L["groups"][0]["ids"], [2, 3])
        L = rc.remap_state(self.state(devices=[0, 3]), [self.KB, self.BOARD, self.RAM, self.RAM])
        self.assertEqual(L["devices"], [1, 0])

    def test_same_list_and_old_state_untouched(self):
        s = self.state()
        self.assertIs(rc.remap_state(s, list(s["layout"])), s)
        old = dict(s)
        old.pop("layout")
        self.assertIs(rc.remap_state(old, [self.KB]), old)   # estado de antes desta versão: como era

    @unittest.skipUnless(HAS_LIB, "precisa da biblioteca openrgb-python")
    def test_saving_records_the_layout(self):
        with mock.patch.object(rc, "client", return_value=FakeClient(fake_pc())), \
                mock.patch.dict(os.environ, {"EASYRGB_NO_VENDORS": "1"}):
            rc.apply(rc.parse_colors(["#FF0000"]), 100, persist=True)
        lay = json.loads((self.tmp / "last_state.json").read_text(encoding="utf-8"))["layout"]
        self.assertEqual(len(lay), 4)
        self.assertEqual(lay[1], lay[2])
        self.assertEqual(rc.saved_layout(), lay)

    def test_no_all_logitech_device_while_the_keyboard_is_still_loading(self):
        import vendors
        from test_core import FakeBridge
        self.state()
        devs = fake_pc()[:3]   # o OpenRGB ainda não achou o teclado
        with mock.patch.dict(os.environ, {"EASYRGB_NO_VENDORS": ""}), \
                mock.patch.object(vendors, "BRIDGES", [FakeBridge()]):
            rc._vend.update(t=0.0, devs=[], keys=[], sig=None)
            self.assertEqual(rc.vendor_devices(devs), [])
            (self.tmp / "last_state.json").unlink()
            rc._layout_mem.update(saved=None)
            rc._vend.update(t=0.0, devs=[], keys=[], sig=None)
            self.assertEqual(len(rc.vendor_devices(devs)), 1)   # sem layout salvo: o comportamento de antes
            rc._vend.update(t=0.0, devs=[], keys=[], sig=None)

    @unittest.skipUnless(HAS_LIB, "precisa da biblioteca openrgb-python")
    def test_nicknames_follow_each_device(self):
        """O apelido foi salvo com o número daquele dia: sem o teclado, ou com ele em outro lugar, continua certo."""
        pc = fake_pc()
        nick = {"0": "Placa", "1": "Memória A", "2": "Memória B", "3": "Meu teclado"}
        with mock.patch.object(rc, "client", return_value=FakeClient(pc)), mock.patch.dict(os.environ, {"EASYRGB_NO_VENDORS": "1"}):
            rc.save_pc({"nicknames": nick})
        for devs, want in ((pc, nick), (pc[:3], {k: nick[k] for k in "012"}), (pc[1:], {"0": "Memória A", "1": "Memória B", "2": "Meu teclado"}),
                           (pc[3:] + pc[:3], {"0": "Meu teclado", "1": "Placa", "2": "Memória A", "3": "Memória B"})):
            with self.subTest(n=[d.name for d in devs]):
                self.assertEqual(rc.nicknames(devs), want)
        self.assertEqual(rc._match_devices("meu teclado", pc), [3])      # a IA vê o apelido e pede por ele
        self.assertEqual(rc._match_devices("memória b", pc), [2])
        self.assertEqual(rc._match_devices("teclado", pc), [3])
        self.assertEqual(rc._match_devices("ram", pc), [1, 2])

    @unittest.skipUnless(HAS_LIB, "precisa da biblioteca openrgb-python")
    def test_old_profile_learns_the_layout(self):
        pc = fake_pc()
        self.state(layout=rc.layout_of(pc))
        self.write("pc.json", json.dumps({"nicknames": {"3": "Meu teclado"}, "vendors": {"logitech": {"enabled": True}}}))
        self.tick(pc[3:] + pc[:3])
        self.tick(pc[3:] + pc[:3])
        saved = json.loads((self.tmp / "pc.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"nicknames": {"3": "Meu teclado"}, "vendors": {"logitech": {"enabled": True}}, "layout": rc.layout_of(pc)})
        self.assertEqual(rc.nicknames(pc[3:] + pc[:3]), {"0": "Meu teclado"})

    def tick(self, devs, uptime=1000):
        c = FakeClient(devs)
        c.comms = mock.MagicMock()
        with mock.patch.object(rc, "client", return_value=c), mock.patch.object(rc, "openrgb_running", return_value=True), \
                mock.patch.dict(os.environ, {"EASYRGB_NO_VENDORS": "1"}), \
                mock.patch.object(rc.vendors, "uptime", return_value=uptime), \
                mock.patch.object(rc, "restore_look") as again:
            changed = rc.layout_tick()
        c.comms.requestDeviceNum.assert_called_once()        # pede ao OpenRGB a lista de agora
        return changed, again.call_count

    def test_repaints_when_the_keyboard_shows_up(self):
        self.state()
        pc = fake_pc()
        rc._layout_mem["applied"] = rc.layout_of(pc[:3])     # pintado no boot, antes do teclado aparecer
        self.assertEqual(self.tick(pc), (True, 1))
        self.assertEqual(self.tick(pc), (False, 0))          # uma vez só
        self.assertEqual(self.tick(pc[:3]), (True, 1))       # teclado sumiu (USB) ...
        self.assertEqual(self.tick(pc), (True, 1))           # ... e voltou

    def test_waits_while_openrgb_rereads_the_list(self):
        self.state()
        pc = fake_pc()
        rc._layout_mem["applied"] = rc.layout_of(pc[:3])
        self.assertEqual(self.tick(pc[:3] + [None]), (False, 0))

    def test_old_saved_state_learns_the_layout(self):
        s = self.state()
        s.pop("layout")
        (self.tmp / "last_state.json").write_text(json.dumps(s), encoding="utf-8")
        pc = fake_pc()
        self.tick(pc)                                    # 1ª vez: ainda pode estar carregando
        self.tick(pc, uptime=30)                         # logo depois de ligar o PC: espera
        self.assertNotIn("layout", json.loads((self.tmp / "last_state.json").read_text(encoding="utf-8")))
        self.tick(pc)                                    # mesma lista de novo, PC ligado há tempo: guarda
        saved = json.loads((self.tmp / "last_state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["layout"], rc.layout_of(pc))
        self.assertEqual(saved["ui"]["pfx"], {"3": "onda"})   # o resto do visual intacto


class TestDiagnosticLog(Isolated):
    """app/diag.log: o diário que diz a causa exata de um problema nas luzes depois de reiniciar o PC."""

    def setUp(self):
        super().setUp()
        self.env = mock.patch.dict(os.environ, {"EASYRGB_DIAG": "1"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        rc._fx_stats.clear()
        super().tearDown()

    def lines(self):
        p = self.tmp / "diag.log"
        return [ln.split(" ", 4) for ln in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def test_one_line_per_event_with_time_and_uptime(self):
        rc.diag("devices", now=["asrock", "pro gaming keyboard logitech"])
        (day, hour, up, event, info) = self.lines()[-1]
        self.assertRegex(f"{day} {hour}", r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        self.assertRegex(up, r"^up=\d+s$")
        self.assertEqual(event, "devices")
        self.assertEqual(json.loads(info)["now"][1], "pro gaming keyboard logitech")

    def test_rotates_and_never_breaks_the_app(self):
        with mock.patch.object(rc, "DIAG_MAX", 200):
            for i in range(20):
                rc.diag("x", i=i, pad="a" * 30)
        self.assertTrue((self.tmp / "diag.old.log").exists())
        self.assertLess((self.tmp / "diag.log").stat().st_size, 400)
        with mock.patch("builtins.open", side_effect=PermissionError("travado")):
            rc.diag("y")   # disco cheio / arquivo travado: segue a vida

    def test_heartbeat_reports_paint_stats_once_a_minute(self):
        dev = type("D", (), {"name": "PRO Gaming Keyboard"})()
        for _ in range(3):
            rc._stat(3, dev, "sent", [(255, 0, 0)])
        rc._stat(3, dev, "skipped")
        rc._stat(3, dev, "errors", err="RuntimeError('x')")
        rc._beat["t"] = 0.0
        self.assertTrue(rc.heartbeat(now=10_000))
        self.assertFalse(rc.heartbeat(now=10_030))           # 1 por minuto
        beat = [json.loads(x[4]) for x in self.lines() if x[3] == "heartbeat"][-1]
        kb = beat["paint"]["3"]
        self.assertEqual((kb["sent"], kb["skipped"], kb["errors"]), (3, 1, 1))
        self.assertEqual(kb["last"], ["#FF0000"])
        self.assertIn("effect_alive", beat)
        self.assertEqual([x[3] for x in self.lines()].count("paint-error"), 1)   # o erro novo, na hora
        self.assertEqual(rc._fx_stats, {})                    # o próximo resumo começa do zero

    def test_ghub_events_reach_the_diary(self):
        import vendors
        b = vendors.LogitechBridge()
        b.ok, b.checked = False, 0.0
        with mock.patch.object(vendors, "_pid", return_value=55), \
                mock.patch.object(vendors, "_started_at", return_value=vendors.time.time() - 1):
            b.restarted()
        self.assertIn("ghub-process", [x[3] for x in self.lines()])

    @unittest.skipUnless(HAS_LIB, "precisa da biblioteca openrgb-python")
    def test_effect_start_names_the_device_that_animates(self):
        (self.tmp / "last_state.json").write_text("{}", encoding="utf-8")
        with mock.patch.object(rc, "client", return_value=FakeClient(fake_pc())), \
                mock.patch.dict(os.environ, {"EASYRGB_NO_VENDORS": "1"}):
            rc.start_effect(rc.parse_colors(["#FF0000", "#0000FF"]), 100, "gradiente", None, 3,
                            kind="static", opts={"pfx": {"3": "onda"}})
            for _ in range(50):
                if "effect-start" in [x[3] for x in self.lines()]:
                    break
                rc.time.sleep(0.05)
            rc.stop_effect()
        start = [json.loads(x[4]) for x in self.lines() if x[3] == "effect-start"][-1]
        self.assertEqual(start["animated"], {"3": "onda -> PRO Gaming Keyboard"})
        self.assertIn("paint-full", [x[3] for x in self.lines()])


class TestPortInUse(Isolated):
    """A porta da tela já ocupada: só a de outro EasyRGB é aberta; se for de outro programa, a pessoa é avisada."""

    def test_only_another_easyrgb_is_opened(self):
        class Other(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"5")

            def log_message(self, *a):
                pass
        for who, argv, opened, warned in ((rc.Handler, [], 1, 0), (Other, [], 0, 1), (Other, ["--background"], 0, 0), (None, [], 0, 1)):
            srv = rc.Server(("127.0.0.1", 0), who or Other)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            port = srv.server_address[1]
            if not who:   # ninguém atende: o próprio Windows reservou a porta
                srv.shutdown()
                srv.server_close()
            with self.subTest(who=who, argv=argv), mock.patch.object(rc, "UI_PORT", port), mock.patch.object(sys, "argv", ["x", *argv]), \
                    mock.patch.object(rc, "open_ui") as page, mock.patch.object(rc, "_alert", create=True) as alert, \
                    mock.patch.object(rc, "_install_error_logging"), mock.patch.object(rc, "start_auto_engine", side_effect=AssertionError("abriu")), \
                    mock.patch.object(rc, "Server", side_effect=PermissionError):
                rc.serve()
                self.assertEqual((page.call_count, alert.call_count), (opened, warned))
            if who:
                srv.shutdown()
                srv.server_close()


class TestOpenRGBConnection(unittest.TestCase):
    """OpenRGB aberto não é OpenRGB pronto: ele leva segundos para responder e, aberto à mão, pode nem ter o servidor
    ligado. O programa e a porta são simulados: o OpenRGB de verdade não é tocado."""

    def setUp(self):
        self.open = self.ready = False   # o programa existe / o servidor responde
        self.launched = self.waits = 0
        self.ready_at = None             # passa a responder depois de tantas esperas
        sock = mock.Mock()
        sock.connect.side_effect = self.connect
        for p in (mock.patch("socket.socket", return_value=sock), mock.patch.object(rc.subprocess, "run", self.command),
                  mock.patch.object(rc.time, "sleep", self.sleep), mock.patch.object(rc, "_client", None),
                  mock.patch.object(rc, "OPENRGB_EXE", Path(sys.executable))):
            p.start()
            self.addCleanup(p.stop)

    def connect(self, address):
        if not self.ready:
            raise ConnectionRefusedError

    def command(self, cmd, **kw):
        if cmd[:2] == ["schtasks", "/run"]:   # o app abriu o OpenRGB com --server
            self.launched += 1
            self.open, self.ready_at = True, self.waits + 3
        return mock.Mock(returncode=0, stdout="OpenRGB.exe   1234 Console" if self.open else "INFO: No tasks are running")

    def sleep(self, seconds):
        self.waits += 1
        self.ready = self.ready or self.waits == self.ready_at

    def test_open_is_not_ready(self):
        self.open = True
        self.assertFalse(rc.openrgb_running())
        self.ready = True
        self.assertTrue(rc.openrgb_running())

    def test_waits_for_an_openrgb_that_is_still_opening(self):
        self.open, self.ready_at = True, 3
        self.assertTrue(rc.start_openrgb())
        self.assertTrue(self.ready)
        self.assertEqual(self.launched, 0)   # não abre um segundo

    def test_starts_the_server_when_none_answers(self):
        for is_open in (False, True):   # fechado, ou aberto à mão sem o servidor
            with self.subTest(open=is_open):
                self.open, self.ready, self.launched = is_open, False, 0
                self.assertTrue(rc.start_openrgb())
                self.assertTrue(self.ready)
                self.assertEqual(self.launched, 1)

    def test_does_not_insist_on_a_server_that_does_not_answer(self):
        """Cada consulta da tela travava uns 20 s tentando 10 vezes falar com um servidor que não existia."""
        self.open = True
        lib = mock.Mock()
        lib.OpenRGBClient.side_effect = ConnectionRefusedError
        with mock.patch.dict(sys.modules, {"openrgb": lib}), self.assertRaises(RuntimeError):
            rc.client(autostart=False)
        self.assertEqual(lib.OpenRGBClient.call_count, 0)

    def test_uninstall_closes_an_openrgb_that_does_not_answer(self):
        self.open = True
        with mock.patch.object(rc, "ask_running_app_to_quit"), mock.patch.object(rc, "stop_openrgb") as stop:
            rc.cli(["sair", "--openrgb"])
        stop.assert_called_once_with(ask=False)


class TestUpdaterSurvivesAppExit(unittest.TestCase):
    """O atualizador precisa continuar vivo depois que o EasyRGB fecha (aberto pela tarefa do Windows, o
    EasyRGB leva junto tudo o que abriu): ele é aberto pelo WMI, fora do EasyRGB, e escondido."""

    def test_launches_through_wmi_hidden(self):
        with mock.patch.object(rc.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run,              mock.patch.object(rc.subprocess, "Popen") as popen, mock.patch.object(rc, "quit_app_now"):
            updater._run_after_exit(rc, Path(r"C:\Temp\O'Brientualizar.ps1"))
        ps = run.call_args[0][0][-1]
        self.assertIn("Win32_Process -MethodName Create", ps)
        self.assertIn("ShowWindow=[uint16]0", ps)
        self.assertIn("O''Brien", ps)            # caminho com apóstrofo não quebra o comando
        popen.assert_not_called()

    def test_falls_back_if_wmi_fails(self):
        with mock.patch.object(rc.subprocess, "run", return_value=subprocess.CompletedProcess([], 9)),              mock.patch.object(rc.subprocess, "Popen") as popen, mock.patch.object(rc, "quit_app_now"):
            updater._run_after_exit(rc, Path(r"C:\Temptualizar.ps1"))
        popen.assert_called_once()


class TestPowerShellQuoting(unittest.TestCase):
    def test_apostrophes_in_paths(self):
        self.assertEqual(rc._ps(r"C:\Users\O'Brien\EasyRGB"), r"C:\Users\O''Brien\EasyRGB")
        if not shutil.which("powershell"):
            self.skipTest("sem PowerShell")
        path = r"C:\Users\O'Brien; Remove-Item x\EasyRGB"
        out = subprocess.run(["powershell", "-NoProfile", "-Command", f"Write-Output '{rc._ps(path)}'"],
                             capture_output=True, text=True, timeout=60,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        self.assertEqual(out, path)   # vira texto, nunca comando

    def test_temp_scripts_have_unique_names(self):
        a = rc._temp_script("easyrgb_teste_", "Write-Output 1")
        b = rc._temp_script("easyrgb_teste_", "Write-Output 1")
        try:
            self.assertNotEqual(a, b)
        finally:
            a.unlink()
            b.unlink()


class TestNoSecretsInRepo(unittest.TestCase):
    def test_no_keys_or_tokens_committed(self):
        import re
        if not shutil.which("git"):
            self.skipTest("sem git")
        files = [f for f in subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                            text=True).stdout.split(chr(0)) if f]
        pats = [r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}", r"sk-[A-Za-z0-9]{20,}",
                r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"xox[baprs]-[A-Za-z0-9-]{10,}"]
        for f in files:
            p = ROOT / f
            if p.suffix.lower() in (".png", ".ico", ".exe", ".zip", ".dll"):
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
            for pat in pats:
                with self.subTest(file=f, pattern=pat):
                    self.assertIsNone(re.search(pat, text))

    def test_private_files_are_ignored(self):
        ign = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for name in ("pc.json", "last_state.json", "automations.json", "my_presets.json", "claude_color.json",
                     "*.estragado-*", "*.log", "app/lib/"):
            with self.subTest(name=name):
                self.assertIn(name, ign)


if __name__ == "__main__":
    unittest.main()



class WaitForDevices(unittest.TestCase):
    def test_waits_until_the_saved_count_arrives_and_gives_up_on_time(self):
        class Fake:
            def __init__(self, counts):
                self.counts, self.devices = list(counts), []
                self.update()

            def update(self):
                self.devices = [object()] * (self.counts.pop(0) if self.counts else self.counts_last)

            counts_last = 1
        cl = Fake([1, 1, 3, 4])
        self.assertEqual(rc.wait_for_devices(cl, 4, timeout=5, step=0), 4)
        cl2 = Fake([1])
        t0 = time.time()
        self.assertEqual(rc.wait_for_devices(cl2, 4, timeout=0.3, step=0.05), 1)   # nunca chega: desiste no prazo
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(rc.wait_for_devices(Fake([4]), 4, timeout=5, step=0), 4)   # já completo: não espera
