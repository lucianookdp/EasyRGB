"""Efeito "Capa do álbum": cores da capa que está tocando. Nada aqui lê a mídia real nem mexe nas luzes."""
import base64
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_core import FakeClient, HAS_LIB, fake_pc  # noqa: E402
from test_image import Image, picture  # noqa: E402
from test_robustness import Isolated, rc  # noqa: E402


class FakeReader:
    """Faz o papel do PowerShell: entrega as linhas e fica "aberto" até ser fechado."""

    def __init__(self, *lines):
        self.lines, self.dead = list(lines), False

    @property
    def stdout(self):
        yield from self.lines
        while not self.dead:
            time.sleep(0.01)

    def poll(self):
        return 0 if self.dead else None

    def kill(self):
        self.dead = True


def line(color):
    return base64.b64encode(picture((color, 60))) + b"\r\n"


@unittest.skipUnless(Image and HAS_LIB, "precisa do Pillow e do openrgb-python")
class TestCover(Isolated):
    def setUp(self):
        super().setUp()
        rc._media.update(proc=None, used=0.0, retry=0.0, fails=0, colors=None, gone=None)

    def tearDown(self):
        rc.stop_effect()
        rc.stop_media()
        super().tearDown()

    def wait(self, check):
        for _ in range(200):
            if check():
                return True
            time.sleep(0.02)
        return False

    def test_lines_from_the_reader(self):
        self.assertEqual(len(rc.cover_palette(line((0, 0, 255)))), 3)
        for bad in (b"\r\n", b"", b"nada!!\r\n", base64.b64encode(b"lixo"), line((90, 90, 90))):
            self.assertIsNone(rc.cover_palette(bad), bad[:20])

    def test_fade_is_gradual_and_arrives(self):
        state, cols = {}, [(255, 0, 0)]
        first = rc.cover_fade([(0, 0, 255)], cols, state, 0, 0.2)[0]
        self.assertTrue(150 < first[0] < 255 and 0 < first[2] < 100, first)
        for _ in range(60):
            last = rc.cover_fade([(0, 0, 255)], cols, state, 0, 0.2)[0]
        self.assertEqual(last, (0, 0, 255))

    def test_reader_starts_once_and_closes_when_unused(self):
        reader = FakeReader(line((0, 0, 255)))
        with mock.patch.object(rc, "_spawn_media", return_value=reader) as spawn, \
                mock.patch.object(rc, "MEDIA_IDLE", 0.3):
            rc.media_colors()
            self.assertTrue(self.wait(lambda: rc.media_colors()))
            self.assertEqual(spawn.call_count, 1)
            self.assertTrue(self.wait(lambda: reader.dead))
        self.assertIsNone(rc._media["proc"])

    def test_missing_powershell_does_not_break_or_insist(self):
        with mock.patch.object(rc, "_spawn_media", side_effect=OSError("sem powershell")) as spawn:
            self.assertIsNone(rc.media_colors())
            self.assertIsNone(rc.media_colors())
        self.assertEqual(spawn.call_count, 1)

    def test_reader_that_keeps_dying_waits_longer(self):
        waits = []
        for _ in range(6):
            rc._media_failed()
            waits.append(round(rc._media["retry"] - time.time()))
        self.assertEqual(waits, [30, 60, 120, 240, 300, 300])

    def test_gap_between_songs_keeps_the_cover(self):
        a, b, now = [(0, 0, 255)], [(0, 255, 0)], [1000.0]
        with mock.patch.object(rc.time, "time", side_effect=lambda: now[0]), \
                mock.patch.object(rc, "_spawn_media", return_value=None):
            self.assertIsNone(rc.media_colors())   # nada tocando desde o começo
            rc.media_line(a)
            rc.media_line(None)
            now[0] += 3
            self.assertEqual(rc.media_colors(), a)
            rc.media_line(b)
            self.assertEqual(rc.media_colors(), b)
            rc.media_line(None)
            now[0] += rc.MEDIA_GRACE
            self.assertIsNone(rc.media_colors())

    def test_effect_follows_the_cover_then_goes_back(self):
        devs = fake_pc()
        cover = {"now": [(0, 0, 255)]}
        with mock.patch.object(rc, "client", return_value=FakeClient(devs)), \
                mock.patch.object(rc, "media_colors", side_effect=lambda: cover["now"]):
            def shows(color):
                sent = [c for c in devs[1].calls if c[0] == "colors"]
                return bool(sent) and set(sent[-1][1]) == {color}
            rc.start_effect([(255, 0, 0)], 100, "gradiente", None, 3, kind="capa")
            self.assertTrue(self.wait(lambda: shows((0, 0, 255))))
            cover["now"] = None
            self.assertTrue(self.wait(lambda: shows((255, 0, 0))))

    def test_saved_and_listed_like_other_effects(self):
        import mcp_server
        self.assertIn("capa", rc.EFFECTS)
        self.assertIn("capa", mcp_server.EFFECTS)
        self.assertTrue(rc.has_animation({"effect": "capa"}))


if __name__ == "__main__":
    unittest.main()
