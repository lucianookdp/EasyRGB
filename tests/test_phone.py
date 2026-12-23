"""Controlar pelo celular: chave, rotas proibidas, limite de tentativas e o que um comando pode mudar."""
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))
import phone  # noqa: E402
import rgb_controller as rc  # noqa: E402

TOKEN = "t" * 32


class Server(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(rc, "HERE", Path(tmp.name)),
                  mock.patch.object(rc, "STATE_FILE", Path(tmp.name) / "last_state.json"),
                  mock.patch.object(rc, "USER_PRESETS_FILE", Path(tmp.name) / "my_presets.json"),
                  mock.patch.object(rc, "openrgb_running", return_value=False),
                  mock.patch.object(phone, "rc", rc)):
            p.start()
            self.addCleanup(p.stop)
        rc._last.clear()
        phone._fails.clear()
        phone._clients.clear()
        (Path(tmp.name) / "phone.json").write_text(json.dumps({"on": True, "token": TOKEN}))
        self.srv = rc.Server(("127.0.0.1", 0), phone.PhoneHandler)   # nunca a porta de verdade
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def req(self, path, body=None, token=TOKEN, headers=(), raw=False):
        url = self.base + (path if raw else f"/m/{token}/{path}")
        data = None if body is None else json.dumps(body).encode()
        r = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **dict(headers)})
        try:
            with urllib.request.urlopen(r, timeout=5) as res:
                return res.status, res.read(), res.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_right_key_reads_page_state_manifest_and_icon(self):
        for path in ("", "state", "manifest.webmanifest", "icon-180.png"):
            self.assertEqual(self.req(path)[0], 200, path)
        state = json.loads(self.req("state")[1])
        for private in ("folder", "pc", "claude", "conflicts", "token"):
            self.assertNotIn(private, state)

    def test_wrong_key_changes_nothing(self):
        with mock.patch.object(rc, "turn_off") as off:
            self.assertEqual(self.req("power", {"on": False}, token="x" * 32)[0], 401)
        off.assert_not_called()
        code, page, _ = self.req("", token="x" * 32)
        self.assertEqual(code, 401)
        self.assertIn(b'"paired": false', page)
        self.assertNotIn(TOKEN.encode(), page)
        self.assertEqual(self.req("state", token="%C3%A7" * 20)[0], 401)

    def test_new_key_disconnects_everyone(self):
        phone.disconnect_all(rc)
        self.assertEqual(self.req("state")[0], 401)

    def test_option_off_refuses_even_the_right_key(self):
        (rc.HERE / "phone.json").write_text(json.dumps({"on": False, "token": TOKEN}))
        self.assertEqual(self.req("state")[0], 401)

    def test_app_routes_do_not_exist_for_the_phone(self):
        forbidden = ["undo", "restore", "backup", "auto", "autostart", "mcp", "claude", "update", "setup", "lang",
                     "share", "phone", "quick", "apply", "connect", "detect", "ai-apps"]
        with mock.patch.object(rc, "undo_everything") as undo, mock.patch.object(rc, "set_autostart") as auto:
            for route in forbidden:
                self.assertEqual(self.req(route, {"confirm": "DESFAZER", "on": True})[0], 404, route)
                for direct in (f"/api/{route}", f"/m/{TOKEN}/../api/{route}", f"/m/{TOKEN}/api/{route}"):
                    self.assertEqual(self.req(direct, {"on": True}, raw=True)[0], 404, direct)
        undo.assert_not_called()
        auto.assert_not_called()

    def test_wrong_keys_get_locked_out(self):
        codes = [self.req("state", token="y" * 32)[0] for _ in range(phone.FAILS_PER_IP)]
        self.assertEqual(set(codes), {401})
        self.assertEqual(self.req("state")[0], 429)   # nem a chave certa, até passar o tempo
        with mock.patch("phone.time.time", return_value=__import__("time").time() + phone.FAIL_WINDOW + 1):
            self.assertFalse(phone.blocked("127.0.0.1"))

    def test_old_icon_does_not_lock_the_phone_out(self):
        for _ in range(3):
            for path in ("", "icon-192.png", "manifest.webmanifest"):
                self.req(path, token="z" * 32)
        self.assertEqual(self.req("state")[0], 200)

    def test_change_from_phone_does_not_save_the_game_look(self):
        rc.STATE_FILE.write_text(json.dumps({"palette": ["#111111"], "brightness": 80, "mode": "gradiente", "ui": {}}))
        rc._last.update(palette=[(255, 0, 0)], brightness=100, mode="gradiente", devices=None, overrides=None,
                        groups=None, hw=None, ui={})
        self.addCleanup(rc._last.clear)
        with mock.patch.object(rc, "apply_saved") as paint:
            self.req("look", {"brightness": 50})
        self.assertEqual(paint.call_args[0][0]["palette"], ["#111111"])

    def test_page_keeps_the_newest_tap(self):
        page = (Path(__file__).resolve().parent.parent / "app" / "phone.html").read_text(encoding="utf-8")
        self.assertIn("queue.delete(key); queue.set(key", page)   # ordem dos toques
        self.assertIn("before===taps", page)                      # resposta velha não desfaz o toque

    def test_only_local_network_and_no_dns_rebinding(self):
        self.assertEqual(self.req("state", headers={"Host": "evil.example:80"})[0], 403)
        self.assertEqual(self.req("state", headers={"Origin": "http://evil.example"})[0], 403)
        fake = mock.MagicMock(client_address=("8.8.8.8", 1), headers={"Host": "192.168.0.2:6751"})
        self.assertIsNone(phone.PhoneHandler._route(fake))
        self.assertEqual(fake._send.call_args[0][0], 403)

    def test_look_only_takes_known_fields(self):
        with mock.patch.object(rc, "apply_saved") as paint:
            self.assertEqual(self.req("look", {"colors": ["#112233"], "brightness": 999, "effect": "rm -rf",
                                               "save": True, "devices": [99], "hw": {"0": {}}})[0], 200)
        L, kw = paint.call_args[0][0], paint.call_args[1]
        self.assertEqual(L["palette"], ["#112233"])
        self.assertEqual(L["brightness"], 100)
        self.assertNotIn("effect", L["ui"])
        self.assertIsNone(L.get("devices"))
        self.assertTrue(kw["persist"])
        self.assertNotIn("save", kw)   # nunca grava na memória da placa

    def test_one_peripheral_changes_alone(self):
        devs = [{"id": 2, "name": "K", "type": "KEYBOARD"}]
        with mock.patch.object(rc, "apply_saved") as paint, mock.patch.object(phone, "device_list", return_value=devs):
            self.req("look", {"device": 2, "effect": "onda", "brightness": 40, "speed": 7})
        ui = paint.call_args[0][0]["ui"]
        self.assertEqual((ui["pfx"], ui["pbri"], ui["pspd"]), ({"2": "onda"}, {"2": 40}, {"2": 7}))

    def test_phone_lights_up_a_sleeping_pc(self):
        rc._lights["away"] = True
        self.addCleanup(rc._lights.update, away=False)
        with mock.patch.object(rc, "apply_saved"):
            self.req("power", {"on": True})
        self.assertFalse(rc._lights["away"])

    def test_key_stays_out_of_the_backup(self):
        self.assertNotIn(TOKEN, json.dumps(rc.make_backup()))


class Door(unittest.TestCase):
    """A porta do celular só abre em rede privada, e só depois de o firewall estar com a regra restrita."""

    EXE = r"C:\Users\Ana\AppData\Local\Programs\EasyRGB\EasyRGB.exe"
    OWN = "v2.33|Action=Allow|Active=TRUE|Dir=In|Protocol=6|Profile=Private|LPort=6751|RA4=LocalSubnet|Name=EasyRGB (celular)|"
    WIDE = f"v2.10|Action=Allow|Active=TRUE|Dir=In|Protocol=6|Profile=Public|App={EXE.lower()}|Name=easyrgb.exe|Desc=easyrgb.exe|"
    OTHER = "v2.10|Action=Allow|Active=TRUE|Dir=In|Protocol=6|App=C:\\outro\\outro.exe|Name=outro|"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log, self.rules, self.profile, self.admin = [], [self.OTHER], phone.PRIVATE, True

        def opened(addr, handler):
            self.log.append("abriu")
            srv = mock.MagicMock()
            srv.server_close.side_effect = lambda: self.log.append("fechou")
            return srv

        def ask_admin(add):
            self.log.append("administrador")
            if self.admin:
                self.rules = [self.OTHER] + [self.OWN] * add
        for p in (mock.patch.object(rc, "HERE", Path(tmp.name)), mock.patch.object(rc, "Server", side_effect=opened),
                  mock.patch.object(rc, "FROZEN", True), mock.patch.object(sys, "executable", self.EXE),
                  mock.patch.object(phone, "_firewall_rules", side_effect=lambda: list(self.rules)),
                  mock.patch.object(phone, "_profile", side_effect=lambda: self.profile),
                  mock.patch.object(phone, "firewall", side_effect=ask_admin), mock.patch.object(phone, "_srv", None),
                  mock.patch.object(phone, "lan_ip", return_value="192.168.0.5"), mock.patch.object(phone, "rc", rc)):
            p.start()
            self.addCleanup(p.stop)

    def test_the_rule_comes_before_the_open_port(self):
        phone.set_on(rc, True)
        self.assertEqual(self.log, ["administrador", "abriu"])
        st = phone.status(rc)
        self.assertEqual((st["on"], st["why"], st["url"].rpartition("/m/")[0]), (True, "", "http://192.168.0.5:6751"))
        phone.set_on(rc, False)
        self.assertEqual(self.log, ["administrador", "abriu", "fechou"])   # desligar não pede nada
        phone.set_on(rc, True)
        self.assertEqual(self.log[3:], ["abriu"])                          # a regra já existe

    def test_without_the_rule_it_stays_closed(self):
        self.admin = False
        phone.set_on(rc, True)
        self.assertNotIn("abriu", self.log)
        self.assertEqual((phone.status(rc)["why"], phone.status(rc)["url"]), ("firewall", ""))

    def test_public_network_closes_it_and_home_opens_it_again(self):
        phone.set_on(rc, True)
        self.profile = phone.PUBLIC
        phone.sync(rc)
        self.assertEqual(self.log[-1], "fechou")
        self.assertEqual((phone.status(rc)["on"], phone.status(rc)["why"], phone.status(rc)["qr"]), (True, "publica", ""))
        self.profile = phone.PRIVATE | phone.PUBLIC   # casa e uma VPN ao mesmo tempo
        phone.sync(rc)
        phone.sync(rc)
        self.assertEqual(self.log[-2:], ["fechou", "abriu"])   # abre uma vez só

    def test_rule_made_by_the_windows_warning_is_removed(self):
        """Responder "Permitir" ao aviso do Windows libera o programa até em rede pública; "Cancelar" bloqueia tudo."""
        for rule in (self.WIDE, self.WIDE.replace("Allow", "Block")):
            with self.subTest(rule=rule[:20]):
                self.log.clear()
                self.rules = [self.OTHER, self.OWN, rule]
                phone.set_on(rc, True)
                self.assertEqual((self.log[0], self.rules), ("administrador", [self.OTHER, self.OWN]))
                self.rules.append(rule)
                phone.set_on(rc, False)
                self.assertEqual((self.log[2:], self.rules), (["administrador", "fechou"], [self.OTHER, self.OWN]))

    def test_port_taken_by_another_program(self):
        self.rules = [self.OWN]
        with mock.patch.object(rc, "Server", side_effect=OSError("em uso")), self.assertRaisesRegex(ValueError, "Outro programa"):
            phone.set_on(rc, True)
        self.assertFalse(phone.config()["on"])


class Texts(unittest.TestCase):
    def test_every_phone_text_is_translated(self):
        html = (APP / "phone.html").read_text(encoding="utf-8")
        used = set(re.findall(r'\bt\("([^"]+)"', html)) | set(re.findall(r"\bt\('([^']+)'", html))
        self.assertGreater(len(used), 30)
        self.assertEqual(used - set(rc.ui_strings()), set())
        for code in ("es", "fr", "zh"):
            have = json.loads((APP / "lang" / f"{code}.json").read_text(encoding="utf-8"))["strings"]
            self.assertEqual(used - set(have), set(), code)

    def test_page_takes_nothing_from_the_internet(self):
        html = (APP / "phone.html").read_text(encoding="utf-8")
        self.assertNotRegex(html, r"https?://")


if __name__ == "__main__":
    unittest.main()
