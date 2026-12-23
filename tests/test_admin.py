"""Administrador: só o OpenRGB roda com ele, de uma pasta que um programa comum não altera. O configurador
("1-Configurar (admin).ps1") roda de verdade no PowerShell, mas numa pasta temporária e com os comandos que mexem no
Windows trocados por outros que só anotam: nenhuma tarefa, driver, regra ou programa deste PC é tocado."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import phone  # noqa: E402
import rgb_controller as rc  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SETUP = ROOT / "1-Configurar (admin).ps1"
POWERSHELL = unittest.skipUnless(shutil.which("powershell"), "sem PowerShell")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def folder_hash(files):
    """O mesmo número do Get-FolderHash do configurador."""
    return sha("\n".join(sorted(sha(d).upper() for d in files)).encode())


FAKES = r"""
function Note($what) { Add-Content -LiteralPath $env:FAKE_LOG -Value ($what | ConvertTo-Json -Compress -Depth 5) -Encoding UTF8 }
function Get-ScheduledTask($TaskName) { if ($env:FAKE_TASKS -split ',' -contains $TaskName) { [pscustomobject]@{ TaskName = $TaskName; State = 'Ready' } } }
function Disable-ScheduledTask($TaskName) { Note @{ do = 'disable'; name = $TaskName } }
function Unregister-ScheduledTask($TaskName, [switch]$Confirm) { Note @{ do = 'remove'; name = $TaskName } }
function New-ScheduledTaskAction($Execute, $Argument, $WorkingDirectory) { @{ exe = $Execute; arg = $Argument; dir = $WorkingDirectory } }
function New-ScheduledTaskTrigger([switch]$AtLogOn, $User) { "logon $User" }
function New-ScheduledTaskSettingsSet { param([switch]$AllowStartIfOnBatteries, [switch]$DontStopIfGoingOnBatteries, $ExecutionTimeLimit, $Priority) 'settings' }
function New-ScheduledTaskPrincipal($UserId, $LogonType, $RunLevel) { @{ user = $UserId; level = $RunLevel } }
function Register-ScheduledTask($TaskName, $Action, $Trigger, $Settings, $Principal, [switch]$Force) {
    Note @{ do = 'task'; name = $TaskName; exe = $Action.exe; arg = $Action.arg; dir = $Action.dir; user = $Principal.user; level = $Principal.level; trigger = "$Trigger" } }
function Get-Scheduler { throw 'sem agendador no teste' }
function Get-Service { }
function Get-Process { }
function Stop-Process { }
function netsh { Note @{ do = 'netsh'; arg = "$args" } }
function Get-NetFirewallApplicationFilter($Program) { Note @{ do = 'firewall'; arg = $Program } }
function Remove-NetFirewallRule { }
function Start-Process($FilePath, $ArgumentList, [switch]$Wait, [switch]$PassThru, $Verb, $WindowStyle) {
    Note @{ do = 'run'; exe = $FilePath; sha = (Get-FileHash -LiteralPath $FilePath).Hash }; [pscustomobject]@{ ExitCode = 0 } }
function Invoke-WebRequest([switch]$UseBasicParsing, $Uri, $OutFile) { Note @{ do = 'download'; url = $Uri }; Set-Content -LiteralPath $OutFile -Value 'pagina de erro' }
"""


@POWERSHELL
class TestSetupScript(unittest.TestCase):
    FILES = {"OpenRGB.exe": b"openrgb", "Qt6Core.dll": b"qt", r"platforms\qwindows.dll": b"plugin"}
    DRIVER = b"pawnio"

    def setUp(self):
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        self.base = Path(top.name).resolve() / "O'Brien [1]" / "EasyRGB"
        self.pf = Path(top.name).resolve() / "Program Files"
        self.safe = self.pf / "EasyRGB"
        self.roaming = Path(top.name) / "Roaming"
        bundle = self.base / "OpenRGB" / "OpenRGB Windows 64-bit"
        for name, data in {**{bundle / k: v for k, v in self.FILES.items()}, self.base / "download" / "PawnIO_setup.exe": self.DRIVER,
                           self.base / "EasyRGB.exe": b"app", self.roaming / "OpenRGB" / "OpenRGB.json": b"{}",
                           self.roaming / "OpenRGB" / "Configuration.json": b"{\"zones\": 1}",
                           self.roaming / "OpenRGB" / "plugins" / "x.dll": b"mau"}.items():
            name.parent.mkdir(parents=True, exist_ok=True)
            name.write_bytes(data)
        text = SETUP.read_text(encoding="utf-8-sig")
        self.org = re.search(r"'(OpenRGB [\d.]+)'", text).group(1)
        for old, new in ((r"-not \(\[Security\.Principal\.WindowsPrincipal\]\$id\)\.IsInRole\(.*?\)\)", "$false)"),
                         (r"\[Environment\]::GetFolderPath\('ProgramFiles'\)", f"'{self.pf}'"),
                         (r"New-Object -ComObject Schedule\.Service", "Get-Scheduler"),
                         (r"function Show-Box\(.*", "function Show-Box($text, $buttons, $icon) { Note @{ do = 'box'; text = $text }; $env:FAKE_ANSWER }"),
                         (r"(?<=\$openrgbHash = ')[0-9a-f]{64}", folder_hash(self.FILES.values())),
                         (r"(?<=\$pawnioHash = ')[0-9a-f]{64}", sha(self.DRIVER))):
            text, n = re.subn(old, lambda m, new=new: new, text)
            self.assertEqual(n, 1, old)
        self.script = self.base / SETUP.name
        self.script.write_text(text, encoding="utf-8-sig")
        self.log = Path(top.name) / "log.txt"
        (Path(top.name) / "fakes.ps1").write_text(FAKES, encoding="utf-8-sig")
        self.fakes = Path(top.name) / "fakes.ps1"

    def setup(self, *args, tasks="", answer="No"):
        """Roda o configurador e devolve o que ele fez no Windows, em ordem."""
        self.log.write_text("")
        q = rc._ps
        cmd = f". '{q(self.fakes)}'; & '{q(self.script)}' " + " ".join(args)
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd], capture_output=True, text=True,
                           errors="replace", timeout=60, creationflags=NO_WINDOW,
                           env=dict(os.environ, FAKE_LOG=str(self.log), FAKE_TASKS=tasks, FAKE_ANSWER=answer, APPDATA=str(self.roaming)))
        self.out = r.stdout + r.stderr
        did = [json.loads(line) for line in self.log.read_text(encoding="utf-8-sig").splitlines() if line.strip("\ufeff ")]
        self.tasks = {d["name"]: d for d in did if d["do"] == "task"}
        return did

    def test_first_time(self):
        did = self.setup("-Autostart", "on")
        org = self.safe / self.org
        self.assertEqual({str(p.relative_to(org)): p.read_bytes() for p in org.rglob("*") if p.is_file()}, self.FILES, self.out)
        self.assertEqual({p.name: p.read_bytes() for p in (self.safe / "config").rglob("*")},   # os ajustes vão; o plugin, nunca
                         {"OpenRGB.json": b"{}", "Configuration.json": b"{\"zones\": 1}"})
        self.assertEqual(sorted(p.name for p in self.safe.iterdir()), sorted([self.org, "config"]))   # sem sobras
        t = self.tasks["EasyRGB OpenRGB"]
        self.assertEqual((t["exe"], t["level"], t["trigger"]), (str(org / "OpenRGB.exe"), "Highest", ""))
        self.assertIn(f'--config "{self.safe / "config"}"', t["arg"])   # nunca a pasta da pessoa, de onde sairiam plugins
        t = self.tasks["EasyRGB"]
        self.assertEqual((t["exe"], t["arg"], t["level"]), (str(self.base / "EasyRGB.exe"), "--background", "Limited"))
        self.assertTrue(t["trigger"].startswith("logon "))
        run = [d for d in did if d["do"] == "run"]
        self.assertEqual([(Path(d["exe"]).parts[:len(self.safe.parts)], d["sha"].lower()) for d in run], [(self.safe.parts, sha(self.DRIVER))])
        self.assertEqual([d for d in did if d["do"] in ("download", "box")], [])

    def test_opened_from_powershell_7(self):
        """O PowerShell 7 deixa os módulos dele na frente. No do Windows, o mesmo módulo abre com a DLL antiga, sem Get-FileHash."""
        seven = self.pf / "PowerShell" / "7" / "Modules"
        (seven / "Microsoft.PowerShell.Utility").mkdir(parents=True)
        (seven / "Microsoft.PowerShell.Utility" / "Microsoft.PowerShell.Utility.psd1").write_text(
            "@{ ModuleVersion = '7.0'; NestedModules = 'Microsoft.PowerShell.Commands.Utility.dll'; "
            "CmdletsToExport = 'Get-UICulture', 'Write-Host', 'ConvertTo-Json', 'Get-FileHash' }")
        with mock.patch.dict(os.environ, PSModulePath=f"{seven};{os.environ.get('PSModulePath', '')}"):
            self.setup()
        self.assertIn("EasyRGB OpenRGB", self.tasks, self.out)

    def test_changed_files_are_never_installed(self):
        (self.base / "OpenRGB" / "OpenRGB Windows 64-bit" / "Qt6Core.dll").write_bytes(b"trocado")
        did = self.setup("-Autostart", "on")
        self.assertEqual([d["do"] for d in did if d["do"] in ("download", "task")], ["download"])   # baixa o oficial; o que veio não confere
        self.assertFalse((self.safe / self.org).exists())
        self.assertIn("SHA-256", next(d["text"] for d in did if d["do"] == "box"))

    def test_upgrade_takes_administrator_away_from_easyrgb(self):
        """Até a 1.4 a tarefa de inicialização abria o EasyRGB como administrador."""
        self.setup(tasks="EasyRGB")
        self.assertEqual(self.tasks["EasyRGB"]["level"], "Limited", self.out)
        self.setup()
        self.assertEqual(set(self.tasks), {"EasyRGB OpenRGB"})   # quem não restaura ao ligar continua sem

    def test_already_installed(self):
        self.setup()
        mark = self.safe / self.org / "OpenRGB.exe"
        before = mark.stat().st_mtime_ns
        (self.safe / "config" / "OpenRGB.json").write_text("novo")
        shutil.rmtree(self.base / "OpenRGB")
        self.setup("-Autostart", "on")
        self.assertEqual(set(self.tasks), {"EasyRGB", "EasyRGB OpenRGB"}, self.out)
        self.assertEqual((mark.stat().st_mtime_ns, (self.safe / "config" / "OpenRGB.json").read_text()), (before, "novo"))

    def test_turning_it_off_does_nothing_else(self):
        self.assertEqual(self.setup("-Autostart", "off", tasks="EasyRGB"), [{"do": "remove", "name": "EasyRGB"}], self.out)
        self.assertFalse(self.safe.exists())

    def test_other_account_as_administrator(self):
        """Conta comum que digitou a senha de outra: a tarefa não daria administrador, então o OpenRGB abre com pedido."""
        self.setup("-Autostart", "on", "-User", r"PC\Outra")
        self.assertEqual({n: t["user"] for n, t in self.tasks.items()}, {"EasyRGB": r"PC\Outra"}, self.out)

    def test_polychrome_only_with_a_yes(self):
        for answer, want in (("No", []), ("Yes", ["AsrPolychromeRGB"])):
            with self.subTest(answer=answer):
                did = self.setup(tasks="AsrPolychromeRGB", answer=answer)
                self.assertEqual([d["name"] for d in did if d["do"] == "disable"], want, self.out)
                self.assertEqual(len([d for d in did if d["do"] == "box"]), 1)


class TestOnlyOpenRGBIsElevated(unittest.TestCase):
    def setUp(self):
        self.ran, self.task_code, self.open = [], 0, False
        for p in (mock.patch.object(rc.subprocess, "run", self.command), mock.patch.object(rc, "openrgb_running", return_value=False),
                  mock.patch.object(rc, "openrgb_open", side_effect=lambda: self.open), mock.patch.object(rc, "_wait_openrgb", return_value=True),
                  mock.patch.object(rc, "OPENRGB_EXE", Path(sys.executable))):
            p.start()
            self.addCleanup(p.stop)

    def command(self, cmd, **kw):
        self.ran.append(cmd)
        return subprocess.CompletedProcess(cmd, self.task_code if cmd[0] == "schtasks" else 0, b"", b"")

    def asked(self):
        return [c for c in self.ran if "RunAs" in str(c)]

    def test_opens_without_asking(self):
        self.assertTrue(rc.start_openrgb())
        self.assertEqual(self.ran, [["schtasks", "/run", "/tn", "EasyRGB OpenRGB"]])

    def test_without_the_task_windows_asks(self):
        self.task_code = 1
        self.assertTrue(rc.start_openrgb())
        self.assertEqual(len(self.asked()), 1)
        self.assertIn("--config", self.asked()[0][-1])

    def test_missing_openrgb_runs_the_setup(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(rc, "OPENRGB_EXE", Path(tmp) / "OpenRGB.exe"):
            with mock.patch.object(rc, "setup", side_effect=lambda: rc.OPENRGB_EXE.write_text("x")) as setup:
                self.assertTrue(rc.start_openrgb())
            setup.assert_called_once_with()
            rc.OPENRGB_EXE.unlink()
            with mock.patch.object(rc, "setup"), self.assertRaisesRegex(RuntimeError, "administrador"):   # pedido recusado
                rc.start_openrgb()

    def test_closing_in_silence_never_asks(self):
        self.open = True
        self.assertFalse(rc.stop_openrgb(ask=False))
        self.assertEqual((self.ran[0], self.asked()), (["schtasks", "/end", "/tn", "EasyRGB OpenRGB"], []))
        rc.stop_openrgb()
        self.assertEqual(len(self.asked()), 1)

    def test_uninstall_asks_once_and_only_if_needed(self):
        rule = f"|Action=Allow|Active=TRUE|Name={phone.RULE}|"
        for exe, task, rules, want in ((Path(sys.executable), None, [], 1), (Path("x"), "EasyRGB.exe", [], 1), (Path("x"), None, [rule], 1),
                                       (Path("x"), None, [], 0)):
            for args in (["desinstalar"], ["celular", "remover"]):   # o segundo é o desinstalador da 1.4, com o app já atualizado
                with self.subTest(exe=exe.name, task=task, rules=len(rules), args=args), mock.patch.object(rc, "OPENRGB_EXE", exe), \
                        mock.patch.object(rc, "autostart_task_command", return_value=task), \
                        mock.patch.object(phone, "_firewall_rules", return_value=rules), \
                        tempfile.TemporaryDirectory() as tmp, mock.patch.object(rc, "HERE", Path(tmp)):
                    self.ran.clear()
                    rc.cli(args)
                    self.assertEqual(len(self.asked()), want)

    def test_startup_switch(self):
        with mock.patch.object(rc, "autostart_task_command", return_value=None):
            rc.set_autostart(False)
            self.assertEqual(self.ran, [])   # não havia nada para desligar: nenhum pedido
            rc.set_autostart(True)
        self.assertEqual(self.ran[0][-3:], ["-Autostart", "on", "-Quiet"])


@POWERSHELL
class TestAsAdmin(unittest.TestCase):
    def test_script_goes_in_the_command_line(self):
        """Num arquivo, outro programa poderia trocar o texto enquanto o Windows espera a resposta ao pedido."""
        with tempfile.TemporaryDirectory(prefix="O'Brien [1] ç ") as tmp:
            out, real, seen = Path(tmp) / "saída.txt", subprocess.run, []

            def without_asking(cmd, **kw):
                seen.append(cmd[-1])
                return real([*cmd[:-1], cmd[-1].replace("-Verb RunAs ", "")], **kw)
            with mock.patch.object(rc.subprocess, "run", side_effect=without_asking):
                rc.as_admin(f"$x = \"aspas \"\"duplas\"\" e \\\\barra\\\"\nif ($x) {{ Set-Content -LiteralPath '{rc._ps(out)}' -Value $x -Encoding UTF8 }}")
            self.assertEqual(out.read_text(encoding="utf-8-sig").strip(), 'aspas "duplas" e \\\\barra\\')
            self.assertIn("-Verb RunAs", seen[0])


class TestPackaging(unittest.TestCase):
    def test_everyone_agrees_on_the_protected_folder(self):
        ps1, iss = SETUP.read_text(encoding="utf-8-sig"), (ROOT / "installer" / "EasyRGB.iss").read_text(encoding="utf-8")
        folder, exe = rc.OPENRGB_EXE.parts[-2:]
        self.assertEqual(rc.OPENRGB_EXE.parent.parent, Path(os.environ["ProgramFiles"]) / "EasyRGB")
        self.assertIn(f"'{folder}'", ps1)
        self.assertIn(rf"{{commonpf64}}\EasyRGB\{folder}\{exe}", iss)
        self.assertIn(rf"%ProgramFiles%\EasyRGB\{folder}\{exe}", (ROOT / "EasyRGB.bat").read_text(encoding="utf-8"))
        for name in (rc.TASK_NAME, rc.OPENRGB_TASK):
            self.assertIn(f"'{name}'", ps1)

    def test_known_hash_is_the_official_one(self):
        zips = [p for p in (ROOT / "download" / "OpenRGB_1.1.zip", ROOT / "build" / "cache" / "OpenRGB_1.1.zip") if p.exists()]
        if not zips:
            self.skipTest("sem o zip do OpenRGB")
        import zipfile
        with zipfile.ZipFile(zips[0]) as z:
            files = [z.read(n) for n in z.namelist() if not n.endswith("/")]
        ps1 = SETUP.read_text(encoding="utf-8-sig")
        self.assertIn(f"$openrgbHash = '{folder_hash(files)}'", ps1)
        self.assertIn(sha(zips[0].read_bytes()), ps1)


if __name__ == "__main__":
    unittest.main()
