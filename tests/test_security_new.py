"""Rotas novas (recentes, capa, relatório, estrela): só a janela do app fala com elas; site aberto no navegador não."""
import sys
import threading
import time
import unittest
from unittest import mock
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


class QuitForInstaller(Isolated):
    """O instalador fecha o app por /api/quit (o taskkill não alcança um app de administrador)."""

    def _post(self, port, **headers):
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/quit", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_quit_is_local_only_and_closes_the_app(self):
        srv = rc.Server(("127.0.0.1", 0), rc.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]
        before = len(rc._exit_attempts)
        self.assertEqual(self._post(port, Origin="http://evil.example"), 403)
        self.assertEqual(self._post(port, **{"Sec-Fetch-Site": "cross-site"}), 403)
        self.assertEqual(self._post(port, Host="evil.example"), 403)
        time.sleep(0.6)
        self.assertEqual(len(rc._exit_attempts), before)   # nada fechou
        self.assertEqual(self._post(port), 200)
        for _ in range(30):
            if len(rc._exit_attempts) > before:
                break
            time.sleep(0.2)
        self.assertEqual(len(rc._exit_attempts), before + 1)

    def test_phone_cannot_quit_the_app(self):
        import phone
        self.assertNotIn("quit", phone.COMMANDS)
        self.assertNotIn("sair", phone.COMMANDS)

    def test_sair_without_a_running_app_does_nothing(self):
        with mock.patch.object(rc, "UI_PORT", 1):   # porta fechada
            self.assertFalse(rc.ask_running_app_to_quit())

    def test_stop_openrgb_asks_for_permission_only_when_plain_kill_is_denied(self):
        calls = []
        running = iter([True, False])   # depois do taskkill ainda roda; depois do pedido de administrador, não
        with mock.patch.object(rc, "openrgb_open", lambda: next(running)), \
                mock.patch.object(rc.subprocess, "run", lambda cmd, **kw: calls.append(cmd)):
            self.assertTrue(rc.stop_openrgb())
        self.assertEqual([c[0] for c in calls], ["schtasks", "taskkill", "powershell"])   # a tarefa dele, à força, com pedido
        self.assertIn("RunAs", calls[2][-1])
        calls.clear()
        with mock.patch.object(rc, "openrgb_open", lambda: False), \
                mock.patch.object(rc.subprocess, "run", lambda cmd, **kw: calls.append(cmd)):
            self.assertTrue(rc.stop_openrgb())
        self.assertEqual([c[0] for c in calls], ["schtasks", "taskkill"])   # bastou: nenhum aviso de administrador


if __name__ == "__main__":
    unittest.main()
