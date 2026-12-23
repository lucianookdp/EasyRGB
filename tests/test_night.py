"""Modo noite, horários e atalhos durante um jogo: o que aparece nos aparelhos (simulados) a cada hora."""
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_core import HAS_LIB  # noqa: E402
from test_robustness import ApiServer, rc  # noqa: E402

import phone  # noqa: E402

RED, GREEN, BLUE, OFF = "#FF0000", "#00FF00", "#0000FF", "apagado"
NIGHT = [{"time": "23:00", "action": "brightness", "value": 20, "tag": "night"},
         {"time": "08:00", "action": "restore", "tag": "night"}]


@unittest.skipUnless(HAS_LIB, "precisa da biblioteca openrgb-python")
class Clock(ApiServer):
    """Um relógio e uma lista de programas abertos que o teste controla."""

    def setUp(self):
        super().setUp()
        self.hm, self.open = "12:00", set()
        self.p3 = [mock.patch.object(rc, "clock", side_effect=lambda: self.hm),
                   mock.patch.object(rc, "running_processes", side_effect=lambda: self.open),
                   mock.patch.object(rc, "builtin_presets", return_value={"Verde": [GREEN], "Azul": [BLUE]})]
        self.p3 += [mock.patch.object(rc, n, return_value=False) for n in ("layout_tick", "vendor_tick", "heartbeat")]
        for p in self.p3:
            p.start()
        self.clean()
        rc.apply(rc.parse_colors(RED), 100, ui={"effect": "static"})

    def tearDown(self):
        self.clean()
        for p in self.p3:
            p.stop()
        super().tearDown()

    def clean(self):
        rc.stop_effect()
        rc._away.clear()
        rc._last.clear()
        rc._lights.update(off=False, preview=0.0, keep=0.0, idle=False, away=False)
        rc._auto.update(game=None, late=[], fired={})
        rc._night.update(clock=None, v=None, todo=False)

    def at(self, hm):
        self.hm = hm
        rc.auto_tick()
        return self.shown()

    def shown(self):
        """(cor, brilho em %) que os aparelhos mostram agora."""
        out = set()
        for d in self.devs:
            last = next(c for c in reversed(d.calls) if c[0] in ("colors", "off"))
            for c in {(0, 0, 0)} if last[0] == "off" else set(last[1]):
                top = max(c)
                out.add((OFF, 0) if not top else (rc.to_hex(tuple(round(v * 255 / top) for v in c)), round(top / 2.55)))
        self.assertEqual(len(out), 1, f"aparelhos diferentes: {out}")
        return out.pop()

    def saved(self):
        L = rc.load_state()
        return L["palette"], L["brightness"]

    def post(self, path, body):
        code, raw = self.raw(path, json.dumps(body).encode())
        self.assertEqual(code, 200, raw)
        return json.loads(raw)

    def phone(self, body):
        with mock.patch.object(phone, "rc", rc):
            phone.cmd_look(body)

    def state(self):
        return json.loads(self.raw("/api/state")[1])


class TestNightMode(Clock):
    def setUp(self):
        super().setUp()
        rc.save_auto({"schedule": NIGHT})

    def test_window_comes_from_the_clock(self):
        day = [dict(NIGHT[0], time="13:00"), dict(NIGHT[1], time="14:00")]
        for rows, hours in ((NIGHT, {"22:59": None, "23:00": 20, "23:59": 20, "00:00": 20, "07:59": 20, "08:00": None}),
                            (day, {"12:59": None, "13:00": 20, "14:00": None, "02:00": None}),
                            ([dict(r, time="10:00") for r in NIGHT], {"10:00": None, "09:00": None}),
                            (NIGHT[:1], {"23:30": None}),          # sem hora para acabar: vale o aviso na hora
                            ([dict(NIGHT[0], enabled=False), NIGHT[1]], {"23:30": None})):
            for hm, want in hours.items():
                with self.subTest(hm=hm, rows=len(rows)):
                    self.assertEqual(rc.night_now({"schedule": rows}, hm)[0], want)
        self.assertIsNone(rc.night_now({"enabled": False, "schedule": NIGHT}, "23:30")[0])

    def test_turned_on_or_woke_up_after_the_hour(self):
        self.assertEqual(self.at("23:01"), (RED, 20))
        self.assertEqual(self.saved(), ([RED], 100))   # o visual da pessoa não muda
        self.assertEqual(self.at("08:20"), (RED, 100))

    def test_boot_at_night_is_already_dim(self):
        self.hm = "02:00"
        with mock.patch.object(rc.time, "sleep"):
            rc.restore_on_boot()
        self.assertEqual(self.shown(), (RED, 20))

    def test_every_repaint_keeps_it(self):
        self.at("23:00")
        with mock.patch.object(rc, "contested", return_value=True):
            for name, paint in (("G HUB", lambda: rc.vendor_keepalive(force=True)), ("lista mudou", rc.restore_look),
                                ("acordou", lambda: rc._wake(0)), ("preset", lambda: rc.quick("preset", "Azul"))):
                with self.subTest(name):
                    paint()
                    self.assertEqual(self.shown()[1], 20)
        self.assertEqual(self.saved(), ([BLUE], 100))

    def test_game_before_and_after_the_hour(self):
        rc.save_auto({"schedule": NIGHT, "games": [{"process": "jogo.exe", "preset": "Verde"}]})
        self.open = {"jogo.exe"}
        self.assertEqual(self.at("22:50"), (GREEN, 100))
        self.assertEqual(self.at("23:00"), (GREEN, 20))
        self.open = set()
        self.assertEqual(self.at("23:30"), (RED, 20))
        self.open = {"jogo.exe"}
        self.assertEqual(self.at("23:40"), (GREEN, 20))

    def test_lights_turned_off_stay_off_when_night_begins_or_ends(self):
        rc.quick("toggle")
        self.assertEqual(self.at("23:00"), (OFF, 0))
        rc.quick("toggle")
        self.assertEqual(self.shown(), (RED, 20))
        rc.quick("toggle")
        self.assertEqual(self.at("08:00"), (OFF, 0))
        rc.quick("toggle")
        self.assertEqual(self.shown(), (RED, 100))

    def test_switching_it_on_and_off_works_at_once(self):
        rc.save_auto({})
        self.assertEqual(self.at("23:30"), (RED, 100))
        rc.save_auto({"schedule": NIGHT})
        self.assertEqual(self.at("23:31"), (RED, 20))
        rc.save_auto({})
        self.assertEqual(self.at("23:32"), (RED, 100))

    def test_failed_paint_is_tried_again(self):
        with mock.patch.object(rc, "restore_look", side_effect=OSError("caiu")), self.assertRaises(OSError):
            self.at("23:00")
        self.assertEqual(self.at("23:01"), (RED, 20))

    def test_brightness_chosen_at_night_is_only_for_tonight(self):
        """Pela tela, pelo celular, pela IA ou pelo atalho: muda na hora e, de manhã, volta o brilho do dia."""
        body = {"colors": [RED], "ui": {"effect": "static"}}
        ways = {"tela": lambda: self.post("/api/apply", dict(body, brightness=50)),
                "prévia": lambda: self.post("/api/preview", dict(body, brightness=50)),
                "tela com efeito": lambda: self.post("/api/effect", dict(body, on=True, persist=True, kind="static", brightness=50)),
                "celular": lambda: self.phone({"brightness": 50}),
                "IA": lambda: self.post("/api/claude", {"brightness": 50, "keep": True}),
                "atalho": lambda: rc.quick("brightness", 50)}
        for name, change in ways.items():
            with self.subTest(name):
                self.clean()
                rc.apply(rc.parse_colors(RED), 100, ui={"effect": "static"})
                self.assertEqual(self.at("23:00"), (RED, 20))
                self.assertEqual(self.state()["last"]["brightness"], 20)   # o controle da tela mostra o que está valendo
                change()
                self.assertEqual(self.shown(), (RED, 50))
                rc._lights["preview"] = 0.0
                self.assertEqual(self.at("23:10"), (RED, 50))
                self.assertEqual((self.saved(), self.state()["last"]["brightness"]), (([RED], 100), 50))
                self.assertEqual(self.at("08:00"), (RED, 100))

    def test_shortcut_starts_from_what_is_shown(self):
        self.at("23:00")
        rc.quick("dimmer")
        self.assertEqual(self.shown(), (RED, 10))

    def test_screen_knows_when_it_ends(self):
        self.assertIsNone(self.state()["night"])
        self.at("23:00")
        self.assertEqual(self.state()["night"], "08:00")


class TestOtherSchedules(Clock):
    def test_brightness_without_an_end_is_kept_until_someone_changes_it(self):
        rc.save_auto({"schedule": [{"time": "22:00", "action": "brightness", "value": 30}]})
        self.assertEqual(self.at("22:00"), (RED, 30))
        rc.restore_look()
        self.assertEqual(self.shown(), (RED, 30))
        rc.quick("brightness", 70)
        self.assertEqual((self.shown(), self.saved()), ((RED, 70), ([RED], 70)))

    def test_going_back_to_the_saved_look_at_an_hour(self):
        rc.save_auto({"schedule": [{"time": "18:00", "action": "restore"}]})
        rc.quick("toggle")
        self.assertEqual(self.at("18:00"), (RED, 100))

    def test_hour_that_came_during_a_game_runs_when_it_closes(self):
        rc.save_auto({"schedule": [{"time": "23:00", "action": "off"}], "games": [{"process": "jogo.exe", "preset": "Verde"}]})
        self.open = {"jogo.exe"}
        self.at("22:00")
        self.assertEqual(self.at("23:00"), (GREEN, 100))
        self.open = set()
        self.assertEqual(self.at("23:40"), (OFF, 0))


class TestDuringGame(Clock):
    def setUp(self):
        super().setUp()
        rc.save_auto({"games": [{"process": "jogo.exe", "preset": "Verde"}]})
        self.open = {"jogo.exe"}
        self.assertEqual(self.at("15:00"), (GREEN, 100))

    def close(self):
        self.open = set()
        return self.at("16:00")

    def test_shortcuts_keep_the_game_colors(self):
        rc.quick("dimmer")
        self.assertEqual(self.shown(), (GREEN, 90))
        rc.quick("effect", "static")
        self.assertEqual(self.shown(), (GREEN, 90))
        rc.quick("toggle")
        rc.quick("toggle")
        self.assertEqual(self.shown(), (GREEN, 90))
        self.phone({"brightness": 60})
        self.assertEqual(self.shown(), (GREEN, 60))
        self.assertEqual(self.saved(), ([RED], 60))   # as cores do jogo não viram as da pessoa
        self.assertEqual(self.close(), (RED, 60))

    def test_colors_chosen_during_the_game_win(self):
        for name, choose in (("atalho", lambda: rc.quick("preset", "Azul")),
                             ("tela", lambda: self.post("/api/apply", {"colors": [BLUE], "brightness": 100, "ui": {}}))):
            with self.subTest(name):
                choose()
                rc.restore_look()   # o G HUB reabriu, a lista mudou...
                self.assertEqual(self.shown(), (BLUE, 100))
                self.assertEqual(self.close(), (BLUE, 100))
                self.open = {"jogo.exe"}
                self.assertEqual(self.at("17:00"), (GREEN, 100))   # na próxima vez o jogo volta a mandar

    def test_failed_return_is_tried_again(self):
        self.open = set()
        with mock.patch.object(rc, "apply_saved", side_effect=OSError("caiu")), self.assertRaises(OSError):
            self.at("16:00")
        self.assertEqual(self.at("16:00"), (RED, 100))


class TestEffectThread(Clock):
    def test_effects_started_together_leave_only_one(self):
        real = rc.stop_effect

        def slow_stop():   # os 8 chegam juntos ao mesmo ponto
            real()
            time.sleep(0.03)
        self.p3.append(mock.patch.object(rc, "stop_effect", side_effect=slow_stop))
        self.p3[-1].start()

        def go():
            rc.start_effect(rc.parse_colors(RED), 100, "gradiente", None, 3, kind="respirar", opts={"effect": "respirar"})
        ts = [threading.Thread(target=go) for _ in range(8)]
        before = set(threading.enumerate())
        for t in ts:
            t.start()
        for t in ts:
            t.join(20)
        running = [t for t in set(threading.enumerate()) - before - set(ts) if "run" in t.name and t.is_alive()]
        self.assertLessEqual(len(running), 1)
        rc.stop_effect()
        for t in running:
            t.join(3)
        self.assertFalse([t for t in running if t.is_alive()], "um efeito ficou rodando sem ninguém para parar")


if __name__ == "__main__":
    unittest.main()
