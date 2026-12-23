"""Cores do papel de parede: a prévia do Wallpaper Engine vem só da pasta do projeto."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import rgb_controller as rc  # noqa: E402


def make(root, preview="preview.gif", present=True):
    proj = Path(root) / "workshop" / "123"
    proj.mkdir(parents=True)
    (proj / "project.json").write_text(json.dumps({"preview": preview}), encoding="utf-8")
    if present:
        (proj / "preview.gif").write_bytes(b"GIF89a")
    cfg = Path(root) / "config.json"
    cfg.write_text(json.dumps({"?installdirectory": "x", "user": {"general": {"wallpaperconfig": {
        "selectedwallpapers": {"Monitor0": {"file": str(proj / "scene.pkg")}}}}}}), encoding="utf-8")
    return cfg, proj


class Wallpaper(unittest.TestCase):
    def test_engine_preview_is_found(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, proj = make(d)
            self.assertEqual(rc.we_preview(cfg), (proj / "preview.gif").resolve())

    def test_preview_outside_project_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "secret.png").write_bytes(b"x")
            cfg, _ = make(d, preview="../../secret.png")
            self.assertIsNone(rc.we_preview(cfg))

    def test_missing_or_broken_files_give_none(self):
        with tempfile.TemporaryDirectory() as d:
            cfg, _ = make(d, present=False)
            self.assertIsNone(rc.we_preview(cfg))
            cfg.write_text("{ nao e json", encoding="utf-8")
            self.assertIsNone(rc.we_preview(cfg))
            self.assertIsNone(rc.we_preview(Path(d) / "nao-existe.json"))


class Source(unittest.TestCase):
    def test_source_choice(self):
        from unittest import mock
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        red = Path(tmp.name) / "p.png"
        from PIL import Image
        Image.new("RGB", (40, 40), (255, 0, 0)).save(red)
        with mock.patch.object(rc, "_we_config", return_value=Path("x")), mock.patch.object(rc, "we_preview", return_value=red):
            self.assertEqual(rc.wallpaper_colors(source="auto")[1], "engine")
            self.assertEqual(rc.wallpaper_colors(source="engine")[1], "engine")
        with mock.patch.object(rc, "_we_config", return_value=None):
            with self.assertRaises(ValueError):   # pediu o dele e ele não está aberto: avisa, não troca em silêncio
                rc.wallpaper_colors(source="engine")
        with mock.patch.object(rc, "_we_config", side_effect=AssertionError("não deve nem procurar")):
            self.assertEqual(rc.wallpaper_colors(source="windows")[1], "windows")

    def test_source_is_validated(self):
        for body, want in (({}, "auto"), ({"source": "engine"}, "engine"), ({"source": "windows"}, "windows"),
                           ({"source": "x"}, "auto"), ({"source": 3}, "auto")):
            self.assertEqual(rc._wp_source(body), want)


if __name__ == "__main__":
    unittest.main()
