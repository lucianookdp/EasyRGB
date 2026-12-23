"""Combinações e sorteio de paletas: cores válidas, na quantidade certa e sempre vivas."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
NODE = shutil.which("node")
SRC = (APP / "index.html").read_text(encoding="utf-8")
MATH = SRC[SRC.index("const clamp="):SRC.index("const lerp=")]
HARM = SRC[SRC.index("/*HARM-START*/"):SRC.index("/*HARM-END*/")]


def run(expr):
    js = f"{MATH}\n{HARM}\nconsole.log(JSON.stringify({expr}));"
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.js"
        f.write_text(js, encoding="utf-8")
        out = subprocess.run([NODE, str(f)], capture_output=True, text=True, encoding="utf-8", timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def hue(c):
    import colorsys
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hsv(r, g, b)


@unittest.skipUnless(NODE, "Node não está instalado")
class Harmonies(unittest.TestCase):
    BASES = ["#FF2E88", "#00D9C8", "#FFFFFF", "#000000", "#808080", "#0B32F4", "#FF0000"]

    def test_shapes(self):
        for base in self.BASES:
            sets = dict(run(f'harmonies("{base}")'))
            self.assertEqual([len(sets[k]) for k in ("Análogas", "Complementar", "Tríade", "Tétrade", "Dividida", "Tons da mesma cor")],
                             [3, 2, 3, 4, 3, 3], base)
            for name, cols in sets.items():
                for c in cols:
                    self.assertRegex(c, r"^#[0-9A-F]{6}$", f"{base} {name}")

    def test_colors_stay_vivid_even_from_gray_or_black(self):
        for base in self.BASES:
            for name, cols in run(f'harmonies("{base}")'):
                for c in cols:
                    h, s, v = hue(c)
                    if name != "Tons da mesma cor":
                        self.assertGreaterEqual(s, 0.69, (base, name, c))
                    self.assertGreaterEqual(v, 0.84, (base, name, c))   # nada escuro: LED escuro é LED apagado

    def test_complementary_and_triad_angles(self):
        sets = dict(run('harmonies("#FF0000")'))
        a, b = (hue(c)[0] * 360 for c in sets["Complementar"])
        self.assertAlmostEqual((b - a) % 360, 180, delta=2)
        hs = sorted(hue(c)[0] * 360 for c in sets["Tríade"])
        self.assertAlmostEqual(hs[1] - hs[0], 120, delta=2)
        self.assertAlmostEqual(hs[2] - hs[1], 120, delta=2)

    def test_random_palettes_are_valid(self):
        seeds = run("Array.from({length:300},(_,i)=>{ let x=i*9301+49297; const rnd=()=>{ x=(x*9301+49297)%233280; return x/233280; }; return randomPalette(rnd); })")
        self.assertEqual(len(seeds), 300)
        for pal in seeds:
            self.assertTrue(2 <= len(pal) <= 4, pal)
            for c in pal:
                self.assertRegex(c, r"^#[0-9A-F]{6}$")
        self.assertGreater(len({tuple(p) for p in seeds}), 150)   # sorteio de verdade, não sempre o mesmo

    def test_random_with_extreme_random_values(self):
        for v in (0, 0.999999, 0.5):
            pal = run(f"randomPalette(()=>{v})")
            self.assertTrue(pal and all(len(c) == 7 for c in pal), v)


if __name__ == "__main__":
    unittest.main()


class StripFlashClass(unittest.TestCase):
    def test_strip_animation_class_does_not_collide_with_another_style(self):
        """A faixa da paleta piscava com a classe 'pulse', que já era a bolinha de aviso: a faixa virava uma bolinha."""
        import re
        html = (Path(__file__).resolve().parent.parent / "app" / "index.html").read_text(encoding="utf-8")
        used = re.search(r'st\.classList\.add\("([\w-]+)"\)', html).group(1)
        standalone = re.findall(r'(?m)^\s*\.' + re.escape(used) + r'\s*\{', html)
        self.assertEqual(standalone, [], f"a classe .{used} já tem estilo próprio e vai deformar a faixa")


class RestoreOnStartBar(unittest.TestCase):
    """'Restore on PC start': the switch exists once, the first tab offers it while it is off, and only a click turns it
    on (it opens the Windows admin prompt)."""

    def test_offered_on_the_first_tab(self):
        self.assertEqual(SRC.count('id="autostart"'), 1)
        first_tab = SRC[SRC.index('id="pg-cores"'):SRC.index('id="pg-aparelhos"')]
        self.assertIn('id="restoreBar"', first_tab)

    def test_never_asks_for_admin_by_itself(self):
        import re
        self.assertNotIn("ar_auto_default", SRC)
        calls = re.findall(r"[^\n]*setAutostart\((?!want)[^\n]*", SRC)
        self.assertEqual(len(calls), 2, calls)
        for c in calls:
            self.assertRegex(c, r'^\$\("#(?:autostart|restoreOn)"\)\.on(?:change|click)=')


@unittest.skipUnless(NODE, "Node não está instalado")
class StripPreview(unittest.TestCase):
    """The light strip on the Colors tab shows what the PC shows: same math as effect_colors on the server."""
    PAL = [(255, 46, 136), (255, 181, 71), (0, 217, 200)]

    def test_same_colors_as_the_server(self):
        import sys
        sys.path.insert(0, str(APP))
        import rgb_controller as rc
        math = SRC[SRC.index("const clamp="):SRC.index("function parse(")]
        strip = SRC[SRC.index("/*STRIP-START*/"):SRC.index("/*STRIP-END*/")]
        n, pos = 24, [((i + 0.5) / 24, 0.5) for i in range(24)]
        cases = [(k, t, s, d) for k in ("static", "respirar", "ciclo", "fluir", "arcoiris", "onda") for t in (0.4, 1.7, 12.3)
                 for s in (1, 3, 10) for d in (("direita", "esquerda", "centro", "dentro") if k in ("onda", "arcoiris") else ("direita",))]
        js = (f"{math}\n{strip}\nconst P={json.dumps([rc.to_hex(c) for c in self.PAL])};"
              f"console.log(JSON.stringify({json.dumps(cases)}.map(([k,t,s,d])=>stripColors(k,P,{n},t,s,{{dir:d}}))));")
        out = subprocess.run([NODE, "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(out.returncode, 0, out.stderr)
        base = rc.gradient(self.PAL, n)
        for case, got in zip(cases, json.loads(out.stdout)):
            kind, t, speed, way = case
            want = rc.effect_colors(kind, self.PAL, base, pos, False, t, speed, {"dir": way})
            for a, b in zip(want, got):
                for x, y in zip(a, b):
                    self.assertAlmostEqual(x, y, delta=1.01, msg=case)

    def test_distribution_and_music(self):
        math = SRC[SRC.index("const clamp="):SRC.index("function parse(")]
        strip = SRC[SRC.index("/*STRIP-START*/"):SRC.index("/*STRIP-END*/")]
        js = (f"{math}\n{strip}\nconst P=['#FF0000','#0000FF'];console.log(JSON.stringify([stripColors('static',P,4,0,3,{{mode:'alternado'}}),"
              "stripColors('static',P,4,0,3,{mode:'zona'}),...['fluxo','troca','piscar','onda'].map(m=>stripColors('musica',P,8,3.3,3,{music:m}))]));")
        out = subprocess.run([NODE, "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(out.returncode, 0, out.stderr)
        alt, zone, *music = json.loads(out.stdout)
        red, blue = [255, 0, 0], [0, 0, 255]
        self.assertEqual(alt, [red, blue, red, blue])
        self.assertEqual(zone, [red, red, blue, blue])
        for cols in music:
            self.assertEqual(len(cols), 8)
            for c in cols:
                self.assertTrue(all(0 <= v <= 255 for v in c), c)
