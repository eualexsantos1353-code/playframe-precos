"""Conferencia unica via CLI.

  python3 -m server.check                 # catalogo todo
  python3 server/check.py --store dw      # so uma loja
  python3 -m server.check --game gta-v --limit 4
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import checker, store  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="Confere precos das lojas uma vez")
    ap.add_argument("--store", action="append", help="ngcp|fonte|dw|rafa (repetivel)")
    ap.add_argument("--game", action="append", help="id do jogo (repetivel)")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--delay", type=float, default=checker.DELAY)
    args = ap.parse_args()
    store.init_db()
    summary = checker.check_offers(stores=args.store, game_ids=args.game,
                                   limit=args.limit, delay=args.delay)
    print("Resumo:", summary)
    return 0 if summary["error"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
