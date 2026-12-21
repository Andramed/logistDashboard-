"""Pornește local serviciile lipsă și deschide interfața Toyota."""
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import webbrowser

ROOT = Path(__file__).resolve().parent
BACKEND = 8765
FRONTEND = 5173
URL = f'http://127.0.0.1:{FRONTEND}/toyota/import'


def install(name, files, command, directory, executable):
    marker = ROOT / '.venv' / f'demo-{name}-dependencies'
    digest = hashlib.sha256(b''.join((ROOT / f).read_bytes() for f in files)).hexdigest()
    if marker.is_file() and marker.read_text() == digest and executable.is_file():
        return
    subprocess.run(command, cwd=directory, check=True)
    marker.write_text(digest)


def listening(port):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(('127.0.0.1', port)) == 0


def read_local(port, path):
    conn = HTTPConnection('127.0.0.1', port, timeout=1)
    try:
        conn.request('GET', path)
        response = conn.getresponse()
        if response.status == 200:
            return response.read(16_384)
    except (OSError, HTTPException):
        pass
    finally:
        conn.close()
    return b''


def demo_api(port):
    try:
        settings = json.loads(read_local(port, '/api/v1/toyota/settings'))
    except (ValueError, UnicodeError):
        return False
    if isinstance(settings, dict) and settings.get('mode') == 'demo':
        try:
            storage = json.loads(read_local(port, '/api/v1/toyota/storage'))
        except ValueError:
            raise RuntimeError('Rulează backendul Demo vechi. Închide consola veche cu Ctrl+C '
                               'și pornește din nou PORNESTE.bat pentru versiunea cu SQLite.')
        if storage != {'storage': 'sqlite'}:
            return False
        if os.name == "nt" and not settings.get("local_ocr"):
            raise RuntimeError("Rulează o versiune fără OCR local. Oprește consola veche cu Ctrl+C "
                               "și repornește PORNESTE.bat.")
    return (isinstance(settings, dict) and settings.get('mode') == 'demo'
            and settings.get('external_processing') is False
            and settings.get('may_incur_cost') is False)


def toyota_ui(port):
    page = read_local(port, '/toyota/import')
    return b'<title>Toyota / Import OCR' in page and b'/src/main.tsx' in page


def already_running(port, identify):
    if not listening(port):
        return False
    if identify(port):
        return True
    raise RuntimeError(
        f'Portul {port} este ocupat. Serviciul Toyota Demo nu a putut fi identificat.\n'
        'Pentru a vedea procesul, rulează în PowerShell:\n'
        f'Get-NetTCPConnection -LocalPort {port} -State Listen | '
        'ForEach-Object { Get-Process -Id $_.OwningProcess }'
    )


def main():
    os.chdir(ROOT)
    for name in list(os.environ):
        if name.upper().startswith(('OPENAI_', 'VITE_OPENAI_')):
            os.environ.pop(name, None)
    os.environ['TOYOTA_OCR_DATA'] = str(ROOT / 'data')
    backend = already_running(BACKEND, demo_api)
    frontend = already_running(FRONTEND, toyota_ui)
    if not backend:
        install('python', ['requirements.txt'],
                [sys.executable, '-m', 'pip', 'install', '-r', 'requirements.txt'],
                ROOT, Path(sys.executable))
    vite = ROOT / 'web/node_modules/vite/bin/vite.js'
    if not frontend:
        install('web', ['web/package.json', 'web/package-lock.json'],
                [shutil.which('npm.cmd') or 'npm', 'ci'], ROOT / 'web', vite)
    children = []
    try:
        if not backend:
            children.append(subprocess.Popen([sys.executable, '-B', 'local_server.py']))
        if not frontend:
            children.append(subprocess.Popen(['node', str(vite)], cwd=ROOT / 'web'))
        for _ in range(90 if children else 1):
            if any(child.poll() is not None for child in children):
                raise RuntimeError('Un serviciu Toyota s-a oprit în timpul pornirii.')
            if toyota_ui(FRONTEND) and demo_api(FRONTEND):
                break
            time.sleep(0.5)
        else:
            raise RuntimeError('Interfața Toyota nu poate comunica cu backendul Demo. '
                               'Verifică ferestrele aplicației pentru detalii.')
        print(URL, flush=True)
        webbrowser.open(URL)
        if children:
            print('Ctrl+C pentru oprirea serviciilor pornite din această fereastră.', flush=True)
            while all(child.poll() is None for child in children):
                time.sleep(1)
            raise RuntimeError('Un serviciu Toyota s-a oprit.')
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
            child.wait()


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
