# Copyright (C) 2026 lucianookdp
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional term under GPL section 7(b), author credit: see NOTICE
"""Arquivos do app: ler sem quebrar com um arquivo estragado e gravar sem nunca deixar um pela metade."""
import contextlib
import json
import os
import threading
import time
from pathlib import Path


def read_json(path, default=None):
    """Lê um JSON do app. Arquivo faltando, estragado ou com o tipo errado (ex.: lista no lugar de objeto)
    devolve o padrão: o app sempre abre, mesmo se o PC desligou no meio de uma gravação."""
    default = {} if default is None else default
    for i in range(20):
        try:
            v = json.loads(path.read_text(encoding="utf-8-sig"))   # -sig: o PowerShell põe uma marca (BOM) no começo
            break
        except PermissionError:   # o Windows está trocando o arquivo neste instante (save)
            time.sleep(0.005)
        except Exception:
            return default
    else:
        return default
    return v if isinstance(v, type(default)) else default


def broken(path, kind=dict):
    """O arquivo existe, mas o read_json desistiu dele (estragado ou com o tipo errado) e devolveu o padrão."""
    default = kind()
    return path.exists() and read_json(path, default) is default


def save(path, text, keep_broken=True):
    """Grava num arquivo ao lado e troca de uma vez: quem lê no mesmo instante (ou depois de faltar luz) nunca vê
    o arquivo pela metade. Sem isso, um atalho usado durante a gravação voltava para as cores padrão.
    Um arquivo que o app não consegue ler não é apagado: muda de nome (my_presets.estragado-1.json).
    keep_broken=False: arquivo de outro programa, que pode nem ser JSON."""
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())   # no disco antes da troca: se faltar luz logo depois, o arquivo não fica vazio
    except OSError as e:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise RuntimeError("Não consegui salvar: o disco está cheio ou o Windows bloqueou a pasta do EasyRGB.") from e
    bad = keep_broken and broken(path, list if text.startswith("[") else dict)
    for i in range(50):
        try:
            if bad:
                n = 1
                while (kept := path.with_name(f"{path.stem}.estragado-{n}{path.suffix}")).exists():
                    n += 1
                os.rename(path, kept)
                bad = False
            return os.replace(tmp, path)
        except PermissionError:   # o Windows não troca enquanto alguém está lendo: espera um instante
            time.sleep(0.01)
    tmp.unlink(missing_ok=True)
    raise RuntimeError("Não consegui salvar: outro programa está usando o arquivo. Feche esse programa e tente de novo.")
