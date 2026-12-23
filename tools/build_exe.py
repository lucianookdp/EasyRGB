# Copyright (C) 2026 lucianookdp
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional term under GPL section 7(b), author credit: see NOTICE
"""Builds EasyRGB.exe (no Python needed on the user's PC) and the download zip.

    python tools/build_exe.py

Output: dist/EasyRGB/ (EasyRGB.exe + files) and dist/EasyRGB-windows.zip
Uses its own virtual environment in build/venv, so nothing is installed into your Python.
"""
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
BUILD = ROOT / "build"
DIST = ROOT / "dist"
VENV = BUILD / "venv"
PY = VENV / "Scripts" / "python.exe"
# arquivos que vão junto do EasyRGB.exe, na raiz da pasta baixada
EXTRAS = ["1-Configurar (admin).ps1", "Voltar para ASRock (admin).ps1", "AGENTS.md", "CLAUDE.md", "START-HERE.txt",
          "README.md", "GALLERY.md", "LICENSE", "NOTICE"]
RESOURCES = ["index.html", "phone.html", "palettes.json", "icon.png", "icon.ico", "tray.png"]


def run(*cmd, **kw):
    print(">", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


# (endereço, SHA-256): os mesmos do "1-Configurar (admin).ps1"
OPENRGB = ("https://codeberg.org/OpenRGB/OpenRGB/releases/download/release_1.1/OpenRGB_1.1_Windows_64_8e16de2.zip",
           "63291726c6fc84eb479ef2ee752e97e1187f6ce9c49fd27eee40ded588a8172a")
PAWNIO = ("https://github.com/namazso/PawnIO.Setup/releases/download/2.2.0/PawnIO_setup.exe",
          "1f519a22e47187f70a1379a48ca604981c4fcf694f4e65b734aaa74a9fba3032")
NOTICE = """EasyRGB {ver} - Copyright (C) 2026 lucianookdp
License: GPL-3.0-or-later (see LICENSE), with required author credit (see NOTICE). It comes with no warranty.
Source code: https://github.com/lucianookdp/EasyRGB/tree/v{ver}

The parts below were made by others, are included unmodified and keep their own licenses.
The license texts are in the "licenses" folder.

Separate programs:

- OpenRGB 1.1 (folder OpenRGB) - GPL-2.0 - https://openrgb.org
  Source code: https://codeberg.org/OpenRGB/OpenRGB/src/tag/release_1.1
  Its package also brings Qt 6 (LGPL-3.0, https://code.qt.io), libusb (LGPL-2.1, https://github.com/libusb/libusb),
  hidapi (https://github.com/libusb/hidapi) and PawnIO modules (LGPL-2.1, https://github.com/namazso/PawnIO.Modules).
- PawnIO driver installer (download/PawnIO_setup.exe) - GPL-2.0 - https://pawnio.eu
  Source code: https://github.com/namazso/PawnIO and https://github.com/namazso/PawnIO.Setup

Inside EasyRGB.exe and the _internal folder:

- Python {python} - PSF-2.0 - https://www.python.org/downloads/source/
{libs}
"""
# bibliotecas que o PyInstaller põe no programa (as de app/requirements.txt e o próprio PyInstaller)
LIB_LICENSES = {"openrgb-python": "GPL-3.0", "pystray": "LGPL-3.0", "pycaw": "MIT", "comtypes": "MIT", "pillow": "MIT-CMU", "segno": "BSD-3-Clause", "pyaudiowpatch": "MIT",
                "psutil": "BSD-3-Clause", "six": "MIT", "setuptools": "MIT",
                "pyinstaller": "GPL-2.0-or-later with the bootloader exception"}


def _download(url, dest, sha256):
    import hashlib
    import urllib.request

    def ok():
        return dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha256
    if ok():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print("> baixando", url, flush=True)
    import time
    req = urllib.request.Request(url, headers={"User-Agent": "EasyRGB-build"})
    for tries in range(5):   # servidores com limite de acessos (403/429) ou rede instável: tenta de novo
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                dest.write_bytes(r.read())
            if not ok():
                raise SystemExit(f"{dest.name}: o arquivo baixado não é o esperado (SHA-256 diferente)")
            return dest
        except OSError as e:
            if tries == 4:
                raise
            print(f"  falhou ({e}); tentando de novo em {15 * (tries + 1)} s", flush=True)
            time.sleep(15 * (tries + 1))


def bundle_openrgb(out):
    """Coloca o OpenRGB e o instalador do driver dentro do pacote: a primeira vez não depende de internet."""
    cache = BUILD / "cache"
    z = _download(OPENRGB[0], cache / "OpenRGB_1.1.zip", OPENRGB[1])
    with zipfile.ZipFile(z) as zf:
        zf.extractall(out / "OpenRGB")
    pawn = _download(PAWNIO[0], cache / "PawnIO_setup.exe", PAWNIO[1])
    (out / "download").mkdir(exist_ok=True)
    shutil.copy2(pawn, out / "download" / "PawnIO_setup.exe")


def bundle_licenses(out, ver):
    """Textos das licenças de tudo que vai no pacote, copiados das versões exatas usadas neste build."""
    dest = out / "licenses"
    shutil.copytree(ROOT / "packaging" / "licenses", dest, dirs_exist_ok=True)
    (dest / "python").mkdir()
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", dest / "python")
    libs = []
    for name, lic in LIB_LICENSES.items():
        info = next((VENV / "Lib" / "site-packages").glob(name.replace("-", "_") + "-*.dist-info"))
        texts = [p for p in info.rglob("*") if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING"))]
        if not texts:
            raise SystemExit(f"Sem texto de licença: {name}")
        (dest / name).mkdir()
        for p in texts:
            shutil.copy2(p, dest / name)
        v = info.name[:-len(".dist-info")].rsplit("-", 1)[1]
        libs.append(f"- {name} {v} - {lic} - https://pypi.org/project/{name}/{v}/")
    (out / "THIRD-PARTY-NOTICES.txt").write_text(
        NOTICE.format(ver=ver, python=sys.version.split()[0], libs="\n".join(libs)), encoding="utf-8")


def _iscc():
    bases = [os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""),
             str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs")]
    for base in bases:
        p = Path(base) / "Inno Setup 6" / "ISCC.exe"
        if base and p.exists():
            return p
    found = shutil.which("iscc")
    return Path(found) if found else None


def build_installer(ver):
    """EasyRGB-Setup.exe com o Inno Setup (se estiver instalado; o GitHub Actions já tem)."""
    iscc = _iscc()
    if not iscc:
        print("    (Inno Setup não encontrado: instalador não gerado)")
        return None
    run(iscc, "/Qp", f"/DAppVersion={ver}", f"/DSourceDir={DIST / 'EasyRGB'}", f"/O{DIST}",
        ROOT / "installer" / "EasyRGB.iss")
    return DIST / "EasyRGB-Setup.exe"


def main():
    if not PY.exists():
        run(sys.executable, "-m", "venv", VENV)
    run(PY, "-m", "pip", "install", "--disable-pip-version-check", "-q", "--require-hashes",
        "-r", APP / "requirements.txt", "-r", ROOT / "tools" / "requirements.txt")
    sep = ";"
    # versão e descrição que aparecem em Propriedades > Detalhes do EasyRGB.exe
    ver = next(l.split('"')[1] for l in (APP / "rgb_controller.py").read_text(encoding="utf-8").splitlines()
               if l.startswith("VERSION = "))
    nums = tuple(int(x) for x in (ver.split(".") + ["0", "0", "0"])[:4])
    BUILD.mkdir(exist_ok=True)
    vfile = BUILD / "version.txt"
    vfile.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'EasyRGB (open source)'),
    StringStruct('FileDescription', 'EasyRGB - RGB controller for Windows'),
    StringStruct('FileVersion', '{ver}'), StringStruct('InternalName', 'EasyRGB'),
    StringStruct('LegalCopyright', 'Copyright (C) 2026 lucianookdp. GPL-3.0-or-later'), StringStruct('OriginalFilename', 'EasyRGB.exe'),
    StringStruct('ProductName', 'EasyRGB'), StringStruct('ProductVersion', '{ver}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")
    args = [PY, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "EasyRGB",
            "--icon", APP / "icon.ico", "--version-file", vfile, "--distpath", DIST, "--workpath", BUILD / "pyi", "--specpath", BUILD,
            "--paths", APP, "--hidden-import", "pystray._win32", "--hidden-import", "mcp_server",
            "--hidden-import", "storage", "--hidden-import", "automation", "--hidden-import", "updater", "--hidden-import", "vendors", "--hidden-import", "vendors_more", "--hidden-import", "games", "--hidden-import", "phone", "--hidden-import", "segno", "--hidden-import", "pyaudiowpatch", "--collect-submodules", "comtypes", "--collect-submodules", "pycaw"]
    for r in RESOURCES:
        args += ["--add-data", f"{APP / r}{sep}."]
    for f in sorted((ROOT / "packaging").glob("release-notes*.md")):   # janela "What's new", um arquivo por idioma
        args += ["--add-data", f"{f}{sep}."]
    if (APP / "lang").exists():   # traduções extras que vierem no repositório
        args += ["--add-data", f"{APP / 'lang'}{sep}lang"]
    run(*args, APP / "rgb_controller.py")
    out = DIST / "EasyRGB"
    for f in EXTRAS:
        if (ROOT / f).exists():
            shutil.copy2(ROOT / f, out / f)
    (out / "app").mkdir(exist_ok=True)   # dados de cada PC (estado, perfil, presets) ficam aqui
    bundle_openrgb(out)
    bundle_licenses(out, ver)
    z = DIST / "EasyRGB-windows.zip"
    if z.exists():
        z.unlink()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in out.rglob("*"):
            zf.write(p, Path("EasyRGB") / p.relative_to(out))
    print(f"\nOK: {out / 'EasyRGB.exe'}\n    {z} ({z.stat().st_size / 1e6:.1f} MB)")
    setup = build_installer(ver)
    if setup:
        print(f"    {setup} ({setup.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
