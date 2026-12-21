"""Lansatorul OpenAI nu transmite cheia sau documentele proceselor auxiliare."""
import asyncio
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from openai_orders import Credentials
import start_openai as desktop


class PrivateLauncherTests(unittest.TestCase):
    def test_port_in_use_prevents_another_launch(self):
        with (patch.object(desktop, 'listening', return_value=True),
              patch.object(desktop, 'install') as install,
              patch.object(desktop.webbrowser, 'open') as browser,
              patch.object(desktop.os, 'chdir')):
            with self.assertRaisesRegex(RuntimeError, '8765'):
                desktop.run()
            install.assert_not_called()
            browser.assert_not_called()

    def test_source_order_matches_windows_and_package_needs_no_node(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            web = root / 'web'
            names = ['web/package.json', 'web/package-lock.json', 'web/index.html',
                     'web/tsconfig.json', 'web/vite.config.ts', 'examples/Toyota-DEMO.pdf',
                     'web/src/Review.tsx', 'web/src/api/contract.ts', 'web/public/toyota.svg']
            digest = hashlib.sha256()
            for name in sorted(names):
                path = root / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(b'fixture')
                digest.update(name.encode())
                digest.update(b'fixture')
            dist = web / 'dist'
            dist.mkdir()
            (dist / 'index.html').write_bytes(b'packaged')
            (dist / '.toyota-build').write_text(digest.hexdigest())
            with (patch.object(desktop, 'WEB', web), patch.object(desktop, 'ROOT', root),
                  patch.object(desktop.shutil, 'which', return_value=None) as npm,
                  patch.object(desktop.subprocess, 'run') as run):
                self.assertEqual(desktop.build_web(), dist)
                npm.assert_not_called()
                (web / 'src' / 'Review.tsx').write_bytes(b'updated')
                with self.assertRaisesRegex(RuntimeError, 'Node.js'):
                    desktop.build_web()
                run.assert_not_called()

    def test_launch_session_local_only_and_key_absent_from_child_processes(self):
        secret = 'not-a-real-key'
        env = {'OPENAI_API_KEY': secret, 'OPENAI_PRIVATE_API_KEY': secret,
               'VITE_OPENAI_API_KEY': secret, 'SYSTEMROOT': 'local'}
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch.object(desktop.os, 'chdir'))
        self.enterContext(patch.object(desktop, 'listening', return_value=False))

        def safe(*args):
            self.assertNotIn(secret, str(args))
            self.assertNotIn(secret, os.environ.values())
            self.assertEqual(os.environ['SYSTEMROOT'], 'local')
            return desktop.WEB / 'dist'

        class Server:
            def __init__(self, config):
                self.config = config

            async def startup(self, sockets=None):
                self.started = True

            def run(self):
                asyncio.run(self.startup())

        self.enterContext(patch.object(desktop, 'install', side_effect=safe))
        self.enterContext(patch.object(desktop, 'build_web', side_effect=safe))
        self.enterContext(patch('uvicorn.Server', Server))
        config = self.enterContext(patch('uvicorn.Config'))
        read = self.enterContext(patch('openai_orders.credentials', return_value=Credentials(secret)))
        create = self.enterContext(patch('local_server.create_app'))
        browser = self.enterContext(patch.object(desktop.webbrowser, 'open', side_effect=safe))
        console = StringIO()
        with redirect_stdout(console):
            desktop.run()
        self.assertNotIn(secret, console.getvalue())
        self.assertEqual(read.call_args.kwargs['env']['OPENAI_PRIVATE_API_KEY'], secret)
        self.assertEqual(create.call_args.kwargs['config'].key, secret)
        token = create.call_args.kwargs['session_token']
        self.assertGreaterEqual(len(token), 32)
        browser.assert_called_once_with('http://127.0.0.1:8765/toyota/import#session=' + token)
        self.assertEqual(config.call_args.kwargs['host'], '127.0.0.1')
        self.assertFalse(config.call_args.kwargs['access_log'])
        self.assertFalse(config.call_args.kwargs['proxy_headers'])


if __name__ == '__main__':
    unittest.main()
