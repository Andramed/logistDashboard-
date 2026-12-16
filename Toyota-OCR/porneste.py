"""Pornește local cele două servicii Demo dintr-o singură consolă."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent
URL = 'http://127.0.0.1:5173/toyota/import'


def install():
    marker = ROOT / '.venv' / 'demo-dependencies'
    files = ['requirements.txt', 'web/package.json', 'web/package-lock.json']
    digest = hashlib.sha256(b''.join((ROOT / f).read_bytes() for f in files)).hexdigest()
    if (marker.exists() and marker.read_text() == digest
            and (ROOT / 'web/node_modules/vite/bin/vite.js').exists()):
        return
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-r', 'requirements.txt'], check=True)
    subprocess.run([shutil.which('npm.cmd') or 'npm', 'ci'], cwd=ROOT / 'web', check=True)
    marker.write_text(digest)


def main():
    os.chdir(ROOT)
    for name in ('OPENAI_API_KEY', 'OPENAI_PROJECT_ID'):
        os.environ.pop(name, None)
    os.environ['TOYOTA_OCR_DATA'] = str(ROOT / 'data')
    for port in (8765, 5173):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(f"Portul {port} este ocupat. Oprește instanța veche.")
    install()
    children = []
    try:
        children.append(subprocess.Popen([sys.executable, '-B', 'mock_server.py']))
        children.append(subprocess.Popen(['node', 'node_modules/vite/bin/vite.js'], cwd=ROOT / 'web'))
        for _ in range(90):
            if any(child.poll() is not None for child in children):
                raise RuntimeError('Verifică dacă porturile 8765 și 5173 sunt libere.')
            try:
                with urlopen('http://127.0.0.1:5173/api/v1/toyota/settings', timeout=1) as response:
                    settings = json.load(response)
            except (OSError, ValueError):
                time.sleep(0.5)
                continue
            if settings['mode'] != 'demo' or settings['external_processing']:
                raise RuntimeError('Modul Demo este obligatoriu.')
            break
        else:
            raise TimeoutError('Serverul Demo nu răspunde.')
        print(URL, '  Ctrl+C pentru oprire.', flush=True)
        webbrowser.open(URL)
        while all(child.poll() is None for child in children):
            time.sleep(1)
        raise RuntimeError('Un serviciu s-a oprit.')
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
            child.wait()


if __name__ == '__main__':
    main()
