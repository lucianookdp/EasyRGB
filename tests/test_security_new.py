"""Rotas novas (recentes, capa, relatório, estrela): só a janela do app fala com elas; site aberto no navegador não."""
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_robustness import Isolated, rc  # noqa: E402


class NewRoutesAreLocalOnly(Isolated):
    def test_cross_site_and_wrong_host_are_refused(self):
        srv = rc.Server(("127.0.0.1", 0), rc.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]

        def get(path, **headers):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code
        for path in ("/api/history", "/api/history/0", "/api/report", "/api/cover/730"):
            with self.subTest(path):
                self.assertEqual(get(path, Origin="http://evil.example"), 403)
                self.assertEqual(get(path, **{"Sec-Fetch-Site": "cross-site"}), 403)
                self.assertEqual(get(path, Host="evil.example"), 403)
                self.assertNotEqual(get(path), 403)   # a janela do app continua passando


if __name__ == "__main__":
    unittest.main()
