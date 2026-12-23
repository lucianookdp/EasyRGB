# Copyright (C) 2026 lucianookdp
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional term under GPL section 7(b), author credit: see NOTICE
"""Atualização pelo GitHub Releases: vê se saiu versão nova, baixa, confere e troca os arquivos do programa.
Os dados do PC (pasta app) e o OpenRGB não são tocados. rc = o módulo principal, como no phone.py."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_state = {"t": 0.0, "v": None, "progress": None}
_busy = threading.Lock()


def _ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", str(s))[:3]) or (0,)


def check(rc, force=False):
    """Vê no GitHub se saiu versão nova (no máximo a cada 6 h). Não manda nenhum dado do PC."""
    if not force and _state["v"] is not None and time.time() - _state["t"] < 6 * 3600:
        return _state["v"]
    info = {"current": rc.VERSION, "available": False}
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{rc.REPO}/releases/latest",
                                     headers={"User-Agent": "EasyRGB-updater", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            j = json.loads(r.read())
        raw_tag = str(j.get("tag_name", ""))
        tag = raw_tag.lstrip("vV")
        asset = next((a for a in j.get("assets", []) if a.get("name", "").endswith(".zip")), {})
        # .exe: troca pelo zip da versão nova; pelo código: "git pull" (pasta clonada) ou o zip do código da versão
        info.update(latest=tag, tag=raw_tag, available=_ver(tag) > _ver(rc.VERSION), page=j.get("html_url"),
                    url=asset.get("browser_download_url"), digest=asset.get("digest"),
                    can_install=bool(asset) if rc.FROZEN else bool(raw_tag), mode="exe" if rc.FROZEN else "source")
    except Exception as e:
        info["error"] = str(e)
    _state.update(t=time.time(), v=info)
    return info


def _failed_file(rc):
    return rc.HERE / "atualizacao-falhou.txt"


def status(rc):
    """Para a tela: a versão nova, quanto já baixou e por que a última troca de arquivos não deu certo."""
    f = _failed_file(rc)
    return dict(rc.check_update(), progress=_state["progress"],
                failed=f.read_text(encoding="utf-8-sig", errors="replace").strip() if f.exists() else None)


def install(rc):
    """Prepara a versão nova ao lado do programa, fecha o EasyRGB, troca os arquivos e abre de novo."""
    if not _busy.acquire(blocking=False):
        raise RuntimeError("A atualização já está em andamento.")
    try:
        info = rc.check_update(force=True)
        if not info.get("available"):
            raise RuntimeError("Você já está na versão mais nova.")
        if not info.get("can_install"):
            raise RuntimeError("Não achei os arquivos da versão nova no GitHub. Tente de novo mais tarde.")
        _failed_file(rc).unlink(missing_ok=True)
        (_install_exe if rc.FROZEN else _install_source)(rc, info)
        return {"ok": True, "version": info["latest"]}
    finally:
        _state["progress"] = None
        _busy.release()


def _work_dir(rc):
    """Pasta da atualização dentro da pasta do programa: no mesmo disco, trocar os arquivos é só renomear."""
    for old in rc.ROOT.glob("easyrgb-update-*"):
        shutil.rmtree(old, ignore_errors=True)
    return Path(tempfile.mkdtemp(prefix="easyrgb-update-", dir=rc.ROOT))


def _fetch(url, work, digest=None, skip=()):
    """Baixa o zip (a tela mostra quanto falta), confere com o SHA-256 que o GitHub publica e extrai em work/new."""
    zpath, sha, got = work / "novo.zip", hashlib.sha256(), 0
    req = urllib.request.Request(url, headers={"User-Agent": "EasyRGB-updater"})
    with urllib.request.urlopen(req, timeout=120) as r, open(zpath, "wb") as f:
        total = r.length   # None: o servidor não disse o tamanho
        _state["progress"] = 0 if total else None
        while part := r.read(1 << 18):
            f.write(part)
            sha.update(part)
            got += len(part)
            _state["progress"] = got * 100 // total if total else None
    if (total and got != total) or (digest and digest != f"sha256:{sha.hexdigest()}"):
        raise RuntimeError("O download da atualização veio incompleto. Tente de novo.")
    base = (work / "new").resolve()
    with zipfile.ZipFile(zpath) as z:
        names = [m for m in z.namelist() if m.split("/")[1:2] not in [[s] for s in skip]]
        for m in names:   # nenhum arquivo do zip pode cair fora da pasta da atualização
            if not (base / m).resolve().is_relative_to(base):
                raise RuntimeError("O arquivo da atualização parece adulterado. Baixe pelo GitHub.")
        z.extractall(base, names)
    zpath.unlink()
    return base


def _install_exe(rc, info):
    if not str(info.get("url") or "").startswith(f"https://github.com/{rc.REPO}/releases/download/"):
        raise RuntimeError("Endereço de atualização inesperado. Baixe a versão nova pelo GitHub.")
    work = _work_dir(rc)
    try:
        new = _fetch(info["url"], work, info.get("digest"), skip=("app", "OpenRGB", "download")) / "EasyRGB"
        if not (new / "EasyRGB.exe").exists():
            raise RuntimeError("O download da atualização veio incompleto. Tente de novo.")
        script = work / "atualizar.ps1"
        script.write_text(_swap_script(rc, work, new, os.getpid()), encoding="utf-8-sig")
        _run_after_exit(rc, script)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def _reopen(rc):
    """Como o app volta: com a tela que já está aberta e devolvendo o visual (luzes apagadas continuam apagadas)."""
    return "--no-browser" if rc._lights["off"] else "--no-browser --updated"


def _swap_script(rc, work, new, pid, tries=20):
    """Troca os arquivos com o programa fechado: ou troca tudo, ou volta à versão anterior e guarda o motivo."""
    q = rc._ps
    return f"""$ErrorActionPreference = 'Stop'
$work = '{q(work)}'; $new = '{q(new)}'; $dst = '{q(rc.ROOT)}'
$old = Join-Path $work 'old'
function Move-App($from, $to) {{
  for ($n = 1; ; $n++) {{
    # um app de IA pode manter (e reabrir) o "EasyRGB.exe --mcp" desta pasta: com ele aberto o Windows não deixa trocar
    Get-Process EasyRGB -ErrorAction SilentlyContinue |
      Where-Object {{ $_.Path -and $_.Path.StartsWith("$dst\", 'OrdinalIgnoreCase') }} | Stop-Process -Force -ErrorAction SilentlyContinue
    try {{ Move-Item -LiteralPath $from -Destination $to; return }} catch {{ if ($n -ge {tries}) {{ throw }} }}
    Start-Sleep -Milliseconds 500
  }}
}}
Wait-Process -Id {pid} -Timeout 60 -ErrorAction SilentlyContinue
$done = @(); $clean = $true
try {{
  New-Item -ItemType Directory -Path $old | Out-Null
  foreach ($item in Get-ChildItem -LiteralPath $new) {{
    $cur = Join-Path $dst $item.Name
    if (Test-Path -LiteralPath $cur) {{ Move-App $cur $old }}
    $done += $item.Name
    Move-App $item.FullName $dst
  }}
}} catch {{
  Set-Content -LiteralPath '{q(_failed_file(rc))}' -Value "$_" -Encoding utf8
  try {{
    foreach ($name in $done) {{
      $cur = Join-Path $dst $name
      if (Test-Path -LiteralPath $cur) {{ Move-App $cur $new }}
    }}
    Get-ChildItem -LiteralPath $old | ForEach-Object {{ Move-App $_.FullName $dst }}
  }} catch {{ $clean = $false }}   # a versão anterior continua na pasta da atualização
}}
[IO.Directory]::SetCurrentDirectory($dst)   # (Start-Process não aceita pasta com [ ] no nome)
[Diagnostics.Process]::Start("$dst\\EasyRGB.exe", '{_reopen(rc)}') | Out-Null
if ($clean) {{ Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue }}
"""


def _launch_outside(rc, cmdline):
    """Abre um processo FORA do EasyRGB, pelo serviço de gerenciamento do Windows (WMI), escondido.
    Quando o EasyRGB foi aberto pela tarefa "Restaurar ao ligar o PC", o Windows encerra tudo o que ele abriu
    assim que ele fecha. Um atualizador aberto do jeito normal morria no meio da troca de arquivos."""
    ps = ("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
          f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments "
          f"@{{CommandLine='{rc._ps(cmdline)}'; ProcessStartupInformation=$si}}; exit $r.ReturnValue")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=60,
                           creationflags=NO_WINDOW)
        return r.returncode == 0
    except Exception:
        return False


def _run_after_exit(rc, script):
    """Roda um script do PowerShell que espera o EasyRGB fechar, e fecha o EasyRGB."""
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(script)]
    if not _launch_outside(rc, subprocess.list2cmdline(cmd)):
        flags = NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:   # plano B: sai do "grupo" do EasyRGB, se o Windows deixar
            subprocess.Popen(cmd, creationflags=flags | 0x01000000, close_fds=True)   # CREATE_BREAKAWAY_FROM_JOB
        except OSError:
            subprocess.Popen(cmd, creationflags=flags | getattr(subprocess, "DETACHED_PROCESS", 0), close_fds=True)
    threading.Timer(1.0, rc.quit_app_now).start()   # fecha para liberar os arquivos


def _install_source(rc, info):
    """Atualiza quem roda pelo código (pasta baixada do GitHub ou clonada com git).
    Só os arquivos do programa mudam: os dados do PC (app/*.json, presets, log), o OpenRGB e as bibliotecas
    não fazem parte do código, então ficam como estão."""
    git = shutil.which("git")
    if (rc.ROOT / ".git").exists() and git:
        def g(*a):
            return subprocess.run([git, "-C", str(rc.ROOT), *a], capture_output=True, encoding="utf-8", errors="replace", timeout=180,
                                  creationflags=NO_WINDOW)
        if g("status", "--porcelain", "--untracked-files=no").stdout.strip():
            raise RuntimeError("Esta pasta tem mudanças no código feitas à mão. Salve-as e atualize com 'git pull'.")
        r = g("pull", "--ff-only", "origin", g("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or "main")
        if r.returncode:
            raise RuntimeError("Não consegui atualizar pelo git: " + (r.stderr or r.stdout).strip()[-300:])
    else:
        tag = str(info.get("tag") or "")
        if not re.fullmatch(r"v?\d+(\.\d+){1,3}", tag):
            raise RuntimeError("Versão nova com nome inesperado. Baixe pelo GitHub.")
        work = _work_dir(rc)
        try:
            base = _fetch(f"https://github.com/{rc.REPO}/archive/refs/tags/{tag}.zip", work)
            tops = [d for d in base.iterdir() if d.is_dir()]
            new = tops[0] if len(tops) == 1 else base
            if not (new / "app" / "rgb_controller.py").exists():
                raise RuntimeError("O download da atualização veio incompleto. Tente de novo.")
            shutil.copytree(new, rc.ROOT, dirs_exist_ok=True)   # o zip do código só traz arquivos do programa
        finally:
            shutil.rmtree(work, ignore_errors=True)
    # abre de novo com o código novo (o Python e as bibliotecas certas são conferidos na abertura)
    script = rc._temp_script("easyrgb_reabrir_", f"""$ErrorActionPreference = 'SilentlyContinue'
Wait-Process -Id {os.getpid()} -Timeout 60
Start-Sleep 1
Start-Process -FilePath '{rc._ps(rc.launcher())}' -ArgumentList '"{rc._ps(rc.SRC / "rgb_controller.py")}" {_reopen(rc)}' -WorkingDirectory '{rc._ps(rc.SRC)}'
""")
    _run_after_exit(rc, script)
