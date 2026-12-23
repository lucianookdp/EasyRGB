"""Teste de ponta a ponta: a tela real do EasyRGB aberta num navegador sem janela.

Confere que não há erro de JavaScript, que nomes maliciosos (de presets, aparelhos e perfis de IA) não viram
código rodando na página (XSS), que nada passa da largura da tela (computador, tablet e celular) e que clicar
nos botões principais não quebra nada. Precisa de Node.js e Chrome ou Edge; sem eles, o teste é pulado.
"""
import json
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_core import FakeClient, FakeDev, FakeMode, FakeZone, HAS_LIB, fake_pc
from test_robustness import Isolated, ROOT, rc

XSS = '<img src=x onerror="window.__xss=1">'
GAME = {"name": "Portal" + XSS, "process": "portal.exe", "path": "", "source": "Steam", "preset": "Fogo"}


class Phone(rc.phone.PhoneHandler):
    def _route(self):   # sem a chave: aqui só interessa a página (test_phone confere quem entra)
        return self.path.rsplit("/", 1)[1]


@unittest.skipUnless(shutil.which("node"), "precisa do Node.js")
@unittest.skipUnless(HAS_LIB, "precisa da biblioteca openrgb-python")
class TestBrowser(Isolated):
    def setUp(self):
        super().setUp()
        devs = fake_pc()
        devs.append(FakeDev(XSS, 5, [FakeZone("Keyboard" + XSS, 4)], [FakeMode("Direct", 32, 1)]))
        (self.tmp / "my_presets.json").write_text(json.dumps({XSS: ["#FF0000", "#0000FF"]}), encoding="utf-8")
        (self.tmp / "pc.json").write_text(json.dumps({"agent": XSS, "summary": XSS, "nicknames": {"0": XSS}}),
                                          encoding="utf-8")
        prof = {"name": XSS, "description": XSS, "colors": ["#FF00FF"], "created": "2026-01-01 10:00:00"}
        (self.tmp / "claude_color.json").write_text(json.dumps({"active": prof, "history": [prof, prof]}),
                                                    encoding="utf-8")
        (self.tmp / "automations.json").write_text("{", encoding="utf-8")   # arquivo estragado: a tela avisa
        self.more = [mock.patch.object(rc, "client", return_value=FakeClient(devs)),
                     mock.patch.object(rc, "openrgb_running", return_value=True),
                     mock.patch.object(rc, "autostart_installed", return_value=False),
                     mock.patch.object(rc, "running_conflicts", return_value=[XSS]),
                     mock.patch.object(rc, "sync_hotkeys"),
                     mock.patch.object(rc.phone, "rc", rc),
                     mock.patch.object(rc.phone, "language", return_value="en"),
                     mock.patch.object(rc.automation, "open_windows", return_value=[(XSS, "D:\\Jogos\\zelda.exe")]),
                     mock.patch.object(rc.automation, "find_installed_games", return_value=[GAME]),
                     mock.patch.object(rc, "find_installed_games", return_value=[GAME])]
        for p in self.more:
            p.start()
        self.srv, self.phone = [rc.Server(("127.0.0.1", 0), h) for h in (rc.Handler, Phone)]
        for srv in (self.srv, self.phone):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.phone.handle_error = lambda *_: None   # o navegador é encerrado com uma conexão ainda aberta
        self.url, self.phone_url = [f"http://127.0.0.1:{srv.server_address[1]}/" for srv in (self.srv, self.phone)]

    def tearDown(self):
        for srv in (self.srv, self.phone):
            srv.shutdown()
            srv.server_close()
        rc.stop_effect()   # antes de tirar os aparelhos simulados: um efeito vivo iria para o hardware real
        for p in self.more:
            p.stop()
        super().tearDown()

    def test_page_in_a_real_browser(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "browser_check.mjs"), self.url, self.phone_url], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                           encoding="utf-8", timeout=180)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        if out.get("skip"):
            self.skipTest(out["skip"])
        self.assertEqual(out["errors"], [], "erros na página")
        for w, info in out["widths"].items():
            with self.subTest(width=w):
                self.assertFalse(info["xss"], "código injetado rodou na página")
                self.assertLessEqual(info["scroll"], info["client"] + 1, "a página passa da largura da tela")
                self.assertTrue(info["connected"])
                self.assertIn("automations.json", info["broken"])
                self.assertNotIn("/api/autostart", info["posts"], "abrir a tela não pode pedir o administrador")
                self.assertEqual((info["open"], info["news"]), ([], 2), "novidade é só uma etiqueta: nenhuma janela abre sozinha")
                self.assertEqual(len(info["tabs"]), 4)
                for t in info["tabs"]:
                    self.assertEqual((t["selected"], t["panels"], t["wide"], t["uneven"], t["titles"]), ("true", [t["controls"]], [], [], []), t)
                self.assertEqual(info["menus"], [], "menu cortado ou fora da tela")
                self.assertEqual(info["windows"], [], "janela com algo cortado para o lado")
        self.assertEqual(out["keys"], ["tab-aparelhos:true", "tab-ajustes:true", "tab-cores:true", "tab-ajustes:true", "tab-cores:true"])
        self.assertEqual(out["undo"], {"fresh": True, "one": ["#300000", 100], "start": True, "end": True, "clean": True, "still": True,
                                       "redo": ["#300000", 40], "text": 40, "window": 40, "button": 100})
        festa = ["#0000FF", "respirar", 7, 60, "#FFFFFF", "Festa"]
        self.assertEqual(out["whole"], {"title": "Festa: Respirar · 60%", "icon": True, "plain": False, "colors": ["static", 100],
                                        "first": festa, "again": festa})
        self.assertEqual(out["game"], {"first": "Manter meu efeito", "all": ",static,onda,respirar,ciclo,arcoiris,fluir,musica,teclas,estrelas,tela",
                                       "saved": "estrelas", "shown": "estrelas", "whole": "Efeito do preset", "none": None})
        names = ["RGB 1", "RGB 2", "PCH", "IO Cover", "Audio"]
        self.assertEqual(out["zones"], {"before": [*names, "ARGB"], "leds": ["6", 6], "named": True, "esc": True, "hidden": names, "fewer": ["5", 5],
                                        "more": ["true", 6], "back": [True, False], "original": "ARGB", "same": True, "other": "Chipset"})
        self.assertEqual(out["keyboard"], [{"id": "phex", "open": True}, {"id": "", "zone": "RGB 1", "open": False}, {"id": "", "zone": "Topo", "open": False}])
        self.assertEqual(out["parts"], {"mine": {"0": "respirar", "1": "ciclo", "2": "ciclo"}, "shown": ["respirar", "ciclo"],
                                        "now": "Computador: Estático · Placa-mãe: Respirar · Memória RAM: Ciclo de cores", "saved": True,
                                        "chip": ["hw:Chase", {"1": "Chase", "2": "Chase"}, {"0": "respirar"}], "none": [{}, {}]})
        self.assertEqual(out["windows"], {"tab": ["help", "pg-automacao", "tab-automacao", True], "esc": True, "outside": True, "inside": True})
        self.assertEqual(out["games"], {"focus": "gameExe", "open": [XSS, GAME["name"]], "typed": ["outro.exe"], "enter": "outro.exe", "found": 1,
                                        "list": ["jogo.exe", "outro.exe", "zelda.exe"], "names": [None, None, XSS], "back": "games"})
        self.assertEqual(out["names"], {"button": ["Salvar", "Substituir"], "once": 1, "esc": ["Festa", "Festa"], "new": ["Meu quarto", "Meu quarto"],
                                        "game": "Meu quarto", "taken": "Você já tem um preset com esse nome", "kept": True})
        self.assertEqual(out["ingame"], {"off": [True, True], "text": "Portal está aberto: as luzes mostram o preset Fogo. Ao fechar o jogo, o seu visual volta.",
                                         "on": [False, False], "testing": False})   # testando uma cor, as luzes não são as do jogo
        self.assertEqual(out["reopened"], {"color": "#123456", "dirty": True, "applied": ["#0000FF"], "discarded": [["#0000FF"], None, False]})
        self.assertEqual(out["news"], {"open": True, "tags": 0, "after": 0})
        for where in ("page", "wizard"):
            self.assertGreaterEqual(out["none"][where]["steps"], 4, out["none"])
            self.assertEqual((out["none"][where]["buttons"], out["none"][where]["link"]), (2, True), out["none"])
        self.assertTrue(out["none"]["held"] and out["none"]["closed"] and out["none"]["freed"], out["none"])
        self.assertEqual(out["gone"], "Apagado")
        self.assertEqual(out["typed"].pop("sent"), '<img src=x onerror="window.__xss=1">')
        self.assertEqual(out["typed"], {"way": True, "led": [0, 179, 0],   # verde com o brilho em 60%
                                        "name": "Paleta personalizada", "kept": "#00FF00", "then": None, "row": True})
        self.assertGreater(out["clicks"], 10)
        self.assertFalse(out["xss_after_clicks"])
        self.assertEqual(out["es"], "es")
        self.assertFalse(out["phone"]["xss"], "código injetado rodou na página do celular")
        self.assertIn(XSS, out["phone"]["presets"])
        self.assertEqual(out["phone"]["narrow"], 320, "a página do celular passa da largura")
        self.assertEqual(out["nameless"], [], "controles sem nome para o leitor de tela")
        self.assertIn("Fire", out["phone"]["presets"], "os presets do app aparecem no idioma da página")
        img = out["image"]
        self.assertEqual(len(img["png_colors"]), 3, img)
        self.assertEqual(img["after_svg"], img["png_colors"])
        self.assertTrue(img["outside"], "soltar fora do cartão abriria o arquivo")


if __name__ == "__main__":
    unittest.main()
