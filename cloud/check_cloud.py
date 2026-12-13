"""Verificador na nuvem (GitHub Actions): roda os mesmos parsers do
Termux, grava histórico num SQLite em state/playframe.db e
publica JSON na raiz deste repo (catálogo/alertas/menores/histórico) para o app buscar.
Só preços e alertas — nenhum dado da conta PlayStation passa por aqui.
Push (Expo) só se EXPO_PUSH_TOKEN estiver nos secrets do repositório."""
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server import checker, store  # noqa: E402

DB = os.environ.get("PLAYFRAME_DB", "state/playframe.db")
OUT = os.environ.get("PLAYFRAME_OUT", ".")


def send_push(alerts):
    token = os.environ.get("EXPO_PUSH_TOKEN", "").strip()
    if not token or not alerts:
        print(f"[push] sem token ou sem alerta novo ({len(alerts)} alertas)")
        return
    messages = [{
        "to": token,
        "title": a.get("title") or "Promoção no Playframe",
        "body": a.get("message") or "",
        "sound": "default",
    } for a in alerts[:5]]
    req = urllib.request.Request(
        "https://exp.host/--/api/v2/push/send",
        data=json.dumps(messages).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        print("[push] Expo respondeu", res.status, res.read()[:300])


def main():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    store.init_db(db_path=DB)
    before = {a["id"] for a in store.alerts(db_path=DB, limit=500)}
    summary = checker.check_offers(db_path=DB)
    print("[resumo]", summary)
    catalog = store.catalog(db_path=DB)
    alerts = store.alerts(db_path=DB, limit=100)
    new_alerts = [a for a in alerts if a["id"] not in before]
    files = {
        "catalog.json": catalog,
        "alerts.json": {"alerts": alerts},
        "lowest.json": {"lowest": store.lowest(db_path=DB)},
        "history.json": {
            g["id"]: store.history(g["id"], db_path=DB)
            for g in catalog["games"]
        },
        "status.json": {"summary": summary, "checked_at": catalog["checked_at"],
                        "new_alerts": len(new_alerts)},
    }
    for name, payload in files.items():
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    try:
        send_push(new_alerts)
    except Exception as e:  # push falhar não derruba a conferência
        print("[push] erro:", e)


if __name__ == "__main__":
    main()
