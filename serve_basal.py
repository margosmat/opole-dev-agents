"""Start the decision server with the flags required by Basal 3.0 mini."""

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from model_config import BASAL_MLX_MODEL, BASAL_MODEL


def command(backend: str, host: str, port: int, executable: str = "basal-serve") -> list[str]:
    options = {
        "mlx": ["--model", BASAL_MLX_MODEL, "--mode", "mlx", "--mlx-forward", "metal"],
        "cuda": ["--model", BASAL_MODEL, "--mode", "fast", "--llama-graph", "on", "--template-prefix", "off"],
    }
    return [executable, *options[backend], "--host", host, "--port", str(port)]


def main():
    parser = argparse.ArgumentParser(description="Basal 3.0 mini: lokalny serwer decyzji")
    apple_silicon = platform.system() == "Darwin" and platform.machine() == "arm64"
    parser.add_argument("--backend", choices=("mlx", "cuda"), default="mlx" if apple_silicon else None)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18081)
    parser.add_argument("--dry-run", action="store_true", help="Pokaż komendę bez pobierania i uruchamiania modelu")
    args = parser.parse_args()
    if args.backend is None:
        parser.error("Podaj --backend cuda dla NVIDIA. Dla CPU użyj wariantu GGUF/Ollama opisanego w README.")
    if not 1 <= args.port <= 65535:
        parser.error("--port musi mieścić się w zakresie 1–65535")
    executable = shutil.which("basal-serve") or str(Path(sys.executable).with_name("basal-serve"))
    cmd = command(args.backend, args.host, args.port, executable)
    print(subprocess.list2cmdline(cmd), flush=True)
    if args.dry_run:
        return 0
    env = dict(os.environ)
    env.setdefault("HF_HOME", str(Path(__file__).resolve().parent / ".adk/huggingface"))
    try:
        return subprocess.call(cmd, env=env)
    except FileNotFoundError:
        print("Brak basal-serve. Uruchom uv sync --locked.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
