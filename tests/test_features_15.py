"""Novidades da 1.5.0: tamanho da fita de LED, IA num aparelho só, presets com o visual inteiro, efeito por jogo, nomes das
saídas da placa e a janela de novidades."""
import json
import socket
import struct
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tests")]

import rgb_controller as rc  # noqa: E402
import phone  # noqa: E402
from test_core import FakeClient, FakeZone, HAS_LIB, fake_pc  # noqa: E402
from test_night import BLUE, Clock, GREEN, NIGHT, OFF, RED  # noqa: E402
from test_robustness import ApiServer, Isolated  # noqa: E402

LAYOUT_TICK = rc.layout_tick   # o de verdade: o Clock troca por um que não faz nada


class Strip(FakeZone):
    def __init__(self, name, n, lo, hi):
        super().__init__(name, n)
        self.leds_min, self.leds_max = lo, hi

    def resize(self, n):
        self.leds = [0] * n


class TestStrips(ApiServer):
    """Quantas luzes há em cada saída ARGB. O OpenRGB começa com 0, e com 0 a fita não acende."""

    def setUp(self):
        super().setUp()
        self.strip = self.devs[0].zones[5] = Strip("ARGB", 0, 0, 120)

    def post(self, path, **body):
        code, raw = self.raw(path, json.dumps(body).encode())
        return code, json.loads(raw)

    def painted(self):
        return [len(c[1]) for c in self.devs[0].calls if c[0] == "colors"]

    def test_state_tells_which_outputs_can_change(self):
        zones = json.loads(self.raw("/api/state")[1])["devices"][0]["zones"]
        self.assertEqual(zones[5], {"name": "ARGB", "leds": 0, "min": 0, "max": 120})
        self.assertNotIn("max", zones[0])

    def test_new_size_is_kept_and_lights_up(self):
        self.post("/api/apply", colors=["#FF0000", "#0000FF"])
        code, out = self.post("/api/strip", device=0, zone=5, leds=24)
        self.assertEqual((code, out["ok"], len(self.strip.leds)), (200, True, 24))
        self.assertEqual(self.painted()[-1], 5 + 24)   # as 5 luzes da placa e a fita inteira

    def test_bad_numbers_change_nothing(self):
        for body in ({"leds": 121}, {"leds": -1}, {"leds": "24"}, {"leds": True}, {}, {"leds": 5, "zone": 0},
                     {"leds": 5, "zone": 99}, {"leds": 5, "device": 99}, {"leds": 5, "device": "0"}):
            code, out = self.post("/api/strip", **{"device": 0, "zone": 5, **body})
            self.assertEqual((code, out["ok"]), (400, False), body)
        self.assertEqual(len(self.strip.leds), 0)

    def test_lights_that_are_off_stay_off(self):
        self.post("/api/apply", colors=["#FF0000"])
        self.post("/api/off")
        before = len(self.painted())
        self.assertEqual(self.post("/api/strip", device=0, zone=5, leds=10)[0], 200)
        self.assertEqual(len(self.painted()), before)

    def test_without_a_saved_look_nothing_is_painted(self):
        self.assertEqual(self.post("/api/strip", device=0, zone=5, leds=10)[0], 200)
        self.assertEqual(self.painted(), [])

    def test_the_library_keeps_the_limits(self):   # ela lê o mínimo e o máximo e joga fora
        rc._fix_library()
        rc._fix_library()   # de novo (reconexão): não embrulha duas vezes
        from openrgb import orgb
        z = orgb.Zone(SimpleNamespace(name="ARGB", zone_type=1, leds=[], colors=[], start_idx=0, segments=[], mat_width=None,
                                      mat_height=None, matrix_map=None, leds_min=0, leds_max=120), 0, 0, None)
        self.assertEqual((z.leds_min, z.leds_max), (0, 120))

    def test_devices_tab_has_the_field(self):
        html = (ROOT / "app" / "index.html").read_text(encoding="utf-8")
        self.assertIn("data-zsize", html)
        self.assertIn('api("/api/strip"', html)


class TestAiOneDevice(ApiServer):
    """A IA muda um aparelho só e salva presets; o resto do visual e os presets da pessoa ficam como estão."""

    def setUp(self):
        super().setUp()
        import mcp_server
        self.ai = mcp_server
        p = mock.patch.object(mcp_server, "BASE", self.base)
        p.start()
        self.addCleanup(p.stop)
        self.look = {"palette": ["#112233", "#445566"], "brightness": 80, "mode": "gradiente", "devices": [0, 1, 2, 3],
                     "overrides": {"0": {"2": "#00FF00"}, "3": {"L5": "#FFFFFF"}}, "groups": [],
                     "hw": {"3": {"mode": "Color Wave", "speed": 50}},
                     "ui": {"effect": "static", "speed": 3, "pfx": {"3": "onda"}, "pbri": {"1": 40}, "pspd": {}},
                     "layout": rc.layout_of(self.devs)}
        self.save()

    def save(self, **changes):
        rc._save(rc.STATE_FILE, json.dumps({**self.look, **changes}))

    def saved(self):
        return json.loads(rc.STATE_FILE.read_text(encoding="utf-8"))

    def test_color_changes_only_that_device(self):
        out = self.ai.tool_set_device({"device": "keyboard", "color": "#FF0000"})
        now = self.saved()
        self.assertEqual(out["changed"], ["PRO Gaming Keyboard"])
        self.assertEqual(now["overrides"], {"0": {"2": "#00FF00"}, "3": {"0": "#FF0000", "1": "#FF0000"}})
        self.assertEqual(now["hw"], {})   # o efeito do próprio teclado esconderia a cor
        self.assertEqual([now[k] for k in ("palette", "brightness", "mode")], ["#112233 #445566".split(), 80, "gradiente"])
        self.assertEqual(now["ui"]["pbri"], {"1": 40})

    def test_the_color_shows_while_effects_run(self):
        self.save(ui=dict(self.look["ui"], effect="ciclo"))
        for name, i in (("keyboard", 3), ("ram", 1)):
            self.ai.tool_set_device({"device": name, "color": "#FF0000"})
            time.sleep(0.4)   # alguns quadros do efeito
            last = [c[1] for c in list(self.devs[i].calls) if c[0] == "colors"][-1]
            self.assertTrue(all(r > 0 and not g and not b for r, g, b in last), (name, last[:4]))

    def test_keys_with_their_own_color_keep_it(self):   # também sem IA: uma tecla branca e a onda no resto
        self.save(hw={})
        rc.apply_saved()
        time.sleep(0.3)
        last = [c[1] for c in list(self.devs[3].calls) if c[0] == "colors"][-1]
        self.assertEqual(last[5], (204, 204, 204))
        self.assertGreater(len(set(last)), 3)

    def test_follow_the_look_again(self):
        self.ai.tool_set_device({"device": "3", "color": "palette"})
        now = self.saved()
        self.assertEqual((now["overrides"], now["ui"]["pfx"]), ({"0": {"2": "#00FF00"}}, {}))

    def test_one_zone(self):
        self.ai.tool_set_device({"device": "motherboard", "zone": "ARGB", "color": "#0000FF"})
        self.assertEqual(self.saved()["overrides"]["0"], {"2": "#00FF00", "5": "#0000FF"})

    def test_effect_and_brightness(self):
        self.ai.tool_set_device({"device": "keyboard", "effect": "respirar", "brightness": 60})
        ui = self.saved()["ui"]
        self.assertEqual((ui["effect"], ui["pfx"], ui["pbri"]), ("static", {"3": "respirar"}, {"1": 40, "3": 60}))

    def test_device_left_out_of_the_look_comes_back(self):
        self.save(devices=[0, 1])
        self.ai.tool_set_device({"device": "keyboard", "color": "#FF0000"})
        self.assertEqual(self.saved()["devices"], [0, 1, 3])

    def test_linked_memory_changes_together(self):   # ligadas, elas seguem a cor da primeira
        self.save(groups=[{"ids": [1, 2], "mode": "span"}])
        self.ai.tool_set_device({"device": "2", "color": "#FF0000"})
        self.assertEqual([self.saved()["overrides"].get(i) for i in "12"], [{"0": "#FF0000"}] * 2)

    def test_bad_requests_change_nothing(self):
        before = self.saved()
        for args in ({"color": "#FF0000"}, {"device": " ", "color": "#FF0000"}, {"device": "torradeira", "color": "#FF0000"},
                     {"device": "ram"}, {"device": "ram", "color": "xyz"}, {"device": "ram", "effect": "disco"},
                     {"device": "ram", "zone": "nada", "color": "#FF0000"}):
            with self.subTest(args), self.assertRaises(RuntimeError):
                self.ai.tool_set_device(args)
        self.assertEqual(self.saved(), before)

    def test_preset_is_never_replaced_without_asking(self):
        self.assertEqual(self.ai.tool_save_preset({"name": "Meu"})["colors"], ["#112233", "#445566"])   # as cores de agora
        for args in ({"name": "Meu", "colors": ["#FF0000"]}, {"name": "", "colors": ["#FF0000"]}):
            with self.subTest(args), self.assertRaises(RuntimeError):
                self.ai.tool_save_preset(args)
        self.assertEqual(rc.load_palettes()["Meu"], ["#112233", "#445566"])
        self.ai.tool_save_preset({"name": "Meu", "colors": ["#FF0000"], "replace": True})
        self.assertEqual(rc.load_palettes()["Meu"], ["#FF0000"])

    def test_open_app_is_told(self):
        def rev():
            return json.loads(self.raw("/api/claude")[1])["state_rev"]
        a = rev()
        self.ai.tool_set_device({"device": "ram", "brightness": 50})
        b = rev()
        self.ai.tool_save_preset({"name": "Outro"})
        self.assertTrue(a < b < rev())

    def test_every_tool_says_what_it_does(self):
        for t in self.ai.TOOLS:
            self.assertTrue(t["title"] and t["name"] in self.ai.HANDLERS)
            self.assertRegex(t["name"], "^easyrgb_(get|apply|set|switch|save)_[a-z]+$")   # verbo_nome em todas
            self.assertIn("Returns", t["description"])
            for name, about in t["inputSchema"]["properties"].items():
                self.assertTrue(about.get("description"), f"{t['name']}: falta explicar {name}")
        self.assertEqual([t["name"] for t in self.ai.TOOLS if t["annotations"]["readOnlyHint"]], ["easyrgb_get_status"])
        self.assertEqual([t["name"] for t in self.ai.TOOLS if t["annotations"]["destructiveHint"]], ["easyrgb_save_preset"])


class TestComesBackAlone(Isolated):
    """Depois de instalar ou atualizar, as luzes voltam sem esperar um clique em Conectar e outro em Aplicar."""

    def open(self, *argv, running=False, exe="rgb_controller.py", task="<xml/>", start=lambda: True):
        rc.STATE_FILE.write_text(json.dumps({"palette": ["#00FF00"], "ui": {}}), encoding="utf-8")
        ram = fake_pc()
        with mock.patch.object(rc, "client", return_value=FakeClient(ram)), mock.patch.object(rc, "_bump") as told, \
                mock.patch.object(rc, "openrgb_running", return_value=running), mock.patch.object(rc, "start_openrgb", side_effect=start), \
                mock.patch.object(rc, "OPENRGB_EXE", ROOT / "app" / exe), mock.patch.object(rc, "_task_xml", return_value=task):
            job = rc.startup_job(["EasyRGB.exe", *argv])
            if job:
                job()
        self.assertFalse(rc._opening["on"])
        return bool(ram[1].calls) and told.called

    def test_opened_with_openrgb_closed(self):
        seen = []
        self.assertTrue(self.open(start=lambda: seen.append(rc._opening["on"]) or True))
        self.assertEqual(seen, [True])   # enquanto abre, a tela espera em vez de pedir para conectar

    def test_never_asks_for_administrator_by_itself(self):
        def ask():
            raise AssertionError("abriria o pedido de administrador")
        self.assertFalse(self.open(task=None, start=ask))
        self.assertFalse(self.open(exe="nada.exe", start=ask))

    def test_closed_and_opened_again_with_openrgb_running(self):   # sem isto a onda do teclado ficava parada
        self.assertTrue(self.open(running=True))

    def test_after_an_update(self):
        self.assertTrue(self.open("--no-browser", "--updated", running=True))
        import updater
        for off in (False, True):   # quem deixou as luzes apagadas continua no escuro
            with self.subTest(off=off), mock.patch.dict(rc._lights, off=off):
                script = updater._swap_script(rc, self.tmp, self.tmp / "new", 1)
                self.assertEqual("'--no-browser --updated'" in script, not off)

    def test_opened_by_an_ai_app_waits_for_its_look(self):
        self.assertFalse(self.open("--no-browser"))
        self.assertIs(rc.startup_job(["EasyRGB.exe", "--background"]), rc.restore_on_boot)

    def test_openrgb_that_does_not_open_is_only_logged(self):
        def broken():
            raise RuntimeError("não abriu")
        self.assertFalse(self.open(start=broken))


class TestConnectButton(ApiServer):
    def test_first_connection_brings_the_look_back(self):
        rc.STATE_FILE.write_text(json.dumps({"palette": ["#00FF00"], "ui": {}}), encoding="utf-8")
        with mock.patch.dict(rc._last, clear=True):
            self.assertEqual(self.raw("/api/connect", b"{}")[0], 200)
            self.assertTrue(self.devs[1].calls)
            self.devs[1].calls.clear()
            self.raw("/api/connect", b"{}")   # "Procurar de novo" no meio de uma mudança não repinta
            self.assertEqual(self.devs[1].calls, [])
        self.assertIs(json.loads(self.raw("/api/state")[1])["connecting"], False)


class TestPresetsThatLeft(Isolated):
    """Synthwave e Aurora saíram da lista: as regras que usavam esses dois seguem com o mais parecido, em vez de parar caladas."""

    def test_saved_rules_keep_working(self):
        rc.AUTO_FILE.write_text(json.dumps({
            "games": [{"process": "League of Legends.exe", "preset": "Aurora"}, {"process": "cs2.exe", "preset": "Fogo"}],
            "schedule": [{"time": "19:00", "action": "preset", "value": "Synthwave"}, {"time": "23:00", "action": "brightness", "value": 20}]}),
            encoding="utf-8")
        auto = rc.load_auto()
        self.assertEqual([g["preset"] for g in auto["games"]], ["Oceano", "Fogo"])
        self.assertEqual([s["value"] for s in auto["schedule"]], ["Vaporwave", 20])
        rc.save_user_preset("Aurora", ["#00FF00"])   # um preset que a própria pessoa salvou com esse nome é o que vale
        self.assertEqual(rc.load_auto()["games"][0]["preset"], "Aurora")


class WholeLook(Clock):
    """O preset "Festa" guarda o visual inteiro; "Verde" e "Azul", só as cores."""
    LOOK = {"mode": "zona", "brightness": 60, "overrides": {"0": {"2": "#FFFFFF"}}, "groups": [{"ids": [1, 2], "mode": "span"}],
            "hw": {}, "ui": {"effect": "respirar", "speed": 7, "dir": "cima", "pfx": {"3": "estrelas"}, "pbri": {"1": 40},
                             "links": {"DRAM": "span"}}}

    def setUp(self):
        super().setUp()
        import mcp_server
        self.ai = mcp_server
        p = mock.patch.object(mcp_server, "BASE", self.base)
        p.start()
        self.addCleanup(p.stop)
        self.post("/api/preset", {"name": "Festa", "colors": [BLUE], "look": dict(self.LOOK, devices=[0])})

    def whole(self):
        L = rc.load_state()
        return {k: L.get(k) for k in ("palette", *self.LOOK)}

    def tick(self, hm):   # como o at(), sem exigir a mesma cor em todos os aparelhos
        self.hm = hm
        rc.auto_tick()

    def reverse(self):
        """O teclado passou a ser o primeiro da lista do OpenRGB: board 0 -> 3, RAMs 1 e 2 -> 2 e 1, teclado 3 -> 0."""
        self.devs.reverse()


class TestWholePreset(WholeLook):
    """Um preset guarda também o efeito, a velocidade, o brilho e a cor de cada parte, venha a escolha de onde vier."""

    def test_every_way_of_choosing_it(self):
        def hour():
            rc.save_auto({"schedule": [{"time": "19:00", "action": "preset", "value": "Festa"}]})
            self.tick("19:00")
        want = {"palette": [BLUE], **self.LOOK, "ui": {**self.LOOK["ui"], "preset": "Festa"}}
        for name, choose in (("bandeja e atalho", lambda: rc.quick("preset", "Festa")), ("celular", lambda: self.phone({"preset": "Festa"})),
                             ("horário", hour), ("IA", lambda: self.ai.tool_apply({"preset": "festa"}))):
            with self.subTest(name):
                rc.apply(rc.parse_colors(RED), 100, ui={"effect": "static"})
                choose()
                self.assertEqual(self.whole(), want)
                self.assertEqual((rc._effect["on"], rc._effect["kind"]), (True, "respirar"))

    def test_only_colors_keeps_the_rest(self):   # os que vêm com o app e os salvos antes da 1.5.0
        ui = {"effect": "ciclo", "speed": 5}
        rc.apply(rc.parse_colors(RED), 70, "alternado", overrides={"0": {"1": GREEN}}, ui=ui)
        rc.quick("preset", "Azul")
        self.assertEqual(self.whole(), {"palette": [BLUE], "mode": "alternado", "brightness": 70, "overrides": {}, "groups": [],
                                        "hw": {}, "ui": {**ui, "preset": "Azul"}})

    def test_devices_left_out_stay_out(self):
        rc.apply(rc.parse_colors(RED), 100, devices=[0, 1, 2], ui={"effect": "static"})
        rc.quick("preset", "Festa")
        self.assertEqual(rc.load_state()["devices"], [0, 1, 2])

    def test_saved_at_night_keeps_the_brightness_of_the_look(self):
        rc.save_auto({"schedule": NIGHT})
        self.at("23:00")
        self.post("/api/preset", {"name": "Noturno", "colors": [BLUE], "look": dict(self.LOOK, brightness=20)})
        self.assertEqual(self.state()["looks"]["Noturno"]["brightness"], 100)

    def test_devices_in_another_order(self):
        self.reverse()
        self.assertEqual(self.state()["looks"]["Festa"]["overrides"], {"3": {"2": "#FFFFFF"}})
        rc.quick("preset", "Festa")
        L = rc.load_state()
        self.assertEqual((L["overrides"], L["ui"]["pfx"], L["ui"]["pbri"]), ({"3": {"2": "#FFFFFF"}}, {"0": "estrelas"}, {"1": 40}))

    def test_the_page_gets_the_looks(self):
        self.post("/api/preset", {"name": "Só cores", "colors": [GREEN]})
        st = self.state()
        self.assertEqual((st["palettes"]["Festa"], st["user_presets"], list(st["looks"])), ([BLUE], ["Festa", "Só cores"], ["Festa"]))
        self.assertEqual(st["looks"]["Festa"]["ui"], {**self.LOOK["ui"], "preset": "Festa"})
        self.assertNotIn("devices", st["looks"]["Festa"])
        self.assertEqual(list(self.post("/api/preset", {"name": "Festa", "delete": True})["looks"]), [])

    def test_file_edited_by_hand(self):
        rc.USER_PRESETS_FILE.write_text(json.dumps({
            "A": {"palette": "x"}, "B": {"palette": [BLUE], "ui": 5, "brightness": "x", "overrides": [], "groups": 1, "hw": "y"},
            "C": 5, "D": {}, "E": {"palette": [BLUE], "ui": {"speed": "rápido", "pfx": [1]}},
            "F": {"palette": [BLUE], "layout": ["outro"], "groups": [5, {"ids": 3}], "overrides": {"0": 5}, "hw": {"0": "x"}, "ui": {"effect": 5}},
            "G": {"palette": [BLUE], "layout": 5}}), encoding="utf-8")
        self.assertEqual(self.state()["user_presets"], ["B", "E", "F", "G"])
        for name in ("B", "E", "F", "G"):
            rc.quick("preset", name)
            self.assertEqual(self.saved(), ([BLUE], 100))

    def test_saved_by_an_ai_or_the_phone(self):
        rc.apply(rc.parse_colors(GREEN), 50, ui={"effect": "ciclo", "speed": 4})
        self.ai.tool_save_preset({"name": "IA"})                              # sem cores: o visual de agora
        self.ai.tool_save_preset({"name": "Cores da IA", "colors": [RED]})   # com cores: só elas
        with mock.patch.object(phone, "rc", rc):
            phone.cmd_preset({"name": "Celular"})
        looks = self.state()["looks"]
        self.assertEqual(sorted(looks), ["Celular", "Festa", "IA"])
        for name in ("IA", "Celular"):
            self.assertEqual((looks[name]["brightness"], looks[name]["ui"]["effect"], looks[name]["ui"]["speed"]), (50, "ciclo", 4), name)

    def test_ai_can_change_one_thing_of_it(self):
        self.ai.tool_apply({"preset": "Festa", "brightness": 90, "effect": "ciclo"})
        L = rc.load_state()
        self.assertEqual((L["brightness"], L["ui"]["effect"], L["ui"]["speed"], L["mode"]), (90, "ciclo", 7, "zona"))


class TestGameEffect(WholeLook):
    """Cada jogo pode ter o seu efeito, e o da pessoa volta quando ele fecha."""

    def game(self, hm="15:00", **rule):
        rc.save_auto({"games": [{"process": "jogo.exe", "preset": "Verde", **rule}]})
        self.open = {"jogo.exe"}
        self.tick(hm)

    def running(self):
        ui = rc._last.get("ui") or {}
        return rc._effect["on"], ui.get("effect"), ui.get("pfx") or {}

    def test_rule_keeps_only_effects_that_exist(self):
        games = [{"process": f"{i}.exe", "preset": "Verde", "effect": e} for i, e in enumerate(("ciclo", "static", "lixo", ["ciclo"], "", None))]
        self.assertEqual([g.get("effect") for g in rc.save_auto({"games": games})["games"]], ["ciclo", "static", None, None, None, None])

    def test_effect_lasts_as_long_as_the_game(self):
        rc.apply(rc.parse_colors(RED), 100, ui={"effect": "static", "pfx": {"3": "onda"}, "speed": 5})
        before = rc.load_state()
        self.game(effect="ciclo")
        self.assertEqual(self.running(), (True, "ciclo", {}))   # no PC inteiro
        self.assertEqual(rc.load_state(), before)
        self.open = set()
        self.tick("16:00")
        self.assertEqual(self.running(), (True, "static", {"3": "onda"}))

    def test_keyboard_effects_leave_the_rest_alone(self):
        rc.apply(rc.parse_colors(RED), 100, ui={"effect": "ciclo", "pfx": {"3": "onda"}})
        self.game(effect="estrelas")
        self.assertEqual(self.running(), (True, "ciclo", {"3": "estrelas"}))

    def test_game_that_closes_during_a_change(self):
        self.game(effect="ciclo")
        save = rc._save_look

        def closes(*a):
            rc._auto["game"] = None
            save(*a)
        with mock.patch.object(rc, "_save_look", side_effect=closes):
            rc.quick("dimmer")
        self.assertEqual(rc.load_state()["brightness"], 90)

    def test_without_an_effect_the_persons_stays(self):
        rc.apply(rc.parse_colors(RED), 100, ui={"effect": "ciclo"})
        rc._effect.update(on=False)
        self.game()
        self.assertEqual(self.running(), (True, "ciclo", {}))

    def test_whole_preset_in_a_game(self):
        self.game(preset="Festa")
        self.assertEqual((self.running(), rc._last["brightness"]), ((True, "respirar", {"3": "estrelas"}), 60))
        self.game(preset="Festa", effect="static")   # o efeito escolhido na regra vale mais que o do preset
        rc._auto["game"] = None
        rc.auto_tick()
        self.assertEqual(self.running(), (False, "static", {}))
        self.open = set()
        self.tick("16:00")
        self.assertEqual((self.running(), rc._last["brightness"]), ((False, "static", {}), 100))

    def test_what_the_person_changes_wins(self):
        self.game(preset="Festa")
        rc.quick("dimmer")   # parte do que aparece (60%), não do visual salvo (100%)
        self.assertEqual((rc._last["brightness"], self.saved()), (50, ([RED], 50)))
        self.assertEqual(self.running()[1], "respirar")
        rc.quick("effect", "static")
        self.assertEqual((self.running()[1], rc._last["brightness"], rc._last["palette"]), ("static", 50, [(0, 0, 255)]))
        self.phone({"brightness": 80})
        self.assertEqual((rc._last["brightness"], self.saved()), (80, ([RED], 80)))

    def test_what_was_asked_wins_even_if_it_is_the_saved_one(self):
        self.game(preset="Festa")   # aparece 60% e Respirar; o visual salvo é 100% e Estático
        self.phone({"brightness": 100})
        self.assertEqual((rc._last["brightness"], self.running()[1]), (100, "respirar"))
        self.phone({"effect": "static"})
        self.assertEqual(self.running()[1], "static")

    def test_ai_changes_only_what_it_was_asked(self):
        self.game(effect="ciclo")
        self.ai.tool_apply({"brightness": 40})
        self.assertEqual((rc._last["brightness"], self.running()[1]), (40, "ciclo"))
        self.reverse()   # a lista mudou de ordem no meio do jogo: não é a pessoa mudando o efeito
        self.ai.tool_apply({"brightness": 50})
        self.assertEqual((rc._last["brightness"], self.running()[1]), (50, "ciclo"))
        self.ai.tool_apply({"effect": "static"})
        self.assertEqual(self.running()[1], "static")

    def test_the_page_shows_the_persons_effect(self):   # senão, um Aplicar gravaria o efeito do jogo como se fosse o dela
        self.game(effect="ciclo")
        st = self.state()
        self.assertEqual((st["effect"], st["effect_kind"], st["last"]["ui"]["effect"]), (False, "static", "static"))
        self.game(preset="Verde")
        rc._auto["game"] = None
        rc.auto_tick()
        self.assertEqual((self.state()["effect"], self.state()["effect_kind"]), (False, "static"))

    def test_device_list_changes_during_the_game(self):
        self.game(effect="estrelas")
        self.reverse()
        rc.restore_look()
        self.assertEqual(self.running()[2], {"0": "estrelas"})


class TestOutputs(WholeLook):
    """A pessoa dá nome às saídas da placa-mãe e esconde as que não usa. É só na lista: nenhuma luz muda por isso."""

    def zones(self, dev=0):
        return self.state()["devices"][dev]["zones"]

    def zone(self, **body):
        self.post("/api/zone", {"device": 0, "zone": 5, **body})

    def test_name_and_hide(self):
        before = [len(d.calls) for d in self.devs]
        self.assertNotIn("label", self.zones()[5])
        self.zone(name="  Fita do gabinete ")
        self.zone(hidden=True)                       # um pedido não apaga o que o outro guardou
        self.post("/api/lang", {"lang": "en"})
        z = self.zones()[5]
        self.assertEqual((z["name"], z["label"], z["hidden"]), ("ARGB", "Fita do gabinete", True))
        self.assertEqual([len(d.calls) for d in self.devs], before)
        self.reverse()                               # a lista do OpenRGB mudou de ordem
        self.assertEqual(self.zones(3)[5]["label"], "Fita do gabinete")
        self.assertFalse(any("label" in z or "hidden" in z for d in (0, 1, 2) for z in self.zones(d)))
        self.post("/api/zone", {"device": 3, "zone": 5, "name": "", "hidden": False})
        self.assertFalse({"label", "hidden"} & set(self.zones(3)[5]))

    def test_the_original_name_is_not_a_new_name(self):
        self.zone(name="ARGB")
        self.assertNotIn("label", self.zones()[5])

    def test_wrong_requests_change_nothing(self):
        for body in ({"device": 9}, {"zone": 9}, {"device": True}, {"zone": "5"}, {"device": -1}, {"name": 5}, {"name": ["x"]}, {"hidden": "sim"}):
            with self.subTest(body):
                self.assertEqual(self.raw("/api/zone", json.dumps({"device": 0, "zone": 5, "name": "X", **body}).encode())[0], 400)
        self.assertFalse((rc.HERE / "settings.json").exists())

    def test_settings_edited_by_hand(self):
        key = rc.layout_of(self.devs)[0]
        for zones in (5, [], {key: 5}, {key: {"5:ARGB": 5}}, {key: {"5:ARGB": {"label": 5, "hidden": "x"}}}):
            with self.subTest(zones):
                (rc.HERE / "settings.json").write_text(json.dumps({"zones": zones}), encoding="utf-8")
                self.assertEqual(self.zones()[5]["name"], "ARGB")
                self.zone(name="Fita")
                self.assertEqual(self.zones()[5]["label"], "Fita")

    def test_ai_uses_the_given_names(self):
        self.zone(name="Fita do gabinete")
        self.post("/api/zone", {"device": 0, "zone": 1, "hidden": True})
        board = next(d for d in self.ai.tool_status({})["devices"] if d["id"] == 0)
        self.assertEqual(board["zones"], ["RGB 1", "PCH", "IO Cover", "Audio", "Fita do gabinete"])
        self.ai.tool_set_device({"device": "asrock", "zone": "fita", "color": GREEN})
        self.ai.tool_set_device({"device": "asrock", "zone": "audio", "color": BLUE})
        self.assertEqual(rc.load_state()["overrides"], {"0": {"5": GREEN, "4": BLUE}})
        self.post("/api/claude", {"colors": [RED], "zones": [{"device": "asrock", "zone": "fita do gabinete", "color": GREEN}]})
        self.assertEqual(rc.load_state()["overrides"], {"0": {"5": GREEN}})
        with self.assertRaisesRegex(RuntimeError, "Fita do gabinete"):
            self.ai.tool_set_device({"device": "asrock", "zone": "nada", "color": GREEN})


class TestOddRequests(ApiServer):
    """Um texto cortado ou um número faltando (tela, celular, IA, arquivo antigo) não para o app."""
    HALF = "\ud83d"   # metade de um emoji: não dá para gravar em arquivo nem mandar pela rede

    def post(self, path, **body):
        code, out = self.raw(path, json.dumps(body).encode())
        return code, json.loads(out)

    def test_half_an_emoji_does_not_stop_the_screen(self):
        self.assertEqual(self.post("/api/preview", colors=[RED], ui={"effect": "static", "preset": "Festa" + self.HALF})[0], 200)
        self.alive()
        self.assertIn("Festa?", self.post("/api/preset", name="Festa" + self.HALF, colors=[RED])[1]["user"])
        self.assertEqual(self.post("/api/device", device="?", color=self.HALF)[0], 400)

    def test_window_title_with_half_an_emoji(self):
        with mock.patch.object(rc.automation, "open_windows", return_value=[("Jogo " + self.HALF, r"D:\Jogos\jogo.exe")]), \
                mock.patch.object(rc.automation, "find_installed_games", return_value=[]):
            code, out = self.raw("/api/programs")
        self.assertEqual((code, json.loads(out)["programs"][0]["name"]), (200, "Jogo ?"))

    def test_many_requests_at_once(self):
        """A tela, a bandeja, o celular e uma IA pedem ao mesmo tempo: quem espera a vez não pode ser recusado."""
        srv = rc.Server(("127.0.0.1", 0), rc.Handler)   # ainda não atende ninguém: todos ficam na fila
        self.addCleanup(srv.server_close)
        for _ in range(40):
            s = socket.create_connection(srv.server_address, timeout=1)
            self.addCleanup(s.close)

    def test_endless_nesting_gets_an_answer(self):
        self.assertEqual(self.raw("/api/apply", b"[" * 200000)[0], 400)

    def test_ai_may_send_empty_numbers(self):
        for brightness, speed in ((None, None), ("", "rápido"), ([], {})):
            with self.subTest(brightness=brightness, speed=speed):
                code, out = self.post("/api/claude", colors=[RED, BLUE], name="x", effect="onda", brightness=brightness, speed=speed)
                self.assertEqual(code, 200, out)
                L = rc.load_state()
                self.assertEqual((L["brightness"], L["ui"]["speed"]), (100, 3))

    def test_ai_may_send_empty_fields_and_is_told_what_is_wrong(self):
        empty = dict.fromkeys(("zones", "hw", "exclude", "links", "peripheral_effects", "effect", "mode", "devices"))
        for keep in (True, False):
            with self.subTest(keep=keep):
                self.assertEqual(self.post("/api/claude", colors=[RED], name="x", keep=keep, **empty)[0], 200)
                for field, wrong in (("zones", ["ram"]), ("hw", {"ram": "Chase"}), ("links", "span"), ("peripheral_effects", ["onda"]), ("exclude", "ram")):
                    code, out = self.post("/api/claude", colors=[RED], name="x", keep=keep, **{field: wrong})
                    self.assertEqual((code, field in out["error"]), (400, True), out)
        self.assertIn("Efeito desconhecido", self.post("/api/claude", keep=True, effect=["onda"])[1]["error"])

    def test_one_bad_number_does_not_turn_the_lights_off(self):
        for ui in ({"pspd": "x", "pbri": {"1": "x"}}, {"pspd": {"3": "x"}, "pfx": {"3": "onda"}, "pbri": 3}):
            with self.subTest(ui=ui):
                code, out = self.post("/api/effect", on=True, kind="onda", colors=[RED, BLUE], ui=ui, hw={"0": {"mode": "x", "speed": "x"}})
                self.assertEqual((code, out.get("effect")), (200, True), out)


class TestPresetShortcuts(Clock):
    def test_from_colors_that_are_no_preset(self):   # próximo começa pelo primeiro; anterior, pelo último
        names = list(rc.load_palettes())
        for action, want in (("next", names[0]), ("prev", names[-1])):
            rc.apply(rc.parse_colors(RED), 100, ui={"effect": "static"})
            rc.quick(action)
            self.assertEqual(rc.load_state()["ui"]["preset"], want)


class TestNews(ApiServer):
    """Versão nova: só uma etiqueta ao lado do número da versão, até a pessoa abrir as novidades."""

    def news(self):
        return json.loads(self.raw("/api/state")[1])["news"]

    def test_tag_until_it_is_read(self):
        self.assertTrue(self.news())
        self.assertTrue(self.news())   # abrir o app não conta como ler
        self.assertEqual(self.raw("/api/notes/pt")[0], 200)
        self.assertFalse(self.news())
        with mock.patch.object(rc, "VERSION", "9.9.9"):
            self.assertTrue(self.news())

    def test_nothing_new_for_who_just_installed(self):
        rc.first_run()
        self.assertFalse(self.news())
        rc.set_ui_lang("en")   # escolher o idioma não traz a etiqueta de volta
        self.assertFalse(self.news())

    def test_notes_open_even_if_nothing_can_be_saved(self):
        with mock.patch.object(rc, "_save", side_effect=RuntimeError("disco cheio")):
            rc.first_run()   # o app também abre
            self.assertEqual(self.raw("/api/notes/pt")[0], 200)
        self.assertTrue(self.news())

    def test_who_updated_sees_the_tag(self):
        rc.STATE_FILE.write_text(json.dumps({"palette": ["#FF0000"]}), encoding="utf-8")
        rc.first_run()
        self.assertTrue(self.news())


class TestNotes(ApiServer):
    """A janela de novidades abre no idioma do app; o texto do lançamento no GitHub é o inglês."""
    LANGS = ("pt", *sorted(p.stem for p in (ROOT / "app" / "lang").glob("*.json")))

    def text(self, path):
        code, raw = self.raw(path)
        return json.loads(raw)["text"] if code == 200 else code

    def test_every_language_has_the_same_items(self):
        def shape(t):
            return [ln[:2] for ln in t.splitlines() if ln[:2] in ("- ", "##")]
        en = self.text("/api/notes")
        self.assertIn(f"EasyRGB {rc.VERSION} ", en)
        for c in self.LANGS:
            text = self.text(f"/api/notes/{c}")
            self.assertNotEqual(text, en, c)
            self.assertEqual(shape(text), shape(en), c)

    def test_how_to_install_is_only_on_github(self):   # quem abre a janela já instalou
        self.assertIn("EasyRGB-Setup.exe", (ROOT / "packaging" / "release-notes.md").read_text(encoding="utf-8"))
        for c in ("en", *self.LANGS):
            self.assertNotIn("EasyRGB-Setup.exe", self.text(f"/api/notes/{c}"), c)

    def test_missing_or_old_translation_gives_english(self):
        self.assertEqual(self.text("/api/notes/en"), self.text("/api/notes"))
        with mock.patch.object(rc, "VERSION", "9.9.9"):
            self.assertEqual(self.text("/api/notes/pt"), self.text("/api/notes"))
        self.assertEqual(self.text("/api/notes/..%2Fx"), 404)


class TestColorBeingTested(Clock):
    """A cor testada e ainda não aplicada fica igual em todos os aparelhos até a pessoa aplicar ou descartar."""

    def try_out(self, path="/api/preview", **body):
        self.post(path, {"colors": [BLUE], "brightness": 100, "ui": {"effect": "static"}, **body})
        rc._lights["preview"] -= 600   # faz dez minutos

    def keepalive(self, force=False):
        rc._lights["keep"] = 0.0
        for d in self.devs:
            d.calls.clear()
        with mock.patch.object(rc, "contested", return_value=True), mock.patch.object(rc, "idle_seconds", return_value=0):
            self.assertTrue(rc.vendor_keepalive(force=force))

    def test_no_repaint_brings_the_old_color_back(self):
        def night():
            rc.save_auto({"schedule": NIGHT})
            self.assertEqual(self.at("23:00"), (BLUE, 20))
            self.at("08:00")

        def off_and_on():
            rc.quick("toggle")
            self.assertEqual(self.shown(), (OFF, 0))
            rc.quick("toggle")
        for name, repaint in (("o G HUB aberto", self.keepalive), ("o G HUB reassumiu", lambda: self.keepalive(True)),
                              ("o G HUB reabriu", rc.restore_look), ("modo noite", night), ("apagar e acender", off_and_on)):
            with self.subTest(name):
                self.try_out()
                repaint()
                self.assertEqual((self.shown(), self.saved()), ((BLUE, 100), ([RED], 100)))
                self.assertEqual(self.state()["preview"]["palette"], [BLUE])

    def test_device_list_changes(self):
        self.try_out(ui={"effect": "static", "pbri": {"3": 40}})
        self.devs.reverse()
        c = rc.client()
        c.comms = mock.MagicMock()
        with mock.patch.object(rc, "openrgb_running", return_value=True):
            LAYOUT_TICK()
        self.assertEqual((rc._last["palette"], rc._last["ui"]["pbri"]), ([(0, 0, 255)], {"0": 40}))
        self.assertEqual(self.state()["preview"]["ui"]["pbri"], {"0": 40})

    def test_the_page_gets_the_saved_look_and_the_tested_one(self):
        self.assertIsNone(self.state()["preview"])
        self.try_out("/api/effect", on=True, kind="respirar", speed=7, ui={"effect": "respirar"})
        st = self.state()
        self.assertEqual((st["effect"], st["effect_kind"], st["last"]["palette"]), (False, "static", [RED]))
        self.assertEqual((st["preview"]["palette"], st["preview"]["ui"]["effect"], st["preview"]["ui"]["speed"]), ([BLUE], "respirar", 7))

    def test_it_ends_when_something_is_applied(self):
        look = {"colors": [GREEN], "brightness": 100, "ui": {"effect": "respirar"}}

        def with_effect():   # o Aplicar da tela com um efeito animado são estes dois pedidos
            self.post("/api/apply", look)
            self.post("/api/effect", {**look, "on": True, "kind": "respirar", "applied": True})

        def game():
            rc.save_auto({"games": [{"process": "jogo.exe", "preset": "Verde"}]})
            self.open = {"jogo.exe"}
            rc.auto_tick()
        for name, choose in (("aplicar", with_effect), ("atalho", lambda: rc.quick("preset", "Verde")),
                             ("celular", lambda: self.phone({"brightness": 50})), ("jogo", game),
                             ("IA", lambda: self.post("/api/claude", {"colors": [GREEN]}))):
            with self.subTest(name):
                self.try_out()
                choose()
                self.assertIsNone(self.state()["preview"])

    def test_discarding_brings_back_what_was_on(self):
        """Descartar devolve o visual salvo ou, com um jogo aberto, o visual do jogo."""
        def discard():   # a tela já voltou ao visual salvo e avisa que não sobrou nada por aplicar
            self.post("/api/preview", {"colors": [RED], "brightness": 100, "ui": {"effect": "static"}, "applied": True})
            self.assertIsNone(self.state()["preview"])
            return self.shown()
        self.try_out()
        self.assertEqual(discard(), (RED, 100))
        rc.save_auto({"games": [{"process": "jogo.exe", "preset": "Verde"}]})
        self.open = {"jogo.exe"}
        self.assertEqual(self.at("15:00"), (GREEN, 100))
        self.try_out()
        self.assertEqual(self.shown(), (BLUE, 100))
        self.assertEqual((discard(), self.saved()), ((GREEN, 100), ([RED], 100)))

    def test_discarding_an_animation_or_going_back_to_one(self):
        self.try_out("/api/effect", on=True, kind="respirar", ui={"effect": "respirar"})
        self.post("/api/preview", {"colors": [RED], "brightness": 100, "ui": {"effect": "static"}, "applied": True})
        self.assertFalse(rc._effect["on"])
        self.post("/api/apply", {"colors": [RED], "brightness": 100, "ui": {"effect": "ciclo"}})
        self.try_out()
        self.assertFalse(rc._effect["on"])
        self.post("/api/preview", {"colors": [RED], "brightness": 100, "ui": {"effect": "ciclo"}, "applied": True})
        self.assertEqual((rc._effect["on"], rc._effect["kind"]), (True, "ciclo"))


class TestPresetNames(Clock):
    """Trocar o nome de um preset: a ordem da lista fica, e tudo que usa o preset acompanha."""

    def setUp(self):
        super().setUp()
        for name, color in (("Um", RED), ("Dois", GREEN), ("Três", BLUE)):
            self.post("/api/preset", {"name": name, "colors": [color]})

    def test_everything_that_uses_it_follows(self):
        rc.quick("preset", "Dois")
        rc.save_auto({"hotkeys": True, "games": [{"process": "a.exe", "preset": "Dois", "effect": "ciclo"}, {"process": "b.exe", "preset": "Um"}],
                      "schedule": [{"time": "19:00", "action": "preset", "value": "Dois"}, {"time": "20:00", "action": "brightness", "value": 30}]})
        out = self.post("/api/preset", {"name": "Dois", "rename": "  Meu quarto "})
        self.assertEqual((out["user"], out["palettes"]["Meu quarto"]), (["Um", "Meu quarto", "Três"], [GREEN]))
        auto = rc.load_auto()
        self.assertEqual([(g["process"], g["preset"], g.get("effect")) for g in auto["games"]], [("a.exe", "Meu quarto", "ciclo"), ("b.exe", "Um", None)])
        self.assertEqual(([s["value"] for s in auto["schedule"]], auto["hotkeys"]), (["Meu quarto", 30], True))
        self.assertEqual(rc.load_state()["ui"]["preset"], "Meu quarto")
        rc.quick("next")   # o atalho continua de onde estava
        self.assertEqual(rc.load_state()["ui"]["preset"], "Três")

    def test_wrong_names_change_nothing(self):
        before = rc.USER_PRESETS_FILE.read_bytes()
        for name, new in (("Dois", ""), ("Dois", "   "), ("Dois", "Um"), ("Dois", "Verde"), ("Sumiu", "Novo"), ("Verde", "Novo")):
            with self.subTest(name=name, new=new):
                self.assertEqual(self.raw("/api/preset", json.dumps({"name": name, "rename": new}).encode())[0], 400)
        self.assertEqual(rc.USER_PRESETS_FILE.read_bytes(), before)
        self.assertEqual(self.post("/api/preset", {"name": "Dois", "rename": "dois"})["user"], ["Um", "dois", "Três"])


class TestQuietDuringGames(Clock):
    """Atalho com um jogo em tela cheia: a luz muda e nenhum aviso aparece por cima do jogo."""

    def test_shortcut_says_nothing(self):
        icon, light = mock.Mock(), 100
        with mock.patch.dict(rc._tray, icon=icon):
            for screen, notices in ((3, 0), (2, 0), (4, 0), (5, 1), (None, 1)):   # os números são do Windows; None: não deu para saber
                with self.subTest(screen), mock.patch.object(rc, "screen_state", return_value=screen):
                    icon.reset_mock()
                    light -= 10
                    rc.quick("dimmer")
                    self.assertEqual((icon.notify.call_count, icon.update_menu.call_count, self.shown()), (notices, 1, (RED, light)))


class TestOpenPrograms(ApiServer):
    """Adicionar um jogo escolhendo entre os programas abertos, em vez de digitar o nome do arquivo."""
    WINDOWS = [("Zelda-like", r"D:\Jogos\Zelda\zelda.exe"), ("Bloco de notas", r"C:\Windows\System32\notepad.exe"),
               ("CS2 (carregando)", r"D:\Steam\cs2.exe"), ("Counter-Strike 2", r"D:\Steam\cs2.exe"), ("EasyRGB", r"C:\Edge\msedge.exe"),
               ("OpenRGB", r"C:\EasyRGB\OpenRGB.exe"), ("Amigos " + "x" * 200, r"C:\Apps\Discord.exe")]
    GAMES = [{"name": "Counter-Strike 2", "process": "cs2.exe", "path": "", "source": "Steam", "preset": "Fogo", "steam": "730"}]

    def programs(self, windows, games):
        with mock.patch.object(rc.automation, "open_windows", return_value=windows), mock.patch.object(rc.automation, "find_installed_games", return_value=games):
            code, raw = self.raw("/api/programs")
        self.assertEqual(code, 200, raw)
        return json.loads(raw)["programs"]

    def test_games_first_and_no_windows_programs(self):
        with mock.patch.dict("os.environ", {"SystemRoot": r"C:\Windows"}):
            rows = self.programs(self.WINDOWS, self.GAMES)
        self.assertEqual([(p["process"], p["name"][:16], p.get("steam")) for p in rows],
                         [("cs2.exe", "Counter-Strike 2", "730"), ("Discord.exe", "Amigos " + "x" * 9, None), ("zelda.exe", "Zelda-like", None)])
        self.assertEqual(rows[0]["preset"], "Fogo")
        self.assertLessEqual(max(len(p["name"]) for p in rows), 80)

    def test_nothing_open(self):
        self.assertEqual(self.programs([], self.GAMES), [])

    @unittest.skipUnless(sys.platform == "win32", "só no Windows")
    def test_reading_the_real_windows_does_not_fail(self):
        for title, path in rc.automation.open_windows():
            self.assertTrue(title and "\\" in path, (title, path))


class TestGameNotice(Clock):
    """A tela sabe quando as luzes estão com o visual de um jogo, e um erro que já passou não fica na tela."""

    def auto(self):
        return json.loads(self.raw("/api/auto")[1])

    def test_only_while_the_game_look_is_on(self):
        self.assertIsNone(self.auto()["game"])
        rc.save_auto({"games": [{"process": "jogo.exe", "name": "Meu jogo", "preset": "Verde"}]})
        self.open = {"jogo.exe"}
        self.at("15:00")
        game = self.auto()["game"]
        self.assertEqual((game["name"], game["preset"], game["look"]["palette"], self.auto()["status"]), ("Meu jogo", "Verde", [GREEN], ""))
        self.post("/api/claude", {"colors": [BLUE]})   # a pessoa pediu outras cores à IA: o visual do jogo saiu
        self.assertEqual(self.auto()["game"]["look"], {})

    def test_colors_from_an_ai_turn_the_lights_on(self):
        rc.quick("toggle")
        self.post("/api/claude", {"colors": [GREEN]})
        self.assertFalse(self.state()["off"])

    def test_an_error_leaves_when_it_works_again(self):
        with mock.patch.object(rc.automation, "auto_tick", side_effect=[OSError("caiu"), None]):
            rc.automation.auto_step()
            self.assertIn("caiu", self.auto()["status"])
            rc.automation.auto_step()
        self.assertEqual(self.auto()["status"], "")


class TestChange(Clock):
    def painted(self, dev=1):
        return [c[1][0] for c in self.devs[dev].calls if c[0] == "colors"]

    def test_goes_straight_to_the_new_color(self):
        for d in self.devs:
            d.calls.clear()
        rc.quick("preset", "Azul")
        time.sleep(0.3)
        for dev in range(4):
            self.assertEqual(set(self.painted(dev)), {(0, 0, 255)}, "passou por outra cor no caminho")

    def test_chip_effect_tested_while_the_rest_animates(self):
        """Um efeito do chip escolhido para uma peça, com o computador animado, liga na hora: não espera o Aplicar."""
        look = {"on": True, "kind": "onda", "speed": 3, "colors": [RED, BLUE], "brightness": 100, "ui": {"effect": "onda"}}
        self.post("/api/effect", look)
        time.sleep(0.4)
        self.devs[1].calls.clear()
        self.post("/api/effect", {**look, "hw": {"1": {"mode": "Chase", "speed": 50}}})
        time.sleep(0.4)
        self.assertEqual([c[1] for c in self.devs[1].calls if c[0] == "mode"], ["Chase"])
        painted = len(self.devs[1].calls)
        time.sleep(0.2)
        self.assertEqual(len(self.devs[1].calls), painted, "o app pintou por cima do efeito do chip")
        self.assertTrue(rc._effect["on"])   # e o resto continua animado

    def test_saving_in_the_chip_comes_after_the_colors(self):
        self.post("/api/apply", {"colors": [BLUE], "brightness": 100, "save": True, "ui": {"effect": "static"}})
        calls = [c for c in self.devs[1].calls if c[0] in ("colors", "save")]
        self.assertEqual((calls[-2][1][0], calls[-1]), ((0, 0, 255), ("save",)))


class TestContinuousModules(Clock):
    """Módulos "Contínuos" são uma fita só também nos efeitos animados: a onda passa de um para o outro."""

    def frame(self, link):
        for d in self.devs:
            d.calls.clear()
        self.post("/api/effect", {"on": True, "kind": "onda", "speed": 3, "colors": [RED, BLUE], "brightness": 100,
                                  "groups": [{"ids": [1, 2], "mode": link}], "ui": {"effect": "onda"}})
        time.sleep(0.4)
        rc.stop_effect()
        one, two = ([c[1] for c in self.devs[i].calls if c[0] == "colors"] for i in (1, 2))
        k = min(len(one), len(two)) - 1
        self.assertGreater(k, 1)
        return list(one[k]), list(two[k])

    def test_the_wave_goes_from_one_module_to_the_next(self):
        one, two = self.frame("span")
        both = one + two   # vermelho -> azul -> vermelho ao longo dos dois: cada luz fica a um passo da vizinha
        step = 255 * 2 / len(both) + 2
        self.assertLessEqual(max(abs(a[0] - b[0]) for a, b in zip(both, both[1:])), step, both)
        one, two = self.frame("mirror")
        self.assertEqual(one, two)


@unittest.skipUnless(HAS_LIB, "biblioteca openrgb-python não instalada (rode o instalador)")
class TestForgottenQuestion(unittest.TestCase):
    """O OpenRGB 1.1 às vezes esquece uma pergunta na fila do aparelho até chegar outro pacote para ele: as luzes ficavam 10 s
    paradas esperando a resposta e depois trocavam tudo de uma vez."""

    def test_wakes_the_queue_instead_of_waiting(self):
        rc._fix_library()
        from openrgb import network, utils
        got, answers = [], []

        def packet(dev, kind, data=b""):
            return struct.pack("4sIII", b"ORGB", dev, kind, len(data)) + data

        def openrgb():
            con = srv.accept()[0]
            with con, con.makefile("rb") as f:
                while head := f.read(16):
                    dev, kind, size = struct.unpack("4xIII", head)
                    f.read(size)
                    asked = (2, 1, 4) in got
                    got.append((dev, kind, size))
                    if kind == 40:
                        con.sendall(packet(0, 40, struct.pack("I", 4)))
                    elif asked:
                        con.sendall(packet(2, 1, b"dados"))
                    elif kind == 1:   # avisa que a lista mudou e esquece a pergunta
                        con.sendall(packet(0, 100))
        with socket.create_server(("127.0.0.1", 0)) as srv, \
                mock.patch.object(utils.ControllerData, "unpack", side_effect=lambda data, version: data):
            threading.Thread(target=openrgb, daemon=True).start()
            c = network.NetworkClient(lambda *a: answers.append(a), "127.0.0.1", srv.getsockname()[1])
            self.addCleanup(c.stop_connection)
            start = time.time()
            c.requestDeviceData(2)
        self.assertLess(time.time() - start, 2)
        self.assertIn((2, 1, b"dados"), answers)
        self.assertEqual(got[-1], (2, 1050, 0))   # um pacote de cor vazio: acorda a fila e não muda luz nenhuma

    def test_openrgb_that_never_answers(self):   # aberto, mas congelado: a tela esperava 40 s e mostrava um erro sem explicação
        with socket.create_server(("127.0.0.1", 0)) as srv, mock.patch.object(rc, "SDK_PORT", srv.getsockname()[1]), \
                mock.patch.object(rc, "_client", None), mock.patch.object(rc, "openrgb_running", return_value=True):
            start = time.time()
            with self.assertRaises(RuntimeError) as e:
                rc.client(autostart=False)
        self.assertLess(time.time() - start, 4)
        self.assertEqual(rc.friendly_error(e.exception)[1], rc.friendly_error(ConnectionError())[1])

    def test_openrgb_closing_during_an_answer(self):   # a biblioteca ficava lendo para sempre, e o app travava com ela
        rc._fix_library()
        from openrgb import network, utils
        for answer in (b"", struct.pack("4sIII", b"ORGB", 2, 1, 100), struct.pack("4sIII", b"ORGB", 2, 1, 100) + b"metade"):
            def openrgb(answer=answer):
                con = srv.accept()[0]
                with con, con.makefile("rb") as f:
                    while head := f.read(16):
                        kind, size = struct.unpack("8xII", head)
                        f.read(size)
                        if kind == 40:
                            con.sendall(struct.pack("4sIIII", b"ORGB", 0, 40, 4, 4))
                        elif kind == 1:
                            return con.sendall(answer)

            def ask():
                try:
                    c.requestDeviceData(2)
                except Exception as e:
                    got.append(type(e))
            got = []
            with self.subTest(answer=answer), socket.create_server(("127.0.0.1", 0)) as srv:
                threading.Thread(target=openrgb, daemon=True).start()
                c = network.NetworkClient(lambda *a: None, "127.0.0.1", srv.getsockname()[1])
                self.addCleanup(c.stop_connection)
                t = threading.Thread(target=ask, daemon=True)
                t.start()
                t.join(3)
                self.assertEqual(got, [utils.OpenRGBDisconnected])   # o app reconhece essa queda e conecta de novo
                self.assertFalse(c.connected)


if __name__ == "__main__":
    unittest.main()
