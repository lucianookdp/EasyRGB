"""Mapa do teclado: desenha só as teclas que o teclado tem (60%, 80%, 100%) e nunca quebra com nomes estranhos."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))
import vendors  # noqa: E402

NODE = shutil.which("node")
SRC = (APP / "index.html").read_text(encoding="utf-8")
CODE = SRC[SRC.index("/*KBMAP-START*/"):SRC.index("/*KBMAP-END*/")]


def names(pred=lambda k: True):
    return [f"Key: {k['name']}" for k in vendors.KEYMAP.values() if pred(k) and k["name"] not in ("\\ (ISO)", "#", "Right Fn")]


def run(cases):
    """Roda kbMapSvg no Node com cada caso e devolve {drawn, extra, rects, viewBox} (ou None)."""
    js = ("const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;'), tr=s=>s;\n" + CODE +
          "\nconst cases=" + json.dumps(cases) + ";\nconsole.log(JSON.stringify(cases.map(([n,c])=>{ const r=kbMapSvg(n,c); "
          "return r&&{drawn:r.drawn,extra:r.extra,rects:(r.svg.match(/<rect /g)||[]).length,vb:/viewBox=\"([^\"]+)\"/.exec(r.svg)[1],svg:r.svg}; })));")
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(js, encoding="utf-8")
        out = subprocess.run([NODE, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "Node não está instalado")
class KeyboardMap(unittest.TestCase):
    def test_sizes(self):
        full = names()
        tkl = names(lambda k: not k["name"].startswith("Number Pad") and k["name"] != "Num Lock")
        sixty = names(lambda k: k["y"] >= 1 and k["x"] < 14.5 and not k["name"].startswith("Number Pad") and k["name"] != "Num Lock")
        res = run([[n, ["#FF0000"] * len(n)] for n in (full, tkl, sixty)])
        for r, n in zip(res, (full, tkl, sixty)):
            self.assertEqual(r["drawn"] + r["extra"], len(n))
            self.assertEqual(r["rects"], len(n))   # uma tecla, um retângulo
        self.assertEqual(res[0]["extra"], 0)
        w = [float(r["vb"].split()[2]) for r in res]
        self.assertGreater(w[0], w[1])   # 100% é mais largo que 80%
        self.assertGreater(w[1], w[2])   # 80% é mais largo que 60%
        h = [float(r["vb"].split()[3]) for r in res]
        self.assertGreater(h[1], h[2])   # sem a fileira F e sem as setas, o 60% é mais baixo

    def test_colors_and_unknown_keys(self):
        n = names(lambda k: k["y"] >= 1 and k["x"] < 14.5 and not k["name"].startswith("Number Pad"))
        strange = n + ["Key: Media Play", "Logo", "", None, "Key:"]
        colors = [f"#{i % 256:02X}0000" for i in range(len(strange))]
        r = run([[strange, colors]])[0]
        self.assertEqual(r["extra"], 5)
        self.assertEqual(r["rects"], len(strange))
        self.assertIn(colors[0], r["svg"])
        self.assertNotIn("undefined", r["svg"])
        self.assertNotIn("NaN", r["svg"])

    def test_not_a_keyboard_gives_no_drawing(self):
        r = run([[["Logo", "Strip 1", "Strip 2"], ["#FFF"] * 3], [[], []], [["Key: A", "Key: B"], []]])
        self.assertEqual(r, [None, None, None])

    def test_missing_colors_and_fn_key(self):
        n = names(lambda k: k["y"] >= 1 and k["x"] < 14.5 and k["name"] != "Right Windows") + ["Key: Right Fn"]
        r = run([[n, []]])[0]   # sem nenhuma cor: usa cinza, não quebra
        self.assertIn("#27272a", r["svg"])
        self.assertEqual(r["extra"], 0)   # o Fn ocupa o lugar do Windows direito

    def test_extra_lights_sit_above_the_keys_on_the_left(self):
        n = names() + ["Logo", "Game Mode"]
        svg = run([[n, []]])[0]["svg"]
        at = {int(i): (float(x), float(y)) for i, x, y in re.findall(r'data-i="(\d+)" x="([\d.]+)" y="([\d.]+)"', svg)}
        self.assertEqual([at.pop(len(n) - 2), at.pop(len(n) - 1)], [(0, 0), (1, 0)])
        self.assertGreater(min(y for _, y in at.values()), 1)   # nenhuma tecla fica embaixo delas

    def test_huge_extra_list_is_capped(self):
        n = names() + [f"Key: X{i}" for i in range(500)]
        r = run([[n, []]])[0]
        self.assertEqual(r["rects"], len(names()) + 60)

    def test_names_cannot_inject_markup(self):
        n = names() + ['Key: "><script>alert(1)</script>']
        self.assertNotIn("<script", run([[n, ['"><script>x</script>'] * len(n)]])[0]["svg"].replace("&lt;", "").split("<rect")[0])


@unittest.skipUnless(NODE, "Node não está instalado")
class ClickableKeys(unittest.TestCase):
    def test_each_key_knows_its_led_and_name_and_custom_ones_are_marked(self):
        n = names(lambda k: k["y"] >= 1 and k["x"] < 14.5 and not k["name"].startswith("Number Pad"))
        js = ("const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;'), tr=s=>s;\n" + CODE +
              "\nconst n=" + json.dumps(n) + ";\nconst r=kbMapSvg(n,[],new Set([3]));console.log(JSON.stringify({own:(r.svg.match(/class=\"own\"/g)||[]).length,"
              "idx:(r.svg.match(/data-i=\"\\d+\"/g)||[]).length,title:r.svg.includes('<title>Tab</title>'),noPrefix:!r.svg.includes('Key:')}));")
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "t.js"
            f.write_text(js, encoding="utf-8")
            res = subprocess.run([NODE, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=30,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        self.assertEqual(got, {"own": 1, "idx": len(n), "title": True, "noPrefix": True})


@unittest.skipUnless(NODE, "Node não está instalado")
class LayoutMatchesDriverNames(unittest.TestCase):
    def test_every_named_key_in_the_driver_table_has_a_place(self):
        """Toda tecla que a tabela do app conhece (menos as ISO) cai no layout, não na fileira de sobras."""
        n = names()
        self.assertEqual(run([[n, []]])[0]["extra"], 0)


if __name__ == "__main__":
    unittest.main()
