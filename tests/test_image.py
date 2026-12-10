"""Paleta a partir de uma imagem: extração das cores e a rota que recebe o arquivo."""
import base64
import colorsys
import io
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_robustness import Isolated, rc  # noqa: E402

try:
    from PIL import Image
except ImportError:
    Image = None


def picture(*blocks, fmt="PNG", mode="RGB"):
    """blocks: (cor, largura) lado a lado, 60 px de altura."""
    im = Image.new(mode, (sum(w for _, w in blocks), 60))
    x = 0
    for color, w in blocks:
        im.paste(color, (x, 0, x + w, 60))
        x += w
    out = io.BytesIO()
    im.save(out, fmt)
    return out.getvalue()


def hues(colors):
    return [round(colorsys.rgb_to_hsv(*[int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)])[0] * 360) for c in colors]


@unittest.skipUnless(Image, "precisa do Pillow")
class TestImageColors(Isolated):
    def test_vivid_colors_only(self):
        data = picture(((128, 128, 128), 300), ((0, 0, 0), 100), ((220, 20, 20), 40), ((20, 200, 40), 40),
                       ((30, 60, 220), 40), ((120, 100, 100), 80))
        self.assertEqual(sorted(round(h / 10) * 10 for h in hues(rc.image_colors(data))), [0, 130, 230])

    def test_at_most_five(self):
        data = picture(*[(tuple(round(c * 255) for c in colorsys.hsv_to_rgb(i / 8, 1, 1)), 40) for i in range(8)])
        self.assertEqual(len(rc.image_colors(data)), 5)

    def test_one_hue_is_completed_to_three(self):
        colors = rc.image_colors(picture(((0, 90, 200), 200)))
        self.assertEqual(len(set(colors)), 3)
        self.assertTrue(all(180 <= h <= 250 for h in hues(colors)), colors)

    def test_formats(self):
        for fmt in rc.IMAGE_FORMATS:
            with self.subTest(fmt):
                self.assertTrue(rc.image_colors(picture(((255, 0, 0), 60), fmt=fmt)))

    def test_rejects_what_it_should(self):
        clear = picture(((255, 0, 0, 0), 60), mode="RGBA")
        bomb = io.BytesIO()
        Image.new("1", (8000, 6000)).save(bomb, "PNG")
        good = picture(((255, 0, 0), 60))
        for name, data in (("cinza", picture(((90, 90, 90), 60))), ("transparente", clear), ("lixo", b"nada" * 50),
                           ("vazio", b""), ("cortada", good[:40]), ("formato fora da lista", picture(((255, 0, 0), 60), fmt="TIFF")),
                           ("eps", b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n"), ("gigante", bomb.getvalue()),
                           ("pesada", b"x" * (rc.IMAGE_MAX_BYTES + 1))):
            with self.subTest(name), self.assertRaises(ValueError):
                rc.image_colors(data)

    def test_route(self):
        srv = rc.Server(("127.0.0.1", 0), rc.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def post(body):
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/image",
                                         json.dumps(body).encode(), {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())

        code, r = post({"image": base64.b64encode(picture(((255, 0, 0), 60))).decode()})
        self.assertEqual((code, len(r["colors"])), (200, 3))
        for bad in ({}, {"image": 5}, {"image": "não é base64!"}, {"image": ["x"]}, {"image": "aGVsbG8="}):
            code, r = post(bad)
            self.assertEqual(code, 400, bad)
            self.assertIn("imagem", r["error"])
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["palettes.json"], "gravou algo em disco")


if __name__ == "__main__":
    unittest.main()
