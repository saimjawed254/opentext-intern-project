"""Entry point for the AI-Powered Cloud Cost Optimizer CLI."""

import argparse
import sys

from src.cli.menu import main


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI-Powered Cloud Cost Optimizer")
    parser.add_argument(
        "--menu",
        action="store_true",
        help="Run in classic numbered menu mode (1-5) instead of continuous session mode.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = _parse_args()
    sys.exit(main(use_menu=args.menu))
