"""Punct de pornire explicit pentru recunoașterea privată pe un singur calculator."""
import hashlib
import mimetypes
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import webbrowser

from porneste import BACKEND, ROOT, install, listening

WEB = ROOT / 'web'


def web_version():
    digest = hashlib.sha256()
    paths = [WEB / name for name in ('package.json', 'package-lock.json', 'index.html',
                                      'tsconfig.json', 'vite.config.ts')]
    paths.extend([ROOT / 'examples' / 'Toyota-DEMO.pdf'])
    for directory in ('src', 'public'):
        paths.extend(path for path in (WEB / directory).rglob('*') if path.is_file())
    # Folosim aceeași ordine în arhiva compilată pe Linux și la pornirea pe Windows.
    relative = {path.relative_to(ROOT).as_posix(): path for path in paths}
    for name, path in sorted(relative.items()):
        digest.update(name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def build_web():
    dist = WEB / 'dist'
    stamp = dist / '.toyota-build'
    current = web_version()
    if (dist / 'index.html').is_file() and stamp.is_file() and stamp.read_text() == current:
        return dist
    npm = shutil.which('npm.cmd') or shutil.which('npm')
    if not npm:
        raise RuntimeError('Ai nevoie de Node.js 24 pentru a compila interfața din surse.')
    install('web', ['web/package.json', 'web/package-lock.json'], [npm, 'ci'], WEB,
            WEB / 'node_modules/vite/bin/vite.js')
    subprocess.run([npm, 'run', 'build'], cwd=WEB, check=True)
    stamp.write_text(current)
    return dist


def run():
    os.chdir(ROOT)
    if listening(BACKEND):
        raise RuntimeError('Portul 8765 este ocupat. Oprește consola Toyota veche cu Ctrl+C și repornește.')
    # Nu propagăm secretele către pip, npm, browser sau procesele de randare.
    private_env = {key: os.environ.pop(key) for key in list(os.environ)
                   if key.upper().startswith(('OPENAI_', 'VITE_OPENAI_'))}
    install('python', ['requirements.txt'],
            [sys.executable, '-m', 'pip', 'install', '-r', 'requirements.txt'], ROOT, Path(sys.executable))
    dist = build_web()
    import uvicorn
    from local_server import create_app
    from openai_orders import credentials

    config = credentials(env=private_env)
    token = secrets.token_urlsafe(32)
    for ext in ('.js', '.mjs'):
        mimetypes.add_type('text/javascript', ext)
    mimetypes.add_type('text/css', '.css')
    app = create_app(ROOT / 'data', config=config, session_token=token, web_dist=dist)

    class DesktopServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                url = f'http://127.0.0.1:{BACKEND}/toyota/import#session={token}'
                print('Toyota / Ordere · OpenAI')
                print('Cheie detectată local.' if config.configured else
                      'Lipsește cheia. Verifică OPENAI_API_KEY în Toyota-OCR/.env, apoi repornește.')
                print('Păstrează consola deschisă. Ctrl+C pentru oprire.')
                print('Link local de sesiune. Nu îl distribui și nu trimite capturi ale consolei.')
                print(url, flush=True)
                try:
                    webbrowser.open(url)
                except (webbrowser.Error, OSError):
                    print('Deschide manual linkul local de mai sus în browser.')

    DesktopServer(uvicorn.Config(app, host='127.0.0.1', port=BACKEND, access_log=False,
                                 proxy_headers=False, log_level='warning')).run()


if __name__ == '__main__':
    try:
        run()
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
