"""Recentes: os últimos 20 visuais aplicados, sem repetir, e a rota que devolve um deles."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_robustness import Isolated, rc  # noqa: E402


class HistoryBase(Isolated):
    def put(self, colors, bri=100, ui=None, now=None):
        rc._save(rc.STATE_FILE, json.dumps({"palette": colors, "brightness": bri, "mode": "gradiente", "devices": None,
                                            "overrides": {}, "groups": [], "hw": {}, "ui": ui or {}, "layout": ["a"]}))
        rc.push_history(now)


class History(HistoryBase):
    def test_newest_first_and_capped(self):
        for i in range(30):
            self.put([f"#{i:02X}0000"], now=1000 + i * 100)
        items = rc.history_list()
        self.assertEqual(len(items), rc.HISTORY_MAX)
        self.assertEqual(items[0]["palette"], ["#1D0000"])
        self.assertEqual(items[-1]["palette"], ["#0A0000"])

    def test_repeats_and_quick_double_apply(self):
        self.put(["#FF0000"], now=1000)
        self.put(["#FF0000"], now=1500)   # igual ao do topo: não repete
        self.assertEqual(len(rc.history_list()), 1)
        self.put(["#00FF00"], now=2000)
        self.put(["#00FF00"], bri=80, ui={"effect": "ciclo"}, now=2003)   # Aplicar (cores) e depois o efeito: uma entrada só
        items = rc.history_list()
        self.assertEqual([i["palette"] for i in items], [["#00FF00"], ["#FF0000"]])
        self.assertEqual(items[0]["ui"], {"effect": "ciclo"})

    def test_summary_is_small_and_has_no_device_data(self):
        self.put(["#FF0000", "#00FF00"], ui={"preset": "Fire", "effect": "onda", "pfx": {"3": "musica"}}, now=1000)
        s = rc.history_summary()[0]
        self.assertEqual(set(s), {"t", "palette", "brightness", "preset", "effect"})
        self.assertEqual((s["preset"], s["effect"]), ("Fire", "onda"))

    def test_broken_file_does_not_crash(self):
        for text in ("não é json", "{}", '[1, "x", {"palette": "nao-lista"}, {"palette": ["#FF0000"]}]'):
            rc._save(rc.HERE / "history.json", text)
            self.assertIsInstance(rc.history_list(), list)
            rc.history_summary()
        self.assertEqual(len(rc.history_list()), 1)
        self.put(["#0000FF"], now=5000)   # ainda grava por cima de um arquivo estragado
        self.assertEqual(rc.history_list()[0]["palette"], ["#0000FF"])

    def test_oversized_look_is_skipped(self):
        self.put(["#FF0000"], now=1000)
        rc._save(rc.STATE_FILE, json.dumps({"palette": ["#00FF00"], "hw": {str(i): {"x": "y" * 50} for i in range(900)}}))
        rc.push_history(2000)
        self.assertEqual(rc.history_list()[0]["palette"], ["#FF0000"])

    def test_no_state_no_entry(self):
        rc.push_history(1000)
        self.assertEqual(rc.history_list(), [])

    def test_tray_labels_and_quick_validation(self):
        self.assertEqual(rc.recent_label({"ui": {"preset": "Fire", "effect": "ciclo"}}), "Fire · ciclo")
        self.assertEqual(rc.recent_label({"ui": {"effect": "static"}}, pt=False), "Custom colors")
        self.assertEqual(rc.recent_label({"ui": "lixo"}), "Cores personalizadas")
        self.put(["#FF0000"], now=1000)
        for bad in (5, -1, "0", None, True, 1.5):
            with self.assertRaises(ValueError):
                rc.quick("recent", bad)


class Undo(HistoryBase):
    def test_undo_walks_back_one_step_at_a_time(self):
        applied = []
        for i, c in enumerate(("#111111", "#222222", "#333333")):
            self.put([c], now=1000 + i * 100)
        orig = rc.apply_saved
        rc.apply_saved = lambda L, **k: applied.append(L["palette"])
        self.addCleanup(setattr, rc, "apply_saved", orig)
        rc.undo_look()
        self.assertEqual(applied[-1], ["#222222"])
        self.assertEqual([x["palette"][0] for x in rc.history_list()], ["#222222", "#111111"])
        rc.undo_look()
        self.assertEqual(applied[-1], ["#111111"])
        with self.assertRaises(ValueError):   # sem mais nada para trás
            rc.undo_look()
        self.assertEqual(len(rc.history_list()), 1)

    def test_undo_with_empty_or_broken_history(self):
        with self.assertRaises(ValueError):
            rc.undo_look()
        rc._save(rc._history_file(), "{não é json")
        with self.assertRaises(ValueError):
            rc.undo_look()

    def test_phone_command_is_registered_and_state_reports_it(self):
        import phone
        self.assertIn("back", phone.COMMANDS)
        self.assertNotIn("undo", phone.COMMANDS)   # "Desfazer tudo" nunca chega ao celular
        self.assertFalse(len(rc.history_list()) > 1)
        self.put(["#111111"], now=1000)
        self.put(["#222222"], now=2000)
        self.assertTrue(len(rc.history_list()) > 1)


if __name__ == "__main__":
    unittest.main()
