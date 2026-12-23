"""Apagar as luzes quando o PC dorme (tela bloqueada, suspenso ou monitor desligado). Aparelhos simulados."""
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_core import FakeClient, HAS_LIB, fake_pc  # noqa: E402
from test_robustness import Isolated, rc  # noqa: E402

RED, BLACK = (255, 0, 0), (0, 0, 0)


@unittest.skipUnless(HAS_LIB, "precisa da biblioteca openrgb-python")
class TestSleep(Isolated):
    def setUp(self):
        super().setUp()
        self.devs = fake_pc()
        self.more = [mock.patch.object(rc, "client", return_value=FakeClient(self.devs)),
                     mock.patch.object(rc, "openrgb_running", return_value=True)]
        for p in self.more:
            p.start()
        self.reset()
        rc.apply([RED], 100)

    def tearDown(self):
        rc.stop_effect()
        self.reset()
        for p in self.more:
            p.stop()
        super().tearDown()

    def reset(self):
        rc._away.clear()
        rc._last.clear()
        rc._lights.update(off=False, preview=0.0, keep=0.0, idle=False, away=False)
        rc._auto.update(game=None, fired={})

    def power(self, reason, away):
        th = rc.power_event(reason, away, retry=0.01)
        if th:
            th.join(5)

    def colors(self):
        out = set()   # o que cada aparelho mostra agora: a última pintura ou o apagar
        for d in self.devs:
            last = next(c for c in reversed(d.calls) if c[0] in ("colors", "off"))
            out |= {BLACK} if last[0] == "off" else set(last[1])
        return out

    def test_off_and_back_waits_for_every_reason(self):
        self.assertEqual(self.colors(), {RED})
        self.power("display", True)
        self.power("lock", True)
        self.assertEqual(self.colors(), {BLACK})
        self.power("display", False)   # ainda bloqueado
        self.assertEqual(self.colors(), {BLACK})
        self.power("lock", False)
        self.assertEqual(self.colors(), {RED})

    def test_unlock_clears_a_lost_wake_notice(self):
        self.power("display", True)
        self.power("lock", False)
        self.assertEqual(self.colors(), {RED})

    def test_manual_off_stays_off(self):
        rc.quick("toggle")
        self.power("sleep", True)
        self.power("sleep", False)
        self.assertTrue(rc._lights["off"])
        self.assertEqual(self.colors(), {BLACK})

    def test_option_off_does_nothing(self):
        rc.save_auto({"sleep_off": False})
        self.assertFalse(rc.load_auto()["sleep_off"])
        self.power("lock", True)
        self.assertEqual(self.colors(), {RED})

    def test_on_by_default(self):
        self.assertTrue(rc.load_auto()["sleep_off"])
        self.assertTrue(rc.save_auto({})["sleep_off"])

    def test_preview_and_schedule_dim_come_back_exactly(self):
        rc.run_schedule({"action": "brightness", "value": 50})
        before = self.colors()
        rc._lights["preview"] = time.time()
        self.power("lock", True)
        self.power("lock", False)
        self.assertEqual(self.colors(), before)

    def test_game_and_schedule_while_away_paint_only_on_wake(self):
        rc.save_auto({"games": [{"process": "cs2.exe", "preset": "Matrix"}]})
        self.power("lock", True)
        with mock.patch.object(rc, "running_processes", return_value={"cs2.exe"}), \
                mock.patch.object(rc, "layout_tick"), mock.patch.object(rc, "heartbeat"):
            rc.auto_tick()
        self.assertEqual(rc._auto["game"]["process"], "cs2.exe")
        self.assertEqual(self.colors(), {BLACK})
        self.power("lock", False)
        self.assertNotIn(RED, self.colors())
        self.assertNotEqual(self.colors(), {BLACK})
        self.power("lock", True)
        rc.run_schedule({"action": "off"})
        self.power("lock", False)
        self.assertEqual(self.colors(), {BLACK})

    def test_nothing_repaints_while_away(self):
        self.power("lock", True)
        rc.restore_look()
        rc.vendor_keepalive(force=True)
        rc.apply_saved()
        self.assertEqual(self.colors(), {BLACK})

    def test_wake_retries_while_the_device_list_is_empty(self):
        self.power("sleep", True)
        real, calls = rc.apply, []

        def flaky(*a, **k):
            calls.append(1)
            return [] if len(calls) == 1 else real(*a, **k)
        with mock.patch.object(rc, "apply", side_effect=flaky):
            self.power("sleep", False)
        self.assertEqual(self.colors(), {RED})

    def test_a_device_found_while_away_gets_its_effect_on_wake(self):
        """O app abriu com o monitor desligado (ou a tela bloqueada) e o OpenRGB só achou o teclado depois."""
        pc, client = self.devs, rc.client()
        client.comms = mock.MagicMock()
        rc.apply_saved({"palette": ["#FF0000"], "layout": rc.layout_of(pc), "ui": {"pfx": {"3": "onda"}}}, persist=True)
        rc.stop_effect()
        self.reset()
        self.power("display", True)
        client.devices = pc[:3]
        rc.apply_saved()
        client.devices = pc
        self.assertTrue(rc.layout_tick())
        self.assertEqual(self.colors(), {BLACK})
        self.power("display", False)
        self.assertEqual(rc.shown_look()["ui"]["pfx"], {"3": "onda"})
        self.assertTrue(rc._effect["on"] and rc._effect["thread"].is_alive())

    def test_a_color_being_tested_survives_a_change_in_the_dark(self):
        rc.apply_saved({"palette": ["#FF0000"]}, persist=True)
        rc.apply([(0, 0, 255)], 100, persist=False)
        rc._lights["preview"] = time.time()
        self.power("lock", True)
        rc.restore_look()   # a lista de aparelhos mudou ou o G HUB reabriu
        self.assertEqual(self.colors(), {BLACK})
        self.power("lock", False)
        self.assertEqual(self.colors(), {(0, 0, 255)})
        self.assertTrue(rc._lights["preview"])

    def test_effect_pauses_and_resumes(self):
        rc.start_effect([RED], 100, "gradiente", None, 5, kind="ciclo")
        time.sleep(0.4)
        self.power("lock", True)
        time.sleep(0.4)
        self.assertEqual(self.colors(), {BLACK})
        self.power("lock", False)
        time.sleep(0.8)
        self.assertNotEqual(self.colors(), {BLACK})
        self.assertTrue(rc._effect["thread"].is_alive())


@unittest.skipUnless(os.name == "nt", "só Windows")
class TestPowerWindow(unittest.TestCase):
    """A janela escondida de verdade: registra os avisos e entende as mensagens do Windows."""

    def test_registers_and_translates_messages(self):
        import ctypes
        seen = []
        box = rc.start_power_watch(lambda reason, away: seen.append((reason, away)))
        self.assertTrue(box["hwnd"] and box["display"] and box["lock"], box)
        send = ctypes.WinDLL("user32").SendMessageW
        send.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        for msg, wp in ((0x218, 4), (0x218, 0x12), (0x2B1, 7), (0x2B1, 8)):
            send(box["hwnd"], msg, wp, 0)
        for want in (("sleep", True), ("sleep", False), ("lock", True), ("lock", False)):
            self.assertIn(want, seen)
        for _ in range(50):   # o Windows manda o estado do monitor (ligado ou não) logo depois do registro
            if "display" in dict(seen):
                break
            time.sleep(0.1)
        self.assertIn("display", dict(seen))


if __name__ == "__main__":
    unittest.main()
