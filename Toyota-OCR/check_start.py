"""Rulează testele API și clientul TypeScript pe un server temporar local."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import HTTPServer

ROOT = Path(__file__).resolve().parent


def main():
    node = shutil.which("node")
    if not node:
        raise SystemExit("Nu găsesc Node.js. Pentru proba TypeScript folosește Node.js 24.")
    from budget import Ledger
    from mock_server import Demo, Handler

    class TestHandler(Handler):
        def handle_api(self):
            # Numai portul local al acestei probe. Codul serverului livrat rămâne intact.
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.send_error(403)
            self.headers.replace_header("Host", "127.0.0.1:8765")
            return super().handle_api()

        do_GET = do_POST = do_PUT = handle_api

    def run(*cmd):
        subprocess.run(cmd, check=True, cwd=ROOT, timeout=90, env=env)

    with tempfile.TemporaryDirectory(prefix="toyota-demo-") as work:
        env = dict(os.environ, TOYOTA_OCR_DATA=work, PYTHONUTF8="1")
        for key in list(env):
            if key.upper().startswith(('OPENAI_', 'VITE_OPENAI_')):
                env.pop(key)
        run(sys.executable, "-B", "generate_types.py", "--check")
        run(sys.executable, "-B", "-m", "unittest", "-q")
        TestHandler.api = Demo(Ledger(Path(work) / "demo.sqlite3"))
        with HTTPServer(("127.0.0.1", 0), TestHandler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                run(node, "--experimental-strip-types", "web/test/demo.mjs",
                    f"http://127.0.0.1:{server.server_port}")
            finally:
                server.shutdown()
                thread.join(5)


if __name__ == "__main__":
    try:
        main()
    except ModuleNotFoundError as e:
        sys.exit(f"Lipsește {e.name}. Instalează dependențele din requirements.txt în mediul virtual.")
    except subprocess.CalledProcessError as e:
        sys.exit(e.returncode)
