"""API HTTP JSON do Playframe + agendador de conferencia.

Rodar:  python3 server/app.py        (a partir de checkpoint-app/)
Env:    PLAYFRAME_PORT=8788  PLAYFRAME_INTERVAL_HOURS=2
        PLAYFRAME_DELAY=1.5  PLAYFRAME_DB=...  PLAYFRAME_NO_SCHEDULER=1

Sem autenticacao na v1: pensado para rede local/Termux. Nao exponha
direto na internet sem um proxy com autenticacao na frente.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import checker, store  # noqa: E402

PORT = int(os.environ.get("PLAYFRAME_PORT", os.environ.get("CHECKPOINT_PORT", "8788")))
INTERVAL_HOURS = float(os.environ.get("PLAYFRAME_INTERVAL_HOURS", os.environ.get("CHECKPOINT_INTERVAL_HOURS", "2")))
_check_lock = threading.Lock()


def run_check(**kwargs):
    if not _check_lock.acquire(blocking=False):
        return {"skipped": "conferencia ja em andamento"}
    try:
        return checker.check_offers(**kwargs)
    finally:
        _check_lock.release()


def scheduler():
    # primeira conferencia logo apos subir; depois a cada INTERVAL_HOURS
    while True:
        try:
            print("[agendador]", run_check(), flush=True)
        except Exception as e:  # agendador nunca morre por uma rodada ruim
            print("[agendador] erro:", e, flush=True)
        threading.Event().wait(INTERVAL_HOURS * 3600)


class Handler(BaseHTTPRequestHandler):
    def _send(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send({}, status=204)

    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        try:
            if url.path == "/api/health":
                self._send({"status": "ok", "time": store.now_iso(),
                            "interval_hours": INTERVAL_HOURS})
            elif url.path == "/api/catalog":
                self._send(store.catalog())
            elif url.path == "/api/alerts":
                self._send({"alerts": store.alerts(
                    limit=int(query.get("limit", ["100"])[0]))})
            elif url.path == "/api/history":
                game_id = query.get("game_id", [None])[0]
                if not game_id:
                    self._send({"error": "informe ?game_id=X"}, 400)
                else:
                    self._send({"game_id": game_id,
                                "history": store.history(game_id)})
            elif url.path == "/api/lowest":
                self._send({"lowest": store.lowest()})
            elif url.path == "/api/coupons":
                self._send({"coupons": store.coupons()})
            elif url.path == "/api/targets":
                self._send({"targets": store.targets()})
            else:
                self._send({"error": "rota nao encontrada"}, 404)
        except Exception as e:
            self._send({"error": str(e)}, 500)

    def do_POST(self):
        url = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            if url.path == "/api/targets":
                game_id, target = payload.get("game_id"), payload.get("target_pix")
                if not game_id or not isinstance(target, (int, float)) or target <= 0:
                    self._send({"error": "envie {game_id, target_pix>0}"}, 400)
                    return
                self._send(store.set_target(game_id, target), 201)
            elif url.path == "/api/check":
                # conferencia manual (sincrona; pode levar minutos no catalogo todo)
                stores = payload.get("stores")
                game_ids = payload.get("game_ids")
                self._send(run_check(stores=stores, game_ids=game_ids))
            else:
                self._send({"error": "rota nao encontrada"}, 404)
        except (ValueError, TypeError) as e:
            self._send({"error": f"JSON invalido: {e}"}, 400)
        except Exception as e:
            self._send({"error": str(e)}, 500)

    def log_message(self, fmt, *args):
        print("[http]", fmt % args, flush=True)


def main():
    store.init_db()
    if not os.environ.get("PLAYFRAME_NO_SCHEDULER", os.environ.get("CHECKPOINT_NO_SCHEDULER")):
        threading.Thread(target=scheduler, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Playframe server em http://0.0.0.0:{PORT} "
          f"(conferencia a cada {INTERVAL_HOURS}h)", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
