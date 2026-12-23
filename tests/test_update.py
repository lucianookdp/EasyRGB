"""Atualização do EasyRGB.exe (troca tudo ou volta à versão anterior) e conferência do que é baixado."""
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_robustness import APP, FakeDownload, Isolated, rc  # noqa: E402

import updater  # noqa: E402

ROOT = APP.parent
SYS32 = Path(r"C:\Windows\System32")


def zip_of(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


class TestExeUpdate(Isolated):
    """O pacote baixado é conferido antes de qualquer arquivo do programa mudar."""

    def setUp(self):
        super().setUp()
        self.dst = self.tmp / "EasyRGB"
        self.dst.mkdir()
        self.data = zip_of({"EasyRGB/EasyRGB.exe": "novo", "EasyRGB/_internal/a.dll": "novo", "EasyRGB/app/": "",
                            "EasyRGB/OpenRGB/OpenRGB.exe": "x", "EasyRGB/download/PawnIO_setup.exe": "x"})
        self.info = {"available": True, "can_install": True, "latest": "9.9.9",
                     "url": f"https://github.com/{rc.REPO}/releases/download/v9.9.9/EasyRGB-windows.zip",
                     "digest": "sha256:" + hashlib.sha256(self.data).hexdigest()}
        self.p2 = [mock.patch.object(rc, "ROOT", self.dst), mock.patch.object(rc, "FROZEN", True),
                   mock.patch.object(rc, "check_update", return_value=self.info),
                   mock.patch.object(updater, "_run_after_exit")]
        for x in self.p2:
            x.start()

    def tearDown(self):
        for x in self.p2:
            x.stop()
        super().tearDown()

    def test_good_download_is_prepared_next_to_the_app(self):
        """Na mesma pasta (e disco) do programa: a troca é só renomear, e o que não muda nem é extraído."""
        with mock.patch("urllib.request.urlopen", return_value=FakeDownload(self.data)):
            self.assertEqual(rc.install_update(), {"ok": True, "version": "9.9.9"})
        script = updater._run_after_exit.call_args[0][1]
        self.assertEqual(script.parent.parent, self.dst)
        self.assertEqual(sorted(p.name for p in (script.parent / "new" / "EasyRGB").iterdir()), ["EasyRGB.exe", "_internal"])

    def test_wrong_or_cut_download_changes_nothing(self):
        other = zip_of({"EasyRGB/EasyRGB.exe": "outro"})
        cut = FakeDownload(self.data[:-30], length=len(self.data))
        for name, resp, digest in (("outro arquivo", FakeDownload(other), self.info["digest"]),
                                   ("cortado, sem hash publicado", cut, None)):
            with self.subTest(name), mock.patch("urllib.request.urlopen", return_value=resp):
                self.info["digest"] = digest
                with self.assertRaises(RuntimeError):
                    rc.install_update()
                updater._run_after_exit.assert_not_called()
                self.assertEqual(list(self.dst.iterdir()), [], "sobrou algo da atualização")

    def test_screen_sees_the_progress(self):
        seen, sent = [], io.BytesIO(self.data)

        class Slow(FakeDownload):
            def read(self, n=-1):
                seen.append(updater.status(rc)["progress"])
                return sent.read(len(self.b.getvalue()) // 4 + 1)
        with mock.patch("urllib.request.urlopen", return_value=Slow(self.data)):
            rc.install_update()
        self.assertEqual(seen[0], 0)
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(seen[-1], 100)
        self.assertIsNone(updater.status(rc)["progress"])

    def test_two_clicks_run_one_update(self):
        inside, go = threading.Event(), threading.Event()

        class Held(FakeDownload):
            def read(self, n=-1):
                inside.set()
                go.wait(5)
                return super().read(n)
        with mock.patch("urllib.request.urlopen", return_value=Held(self.data)):
            t = threading.Thread(target=rc.install_update)
            t.start()
            try:
                self.assertTrue(inside.wait(5))
                with self.assertRaises(RuntimeError):
                    rc.install_update()
            finally:
                go.set()
                t.join(5)
        updater._run_after_exit.assert_called_once()

    def test_github_answer_brings_the_hash(self):
        rel = {"tag_name": "v99.0.0", "html_url": "u", "assets": [
            {"name": "EasyRGB-windows.zip", "browser_download_url": "z", "digest": "sha256:ab"}]}
        with mock.patch("urllib.request.urlopen", return_value=FakeDownload(json.dumps(rel).encode())):
            info = updater.check(rc, force=True)
        updater._state.update(t=0.0, v=None)
        self.assertEqual((info["url"], info["digest"]), ("z", "sha256:ab"))


@unittest.skipUnless(sys.platform == "win32" and (SYS32 / "PING.EXE").exists(), "só no Windows")
class TestSwapScript(unittest.TestCase):
    """O script de verdade, no PowerShell, numa pasta temporária com um programa falso aberto."""
    # o programa falso é de console: reaberto do jeito normal, a janela dele apareceria por cima do jogo de quem roda os testes
    START = "[Diagnostics.Process]::Start("
    HIDDEN = """function Start-Hidden($a) {
  $i = [Diagnostics.ProcessStartInfo]::new($a[0], $a[1]); $i.UseShellExecute = $false; $i.CreateNoWindow = $true
  [Diagnostics.Process]::Start($i)
}
"""

    def setUp(self):
        self.dst = Path(tempfile.mkdtemp()).resolve() / "O'Brien [1]"
        self.new = self.dst / "easyrgb-update-x" / "new" / "EasyRGB"
        for base, tag, exe in ((self.dst, "velho", "PING.EXE"), (self.new, "novo", "where.exe")):
            (base / "_internal").mkdir(parents=True)
            shutil.copyfile(SYS32 / exe, base / "EasyRGB.exe")
            (base / "_internal" / "base.dll").write_text(tag, encoding="utf-8")
            (base / "README.md").write_text(tag, encoding="utf-8")
        (self.dst / "_internal" / "so-na-velha.dll").write_text("x", encoding="utf-8")
        (self.dst / "app").mkdir()
        (self.dst / "app" / "last_state.json").write_text("meu", encoding="utf-8")
        self.ps = [mock.patch.object(rc, "ROOT", self.dst), mock.patch.object(rc, "HERE", self.dst / "app")]
        for p in self.ps:
            p.start()
        # um app de IA com o "EasyRGB.exe --mcp" aberto
        self.mcp = subprocess.Popen([str(self.dst / "EasyRGB.exe"), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL,
                                    creationflags=subprocess.CREATE_NO_WINDOW)

    def tearDown(self):
        for p in self.ps:
            p.stop()
        self.mcp.kill()
        self.mcp.wait()
        for _ in range(50):   # o programa que o script abriu ainda pode estar fechando
            shutil.rmtree(self.dst.parent, ignore_errors=True)
            if not self.dst.parent.exists():
                break
            time.sleep(0.1)

    def swap(self, tries):
        gone = subprocess.Popen(["cmd", "/c", "exit"], creationflags=subprocess.CREATE_NO_WINDOW)
        gone.wait()
        f = self.new.parent.parent / "atualizar.ps1"
        script = updater._swap_script(rc, f.parent, self.new, gone.pid, tries)
        self.assertIn(self.START, script)
        f.write_text(self.HIDDEN + script.replace(self.START, "Start-Hidden("), encoding="utf-8-sig")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(f)], capture_output=True,
                           text=True, timeout=60, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(r.stderr.strip(), "")

    def version(self):
        exe = {(SYS32 / n).read_bytes(): v for n, v in (("PING.EXE", "velho"), ("where.exe", "novo"))}
        return [exe[(self.dst / "EasyRGB.exe").read_bytes()], (self.dst / "_internal" / "base.dll").read_text(encoding="utf-8"),
                (self.dst / "README.md").read_text(encoding="utf-8")]

    def test_everything_is_swapped_even_with_an_ai_app_using_it(self):
        self.swap(tries=20)
        self.assertEqual(self.version(), ["novo"] * 3)
        self.assertIsNotNone(self.mcp.poll(), "o programa antigo continuou aberto")
        self.assertFalse((self.dst / "_internal" / "so-na-velha.dll").exists())
        self.assertEqual((self.dst / "app" / "last_state.json").read_text(encoding="utf-8"), "meu")
        self.assertEqual(sorted(p.name for p in self.dst.iterdir()), ["EasyRGB.exe", "README.md", "_internal", "app"])
        with mock.patch.object(rc, "check_update", return_value={}):
            self.assertIsNone(updater.status(rc)["failed"])

    def test_locked_file_brings_the_old_version_back_and_says_why(self):
        with open(self.dst / "README.md", "rb"):   # aberto por outro programa: o Windows não deixa trocar
            self.swap(tries=2)
        self.assertEqual(self.version(), ["velho"] * 3)
        self.assertTrue((self.dst / "_internal" / "so-na-velha.dll").exists())
        self.assertEqual(sorted(p.name for p in self.dst.iterdir()), ["EasyRGB.exe", "README.md", "_internal", "app"])
        with mock.patch.object(rc, "check_update", return_value={}):
            self.assertTrue(updater.status(rc)["failed"])


class TestPinnedDownloads(unittest.TestCase):
    """O que entra no pacote e no PC de cada pessoa tem versão fixa e SHA-256 conferido."""

    def setUp(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import build_exe
        self.b = build_exe

    def tearDown(self):
        sys.path.remove(str(ROOT / "tools"))

    def test_libraries(self):
        names = {}
        for f in (APP / "requirements.txt", ROOT / "tools" / "requirements.txt"):
            text = re.sub(r"(?m)^#.*\n|\\\n", "", f.read_text(encoding="utf-8"))
            for line in filter(str.strip, text.splitlines()):
                with self.subTest(line=line[:40]):
                    self.assertRegex(line, r"^[a-z0-9-]+==[\w.]+(\s+--hash=sha256:[0-9a-f]{64})+\s*$")
                    names[line.split("==")[0]] = line.split()[0].split("==")[1]
        self.assertGreaterEqual(set(names), set(self.b.LIB_LICENSES))
        self.assertIn("pillow==", rc.REQUIREMENTS.read_text(encoding="utf-8"))

    def test_setup_script_uses_the_same_files_as_the_package(self):
        ps1 = next(ROOT.glob("1-*.ps1")).read_text(encoding="utf-8-sig")
        for url, sha in (self.b.OPENRGB, self.b.PAWNIO):
            with self.subTest(url=url):
                self.assertNotIn("/latest/", url)
                self.assertIn(url, ps1)
                self.assertIn(sha, ps1)

    def test_changed_download_stops_the_build(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.b, "print", create=True):
            f, good = Path(d) / "a.zip", hashlib.sha256(b"certo").hexdigest()
            with mock.patch("urllib.request.urlopen", return_value=FakeDownload(b"trocado")), self.assertRaises(SystemExit):
                self.b._download("https://x/a.zip", f, good)
            f.write_bytes(b"trocado")   # cópia antiga guardada no PC também é conferida
            with mock.patch("urllib.request.urlopen", return_value=FakeDownload(b"certo")):
                self.assertEqual(self.b._download("https://x/a.zip", f, good).read_bytes(), b"certo")


if __name__ == "__main__":
    unittest.main()
