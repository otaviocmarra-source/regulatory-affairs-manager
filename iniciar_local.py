"""Inicia o Streamlit local e abre o navegador quando o servidor responde."""

import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def main():
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    root = Path(__file__).resolve().parent
    command = [
        sys.executable, "-m", "streamlit", "run", "app.py", "--server.address", "127.0.0.1",
        "--server.port", str(port),
    ]
    print(f"Endereço do aplicativo: {url}", flush=True)
    server = subprocess.Popen(command, cwd=root, env={**os.environ, "PYTHONUTF8": "1"})
    try:
        until = time.monotonic() + 40
        while time.monotonic() < until and server.poll() is None:
            try:
                with urllib.request.urlopen(f"{url}/_stcore/health", timeout=1) as response:
                    if response.status == 200:
                        webbrowser.open(url)
                        break
            except (urllib.error.URLError, OSError):
                time.sleep(0.5)
        return server.wait()
    except KeyboardInterrupt:
        server.terminate()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
