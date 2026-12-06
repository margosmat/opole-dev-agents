import argparse
import sys
from urllib.error import URLError

from .core import fixture_model, ollama_model, run_agent


def main():
    parser = argparse.ArgumentParser(description="Minimalny agent ReAct bez frameworka")
    parser.add_argument("task", nargs="?", default="Jaki jest status zamówienia Z-1001?")
    parser.add_argument("--mode", choices=("fixture", "local"), default="fixture")
    parser.add_argument("--max-steps", type=int, default=6)
    args = parser.parse_args()
    if args.max_steps < 1:
        parser.error("--max-steps musi być dodatnie")
    if args.mode == "fixture" and args.task != parser.get_default("task"):
        parser.error("Fixture odtwarza tylko domyślne pytanie o Z-1001. Użyj --mode local dla własnego zadania.")
    print("Tryb: " + ("fixture (scenariusz bez modelu)" if args.mode == "fixture" else "local (Bielik / Ollama)"))
    try:
        print("\nFinal: " + run_agent(args.task, fixture_model if args.mode == "fixture" else ollama_model, max_steps=args.max_steps))
    except (URLError, TimeoutError, ValueError, KeyError, RuntimeError) as error:
        print(f"Błąd agenta: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
