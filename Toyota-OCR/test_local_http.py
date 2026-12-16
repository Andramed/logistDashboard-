"""Verifică baza de date prin două procese succesive ale serviciului."""
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pilot import SAMPLE


@contextmanager
def serve(directory):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    command = ("from local_server import create_app; from pathlib import Path; import sys,uvicorn; "
               "uvicorn.run(create_app(Path(sys.argv[1])),host='127.0.0.1',port=int(sys.argv[2]),log_level='error')")
    server = subprocess.Popen([sys.executable, "-B", "-c", command, directory, str(port)],
                              cwd=Path(__file__).parent)
    def request(path, method="GET", data=None, origin=None):
        headers = {"Host": "127.0.0.1:8765"}
        if origin:
            headers["Origin"] = origin
        if data is not None:
            if isinstance(data, bytes):
                headers["Content-Type"] = "application/pdf"
            else:
                headers["Content-Type"] = "application/json"
                data = json.dumps(data).encode()
        req = Request(f"http://127.0.0.1:{port}/api/v1/toyota"+path, data, headers, method=method)
        with urlopen(req, timeout=5) as response:
            if response.headers.get_content_type() == "application/pdf":
                return response.read()
            return json.load(response)
    try:
        until = time.monotonic() + 15
        while True:
            try:
                request("/settings")
                break
            except URLError:
                if server.poll() is not None or time.monotonic() > until:
                    raise
                time.sleep(0.1)
        yield request
    finally:
        server.terminate()
        server.wait(timeout=10)


class LocalHttpTests(unittest.TestCase):
    def test_persistent_draft_and_access(self):
        pdf = SAMPLE.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            with serve(directory) as request:
                first = request("/imports", "POST", pdf)
                path = "/imports/" + first["id"]
                request(path + "/recognize", "POST", {"revision": first["revision"], "approve_external": False})
                until = time.monotonic() + 5
                while (job := request(path))["status"] == "processing" and time.monotonic() < until:
                    time.sleep(0.05)
                self.assertEqual(job["status"], "review")
                draft = job["draft"]
                draft["orders"].reverse()
                draft["source_orders"] = [[1], [0]]
                draft["orders"][0]["truck"] = "LTM 007"
                saved = request(path + "/draft", "PUT", {"revision": job["revision"], "draft": draft})
            with serve(directory) as request:
                self.assertEqual(request(path), saved)
                self.assertEqual(request("/imports", "POST", pdf), saved)
                self.assertEqual(request(path + "/source"), pdf)
                self.assertEqual(saved["draft"]["source_orders"], [[1], [0]])
                self.assertEqual(saved["draft"]["orders"][0]["truck"], "LTM 007")
                self.assertEqual(saved["extraction"], job["extraction"])
                with self.assertRaises(HTTPError) as denied:
                    request(path, origin="https://example.invalid")
                self.assertEqual(denied.exception.code, 403)
                with self.assertRaises(HTTPError) as missing:
                    request("/imports/unknown/source")
                self.assertEqual(missing.exception.code, 404)

    def test_resume_processing_on_startup(self):
        from domain import Start
        from local_store import Store
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory) / "imports.sqlite3")
            _, job = store.upload(SAMPLE.read_bytes())
            store.apply(job.id, Start(revision=job.revision, approve_external=False))
            with serve(directory) as request:
                resumed = request("/imports/" + job.id)
                self.assertEqual(resumed["status"], "review")
                self.assertEqual(len(resumed["draft"]["orders"]), 2)
