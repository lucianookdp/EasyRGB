"""Capa do jogo no modo jogo: lê só a imagem que a Steam já guarda, só pelo número do jogo, e nada sai da pasta."""
import io
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_robustness import Isolated, rc  # noqa: E402

import automation  # noqa: E402
import games  # noqa: E402

try:
    from PIL import Image
except ImportError:
    Image = None


def jpg(color=(255, 0, 0)):
    out = io.BytesIO()
    Image.new("RGB", (60, 30), color).save(out, "JPEG")
    return out.getvalue()


def steam_tree(root, appid="730", name="header.jpg", data=None):
    d = Path(root) / "appcache" / "librarycache" / appid
    d.mkdir(parents=True)
    (d / name).write_bytes(data if data is not None else jpg())
    return d


class Covers(Isolated):
    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp())
        automation._cover_cache.clear()

    def test_cover_file_order_and_missing(self):
        d = steam_tree(self.root, "1", "library_hero.jpg")
        self.assertEqual(games.cover_file("1", self.root), d / "library_hero.jpg")
        (d / "header.jpg").write_bytes(jpg())
        self.assertEqual(games.cover_file("1", self.root), d / "header.jpg")   # header ganha da hero
        self.assertIsNone(games.cover_file("2", self.root))

    def test_each_image_in_its_own_folder(self):
        """A Steam passou a guardar cada imagem numa subpasta de nome sorteado, e com outros nomes de arquivo."""
        capsule = steam_tree(self.root, "379430/3c01", "library_capsule.jpg") / "library_capsule.jpg"
        self.assertEqual(games.cover_file("379430", self.root), capsule)
        new, old = (steam_tree(self.root, f"379430/{n}", "library_header.jpg") / "library_header.jpg" for n in ("a1", "b2"))
        os.utime(old, (1, 1))
        self.assertEqual(games.cover_file("379430", self.root), new)   # a capa trocou: vale a mais recente

    def test_game_without_a_cover_does_not_offer_its_colors(self):
        steam_tree(self.root, "1")
        rows = []
        for name, appid in (("Com capa", "1"), ("Sem capa", "2")):
            (self.root / name).mkdir()
            (self.root / name / f"{appid}.exe").write_bytes(b"x")
            rows.append((name, self.root / name, "Steam", appid))
        self.addCleanup(games._cache.update, dict(games._cache))
        with mock.patch.object(games, "steam_root", return_value=self.root), mock.patch.object(games, "steam_games", lambda: rows), \
             mock.patch.multiple(games, folder_games=list, registry_games=list, epic_games=list):
            found = games.find_games(force=True)
        self.assertEqual([(g["name"], g.get("steam")) for g in found], [("Com capa", "1"), ("Sem capa", None)])

    def test_appid_must_be_digits_only(self):
        steam_tree(self.root, "730")
        (self.root / "segredo.jpg").write_bytes(jpg())
        for bad in ("../../segredo", "..\\730", "73 0", "730/", "", None, 730, "7" * 13, "٣٣", "7.3"):
            with self.subTest(bad):
                self.assertIsNone(games.cover_file(bad, self.root))

    def test_colors_come_from_the_cover_and_are_cached(self):
        steam_tree(self.root, "730", data=jpg((255, 0, 0)))
        with mock.patch.object(games, "steam_root", return_value=self.root):
            c = rc.game_cover_colors("730")
            self.assertTrue(c and c[0].startswith("#FF"))
            (self.root / "appcache" / "librarycache" / "730" / "header.jpg").write_bytes(b"lixo")
            self.assertEqual(rc.game_cover_colors("730"), c)   # já calculado: não lê de novo
            self.assertIsNone(rc.game_cover_colors("999"))

    def test_broken_cover_gives_none_not_a_crash(self):
        steam_tree(self.root, "5", data=b"isto nao e imagem")
        with mock.patch.object(games, "steam_root", return_value=self.root):
            self.assertIsNone(rc.game_cover_colors("5"))

    def test_rule_colors(self):
        steam_tree(self.root, "730", data=jpg((0, 0, 255)))
        with mock.patch.object(games, "steam_root", return_value=self.root):
            blue = rc.rule_look({"preset": "@capa", "steam": "730"})["palette"]
            self.assertTrue(blue and blue[0].startswith("#0"))
            self.assertIsNone(rc.rule_look({"preset": "@capa"}))            # sem número da Steam
            self.assertIsNone(rc.rule_look({"preset": "@capa", "steam": "../x"}))
        self.assertTrue(rc.rule_look({"preset": "Fogo"}))                  # preset normal continua igual
        self.assertFalse(rc.rule_look({"preset": "não existe"}))

    def test_save_auto_keeps_only_a_numeric_steam_id(self):
        out = rc.save_auto({"games": [{"process": "a.exe", "preset": "@capa", "steam": "730"},
                                      {"process": "b.exe", "preset": "@capa", "steam": "../../x"},
                                      {"process": "c.exe", "preset": "Fogo", "steam": 12345}]})
        self.assertEqual([g.get("steam") for g in out["games"]], ["730", None, "12345"])

    def test_steam_manifest_gives_the_id(self):
        apps = Path(tempfile.mkdtemp()) / "Steam"
        (apps / "steamapps" / "common" / "Jogo").mkdir(parents=True)
        (apps / "steamapps" / "appmanifest_730.acf").write_text('"AppState"\n{\n "name" "Jogo X"\n "installdir" "Jogo"\n}', encoding="utf-8")
        with mock.patch.object(games, "steam_root", return_value=apps):
            self.assertEqual([(n, a) for n, _, _, a in games.steam_games()], [("Jogo X", "730")])

    def test_cover_route_serves_images_only(self):
        steam_tree(self.root, "730")
        steam_tree(self.root, "731", data=b"<html>nao sou imagem</html>")
        srv = rc.Server(("127.0.0.1", 0), rc.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def get(path):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}{path}", timeout=10) as r:
                    return r.status, r.headers.get("Content-Type"), r.read()
            except urllib.error.HTTPError as e:
                return e.code, None, b""
        with mock.patch.object(games, "steam_root", return_value=self.root):
            code, ctype, data = get("/api/cover/730")
            self.assertEqual((code, ctype.split(";")[0], data[:3]), (200, "image/jpeg", b"\xff\xd8\xff"))
            self.assertEqual(get("/api/cover/731")[0], 404)       # não é imagem
            for bad in ("/api/cover/..%5C730", "/api/cover/abc", "/api/cover/", "/api/cover/999"):
                self.assertEqual(get(bad)[0], 404, bad)


if __name__ == "__main__":
    unittest.main()
