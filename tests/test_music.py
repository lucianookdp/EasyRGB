"""Modo música: o volume não muda o efeito, as batidas movem as cores e o brilho fica cheio."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import rgb_controller as rc  # noqa: E402


class Music(unittest.TestCase):
    def run_song(self, loud, seconds=6, speed=3):
        """Batida forte a cada 0,5 s sobre um fundo; devolve quanto a paleta andou em cada quadro."""
        m, moves, last = {}, [], 0.0
        for i in range(int(seconds * 20)):
            rc.music_step(m, loud if i % 10 == 0 else loud * 0.4, 0.05, speed)
            moves.append(m["shift"] - last)
            last = m["shift"]
        return moves

    def test_volume_does_not_change_the_effect(self):
        for quiet, loud in zip(self.run_song(0.05), self.run_song(0.9)):
            self.assertAlmostEqual(quiet, loud, places=6)

    def test_beats_move_the_colors_much_more_than_the_rest(self):
        moves = self.run_song(0.8)[40:]
        self.assertGreater(max(moves), 4 * sorted(moves)[len(moves) // 2])

    def test_colors_keep_full_brightness(self):
        cols = rc.effect_colors("musica", [(255, 0, 0), (0, 0, 255)], [(0, 0, 0)] * 8, [(i / 7, 0.5) for i in range(8)],
                                False, 1.0, 3, {"shift": 0.3, "idx": 0})
        self.assertTrue(all(max(c) >= 127 and sum(c) >= 254 for c in cols))
        self.assertGreater(len(set(cols)), 2)

    def test_beats_found_in_loud_compressed_music(self):
        m = {}
        for i in range(200):   # 10 s a 120 BPM: fundo quase no máximo, o bumbo sobe só um pouco
            rc.music_step(m, 0.95 if i % 10 == 0 else 0.82 + 0.02 * (i % 3), 0.05, 3)
        self.assertTrue(17 <= m["hits"] <= 22, m["hits"])

    def test_silence_has_no_beats(self):
        m = {}
        for _ in range(100):
            rc.music_step(m, 0.0, 0.05, 3)
        self.assertEqual(m.get("hits", 0), 0)

    def test_every_style_reacts_and_never_gets_darker(self):
        pal, pos = [(255, 0, 0), (0, 0, 255)], [(i / 7, 0.5) for i in range(8)]
        for style in rc.MUSIC_STYLES:
            m, seen = {}, set()
            for i in range(40):
                shift = rc.music_step(m, 0.9 if i % 10 == 0 else 0.3, 0.05, 3, 0.5)
                cols = rc.music_colors(pal, pal * 4, pos, {"music": m, "style": style, "shift": shift})
                self.assertTrue(all(sum(c) >= 254 for c in cols), style)
                seen.add(tuple(cols))
            self.assertGreater(len(seen), 1, style)


class Bass(unittest.TestCase):
    def level(self, hz, rate=48000, ch=2):
        """Energia do grave de uma senoide de 16 bits, com a mesma conta que o medidor usa."""
        import math
        frames = rate // 3000
        block, alpha = ch * frames, 1 - math.exp(-2 * math.pi * 150 / (rate / frames))
        a = [int(20000 * math.sin(2 * math.pi * hz * i / rate)) for i in range(rate) for _ in range(ch)]
        total, n, _ = rc.bass_energy(a, block, alpha)
        return math.sqrt(total / n)

    def test_bass_passes_treble_does_not(self):
        self.assertGreater(self.level(80), 5 * self.level(2000))
        self.assertGreater(self.level(80), 5 * self.level(8000))

    def test_silence_is_zero(self):
        total, n, _ = rc.bass_energy([0] * 3200, 32, 0.1)
        self.assertEqual(total, 0.0)
        self.assertGreater(n, 0)


if __name__ == "__main__":
    unittest.main()
