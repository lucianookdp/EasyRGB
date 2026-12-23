"""Relatório de suporte: sem nome de usuário nem pastas, e só pela janela do app."""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_robustness import Isolated, rc  # noqa: E402


class Report(Isolated):
    def test_redact_removes_user_and_paths(self):
        home = str(Path.home())
        user = os.environ.get("USERNAME", "zzuser")
        text = f"erro em {home}\\AppData\\x.log e {home.replace(chr(92), '/')}/y e C:\\Users\\Outra Pessoa\\z, user={user}"
        out = rc.redact(text)
        self.assertNotIn(home, out)
        self.assertNotIn("Outra", out)
        if len(user) >= 3:
            self.assertNotIn(user.lower(), out.lower())
        self.assertIn("<home>", out)

    def test_redact_leaves_normal_text(self):
        self.assertEqual(rc.redact("Teclado Logitech G512 ok"), "Teclado Logitech G512 ok")

    def test_support_report_is_clean_and_small(self):
        rep = {"easyrgb": "1.4.0", "windows": f"Windows em {Path.home()}", "devices": [{"name": "Teclado"}],
               "log_tail": [f"ERRO ao abrir {Path.home()}\\a.txt", "tudo certo"], "diag_tail": ["x falhou"], "token": "SEGREDO"}
        with mock.patch.object(rc, "diagnostics", return_value=rep):
            out = rc.support_report()
        self.assertNotIn(str(Path.home()), out)
        self.assertNotIn("SEGREDO", out)            # só entram os campos da lista
        self.assertIn("ERRO ao abrir", out)
        self.assertNotIn("tudo certo", out)         # linhas normais do log ficam de fora
        self.assertLess(len(out), 20000)

    def test_diagnostics_command_hides_the_user_too(self):
        rep = {"easyrgb": "1.4.0", "autostart_task": f"{Path.home()}\\EasyRGB\\EasyRGB.exe", "log_tail": [f"ERRO em {Path.home()}\\a.txt"]}
        with mock.patch.object(rc, "diagnostics", return_value=rep), redirect_stdout(io.StringIO()) as out:
            rc.cli(["diagnostico"])
        shown, saved = out.getvalue().split("\nFull report")[0], (rc.HERE / "diagnostico.json").read_text(encoding="utf-8")
        for text in (shown, saved):
            self.assertIn("<home>", text)
            self.assertNotIn(Path.home().name.lower(), text.lower())
        self.assertEqual(json.loads(saved)["log_tail"], ["ERRO em <home>\\a.txt"])   # continua sendo um JSON

    def test_report_makes_no_internet_check(self):
        with mock.patch.object(rc, "check_update", side_effect=AssertionError("foi à internet")):
            rep = rc.diagnostics(update=False)
        self.assertNotIn("update", rep)

    def test_open_external_only_accepts_project_links(self):
        ok = ["https://github.com/lucianookdp/EasyRGB", "https://github.com/lucianookdp/EasyRGB/issues/new?template=hardware-test.yml",
              "https://github.com/lucianookdp/EasyRGB/releases/latest", "ms-settings:network-status",   # a rede do Windows, para o celular
              "https://openrgb.org/devices.html"]   # a lista de aparelhos compatíveis, na ajuda de quando nada aparece
        bad = ["http://github.com/lucianookdp/EasyRGB", "https://github.com/lucianookdp/EasyRGB-evil", "https://github.com/lucianookdp/EasyRGBx/a",
               "https://evil.example/https://github.com/lucianookdp/EasyRGB", "https://github.com.evil.example/lucianookdp/EasyRGB",
               "file:///C:/Windows/System32/calc.exe", "https://openrgb.org/", "https://openrgb.org/devices.html?x", "javascript:alert(1)", "ms-settings:privacy", "ms-settings:network-status x", "https://github.com/lucianookdp/EasyRGB x", "", None, 5, "https://github.com/lucianookdp/EasyRGB/" + "a" * 400]
        with mock.patch.object(rc.webbrowser, "open") as op:
            for u in ok:
                rc.open_external(u)
            self.assertEqual(op.call_count, len(ok))
            for u in bad:
                with self.subTest(u), self.assertRaises(ValueError):
                    rc.open_external(u)
            self.assertEqual(op.call_count, len(ok))

    def test_phone_server_has_no_desktop_routes(self):
        src = (Path(__file__).resolve().parent.parent / "app" / "phone.py").read_text(encoding="utf-8")
        for word in ("report", "history", "cover", "star", "wallpaper", "/api/", "settings", "import", "export"):
            with self.subTest(word):
                self.assertNotIn(f'route == "{word}', src)
                self.assertNotIn(f'"{word}"', src.replace('"star"', "").replace('"import"', "")) if word in ("report", "history", "cover", "wallpaper") else None


if __name__ == "__main__":
    unittest.main()
