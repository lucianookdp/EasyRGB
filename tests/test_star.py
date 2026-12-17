"""Aviso da estrela: só depois de 3 dias e de aplicar cores, uma vez só, e nunca no meio de um jogo."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_robustness import Isolated, rc  # noqa: E402

DAY = 86400


class Star(Isolated):
    def setUp(self):
        super().setUp()
        self.saved = (dict(rc._auto), dict(rc._lights))
        rc._auto["game"], rc._lights.update(away=False, off=False)

    def tearDown(self):
        rc._auto.update(self.saved[0])
        rc._lights.update(self.saved[1])
        super().tearDown()

    def test_never_on_first_launch(self):
        self.assertFalse(rc.star_due(1000))   # a primeira consulta só marca o dia
        rc.note_applied()
        self.assertFalse(rc.star_due(1000 + 60))

    def test_needs_three_days_and_an_applied_look(self):
        rc.star_due(1000)
        self.assertFalse(rc.star_due(1000 + 4 * DAY))   # 4 dias, mas nunca aplicou cores
        rc.note_applied()
        self.assertFalse(rc.star_due(1000 + 3 * DAY - 1))
        self.assertTrue(rc.star_due(1000 + 3 * DAY))

    def test_any_answer_closes_it_for_good(self):
        for answer in ("starred", "later"):
            with self.subTest(answer):
                rc._save(rc.HERE / "settings.json", "{}")
                rc.star_due(1000)
                rc.note_applied()
                self.assertTrue(rc.star_due(1000 + 9 * DAY))
                rc.set_star(answer)
                self.assertFalse(rc.star_due(1000 + 400 * DAY))

    def test_not_during_a_game_or_while_away_or_off(self):
        rc.star_due(1000)
        rc.note_applied()
        later = 1000 + 5 * DAY
        for name, put, undo in (("jogo", lambda: rc._auto.update(game={"process": "x.exe"}), lambda: rc._auto.update(game=None)),
                                ("dormindo", lambda: rc._lights.update(away=True), lambda: rc._lights.update(away=False)),
                                ("apagado", lambda: rc._lights.update(off=True), lambda: rc._lights.update(off=False))):
            with self.subTest(name):
                put()
                self.assertFalse(rc.star_due(later))
                undo()
                self.assertTrue(rc.star_due(later))

    def test_bad_values_are_refused_and_settings_survive(self):
        rc.set_ui_lang("en")
        rc.star_due(1000)
        rc.note_applied()
        rc.set_star("later")
        self.assertEqual(rc.ui_lang(), "en")   # a estrela não apaga o idioma salvo
        for bad in (None, "", "yes", 1, "starred "):
            with self.assertRaises(ValueError):
                rc.set_star(bad)
        rc._save(rc.HERE / "settings.json", '{"first_seen": "ontem", "applied": 1, "star": 0}')
        self.assertFalse(rc.star_due(1000 + 9 * DAY))   # valores estranhos: não mostra


if __name__ == "__main__":
    unittest.main()
