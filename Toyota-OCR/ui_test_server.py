"""Backend separat pentru probele în Chromium, cu spațiu SQLite propriu."""
from pathlib import Path
from tempfile import TemporaryDirectory
import uvicorn

from local_server import create_app

if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        uvicorn.run(create_app(Path(directory)), host="127.0.0.1", port=8766,
                    access_log=False, proxy_headers=False)
