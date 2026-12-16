"""Verifică pornirea repetată și situațiile cu un singur serviciu activ."""
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
import unittest
from unittest.mock import patch

import porneste


class LauncherTest(unittest.TestCase):
    def launch(self, backend, frontend):
        with ExitStack() as stack:
            stack.enter_context(patch.object(porneste, 'listening',
                side_effect=lambda port: backend if port == porneste.BACKEND else frontend))
            for name in ('demo_api', 'toyota_ui'):
                stack.enter_context(patch.object(porneste, name, return_value=True))
            install = stack.enter_context(patch.object(porneste, 'install'))
            start = stack.enter_context(patch.object(porneste.subprocess, 'Popen'))
            start.return_value.poll.return_value = None
            stack.enter_context(patch.object(porneste.time, 'sleep', side_effect=KeyboardInterrupt))
            browser = stack.enter_context(patch.object(porneste.webbrowser, 'open'))
            stack.enter_context(patch.dict(porneste.os.environ))
            porneste.main()
            browser.assert_called_once_with(porneste.URL)
            self.assertEqual(start.call_count, int(not backend) + int(not frontend))
            self.assertEqual(start.return_value.terminate.call_count, start.call_count)
            return [call.args[0] for call in install.call_args_list]

    def test_existing_services(self):
        self.assertEqual(self.launch(True, True), [])

    def test_partial_or_fresh_start(self):
        self.assertEqual(self.launch(True, False), ['web'])
        self.assertEqual(self.launch(False, True), ['python'])
        self.assertEqual(self.launch(False, False), ['python', 'web'])

    def test_unrelated_http_server(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'<title>Another app</title>')

            def log_message(self, *args):
                pass

        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                for identify in (porneste.demo_api, porneste.toyota_ui):
                    with self.assertRaisesRegex(RuntimeError, 'Get-NetTCPConnection'):
                        porneste.already_running(server.server_port, identify)
            finally:
                server.shutdown()
                thread.join()
