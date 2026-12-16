"""Verificador na nuvem (GitHub Actions): roda os mesmos parsers do
Termux, grava histórico num SQLite em state/playframe.db e
publica JSON na raiz deste repo (catálogo/alertas/menores/histórico) para o app buscar.
Só preços e alertas — nenhum dado da conta PlayStation passa por aqui.
Push FCM só com os secrets FCM_DEVICE_TOKEN + FCM_SERVICE_ACCOUNT_JSON;
alvos/regras pessoais só via secret PLAYFRAME_PUSH_CONFIG_JSON."""
import json
import os
import time
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server import auto, checker, store  # noqa: E402

DB = os.environ.get("PLAYFRAME_DB", "state/playframe.db")
OUT = os.environ.get("PLAYFRAME_OUT", ".")


def _push_config():
    """Config pessoal (alvos, jogos que ele já tem, gêneros, regras) vem
    SÓ de secret do repo (PLAYFRAME_PUSH_CONFIG_JSON) — nunca de arquivo
    no repo público. Sem o secret, push é genérico (queda/flash/cupom)."""
    raw = os.environ.get("PLAYFRAME_PUSH_CONFIG_JSON", "").strip()
    if not raw:
        return {}
    try:
        cfg = json.loads(raw)
        if not isinstance(cfg, dict):
            return {}
        # Usuario pediu radar ligado ("quero tudo"): PLAYFRAME_RADAR=1 no
        # workflow liga o radar sem precisar reescrever o secret (que
        # guarda alvos/jogos/generos e nao pode ser lido de volta).
        if os.environ.get("PLAYFRAME_RADAR") == "1":
            cfg.setdefault("prefs", {})["radar"] = True
        return cfg
    except Exception:
        print("[push] PLAYFRAME_PUSH_CONFIG_JSON invalido, ignorando")
        return {}


def _sold_out(catalog, game_id, store_id):
    return any(o.get("store") == store_id and o.get("available") is False
               for g in catalog["games"] if g["id"] == game_id for o in g["offers"])


def _alert_allowed(alert, catalog, cfg):
    """Anti-spam, radar e 'ja tenho' tambem no push com app fechado."""
    if _sold_out(catalog, alert.get("game_id"), alert.get("store")):
        return False
    if alert.get("type") in ("coupon", "target_hit"):
        return True
    prefs = cfg.get("prefs") or {}
    owned = set(cfg.get("owned") or [])
    if prefs.get("hideOwned", True) and alert.get("game_id") in owned:
        return False
    # Radar ADITIVO: queda >=15% sempre avisa; com radar ligado, genero
    # dele/casal/DLC de jogo dele/alvo avisa tambem em queda >=5%.
    genres = cfg.get("genres") or []
    game = next((g for g in catalog["games"] if g["id"] == alert.get("game_id")), None)
    target_ids = {t.get("game_id") for t in (cfg.get("targets") or [])}
    dlc_of_owned = bool(game and game.get("baseGameId") in owned)
    radar_match = bool(game and (dlc_of_owned or game.get("couple")
                                 or game.get("genre") in genres
                                 or game["id"] in target_ids))
    if prefs.get("antiSpam", True):
        old, new = alert.get("old_pix"), alert.get("new_pix")
        pct = (old - new) / old * 100 if old and new else None
        big = pct is not None and pct >= 15
        radar_drop = bool(prefs.get("radar") and radar_match
                          and pct is not None and pct >= 5)
        if alert.get("type") != "flash_sale" and not big and not radar_drop:
            return False
    return True


def _target_alerts(catalog, cfg, seen_path="state/target_hits.json"):
    """Alvo de preco pela nuvem: alvos vem do secret, preco vem da
    conferencia real. Avisa uma vez por preco (nao repete o mesmo hit)."""
    targets = cfg.get("targets") or []
    if not targets:
        return []
    try:
        with open(seen_path, encoding="utf-8") as f:
            seen = json.load(f)
    except Exception:
        seen = {}
    out = []
    games = {g["id"]: g for g in catalog["games"]}
    for t in targets:
        game = games.get(t.get("game_id"))
        target = t.get("target_pix")
        if not game or target is None:
            continue
        offers = [o for o in game["offers"]
                  if o.get("primary") and o.get("available") is not False]
        if not offers:
            continue
        best = min(offers, key=lambda o: o["primary"]["pix"])
        pix = best["primary"]["pix"]
        if pix <= target and seen.get(game["id"]) != pix:
            seen[game["id"]] = pix
            out.append({
                "id": f"target-{game['id']}-{pix}",
                "type": "target_hit",
                "game_id": game["id"],
                "title": game["title"],
                "message": "Primaria por R$ %s no Pix (%s) - seu alvo era R$ %s." % (
                    f"{pix:.2f}".replace(".", ","), best["store"],
                    f"{target:.2f}".replace(".", ",")),
            })
    os.makedirs(os.path.dirname(seen_path), exist_ok=True)
    with open(seen_path, "w", encoding="utf-8") as f:
        json.dump(seen, f)
    return out


def send_push(alerts):
    """Push FCM (Firebase) com o app fechado. Precisa de dois secrets:
    FCM_DEVICE_TOKEN (token gerado no app) e FCM_SERVICE_ACCOUNT_JSON
    (chave da conta de servico do projeto Firebase Playframe).
    Sem os secrets, nada e enviado e o aviso segue ao abrir o app."""
    token = os.environ.get("FCM_DEVICE_TOKEN", "").strip()
    sa_raw = os.environ.get("FCM_SERVICE_ACCOUNT_JSON", "").strip()
    if not token or not sa_raw or not alerts:
        print(f"[push] sem token/conta de servico ou sem alerta novo ({len(alerts)} alertas)")
        return False
    titles = {"price_drop": "💸 Caiu o preço", "flash_sale": "⚡ Promoção relâmpago",
              "target_hit": "🎯 Preço-alvo atingido", "coupon": "🎟️ Cupom novo",
              "radar": "Radar pra você"}
    notes = [{"title": titles.get(a.get("type"), "Playframe"),
              "body": f"{a.get('title') or ''} - {a.get('message') or ''}".strip(" -")}
             for a in alerts[:5]]
    queue = os.environ.get("PLAYFRAME_PUSH_QUEUE", "")
    if not queue:
        for note in notes:
            _fcm_send(token, sa_raw, note)
        return True
    # Um aviso agora; o resto espera na fila, enviada depois de publicar os
    # preços (python3 cloud/check_cloud.py --fila).
    waiting = _read_queue(queue)
    if not waiting and not os.path.exists(queue):
        _fcm_send(token, sa_raw, notes.pop(0))
    with open(queue, "w", encoding="utf-8") as f:
        json.dump(waiting + notes, f, ensure_ascii=False)
    return True


SPACING_SECONDS = 600


def _read_queue(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _fcm_send(token, sa_raw, note):
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    sa = json.loads(sa_raw)
    creds = service_account.Credentials.from_service_account_info(
        sa, scopes=["https://www.googleapis.com/auth/firebase.messaging"])
    creds.refresh(Request())
    payload = {"message": {
        "token": token,
        "notification": note,
        "android": {"priority": "high",
                    "notification": {"channel_id": "precos", "sound": "default"}},
    }}
    req = urllib.request.Request(
        f"https://fcm.googleapis.com/v1/projects/{sa.get('project_id')}/messages:send",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {creds.token}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        print("[push] FCM respondeu", res.status)


def send_queue():
    """Envia o que ficou na fila, um a cada 10 minutos."""
    token = os.environ.get("FCM_DEVICE_TOKEN", "").strip()
    sa_raw = os.environ.get("FCM_SERVICE_ACCOUNT_JSON", "").strip()
    notes = _read_queue(os.environ.get("PLAYFRAME_PUSH_QUEUE", ""))
    if not token or not sa_raw:
        return
    for note in notes:
        time.sleep(SPACING_SECONDS)
        try:
            _fcm_send(token, sa_raw, note)
        except Exception as e:
            print("[push] erro na fila:", e)


def main():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    store.init_db(db_path=DB)
    before = {a["id"] for a in store.alerts(db_path=DB, limit=500)}
    summary = checker.check_offers(db_path=DB)
    print("[resumo]", summary)
    catalog = store.catalog(db_path=DB)
    # PS Plus do mes: editar server/ps_plus.json atualiza o app sem build.
    try:
        with open(os.path.join(os.path.dirname(__file__), "..", "server", "ps_plus.json"),
                  encoding="utf-8") as f:
            catalog["ps_plus"] = json.load(f)
    except (OSError, ValueError) as e:
        print("[ps_plus] sem lista:", e)
    alerts = store.alerts(db_path=DB, limit=100)
    titles = {g["id"]: g["title"] for g in catalog["games"]}
    for a in alerts:
        # Banco grava old_price/new_price sem title; app e filtro de push
        # esperam old_pix/new_pix/title. Sem normalizar, o anti-spam
        # bloqueava TODA queda de preco (pct sempre None).
        a["old_pix"] = a.get("old_price")
        a["new_pix"] = a.get("new_price")
        a["title"] = titles.get(a.get("game_id")) or ""
    new_alerts = [a for a in alerts if a["id"] not in before]
    history = {g["id"]: store.history(g["id"], db_path=DB) for g in catalog["games"]}
    lowest = store.lowest(db_path=DB)
    # Catalogo automatico: entra depois dos alertas de queda (nao gera
    # nenhum), mas antes do push, para o preco-alvo dele valer nesses jogos.
    try:
        if os.environ.get("PLAYFRAME_AUTO") != "1":
            raise RuntimeError("desligado: travou o app; religar quando o app aguentar")
        seed = store.load_seed()
        state = auto.update(seed["games"] + seed.get("releases", []),
                            os.path.join(os.path.dirname(DB), "auto.json"))
        catalog["games"] = catalog["games"] + auto.catalog_games(state)
        extra_history, extra_lowest = auto.history_and_lowest(state)
        history.update(extra_history)
        lowest.update(extra_lowest)
        print("[auto] jogos no catalogo:", len(catalog["games"]))
    except Exception as e:  # falha aqui nao derruba a conferencia principal
        print("[auto] erro:", e)
    files = {
        "catalog.json": catalog,
        "alerts.json": {"alerts": alerts},
        "lowest.json": {"lowest": lowest},
        "history.json": history,
        "status.json": {"summary": summary, "checked_at": catalog["checked_at"],
                        "new_alerts": len(new_alerts)},
    }
    for name, payload in files.items():
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    try:
        cfg0 = _push_config()
        if os.environ.get("PLAYFRAME_TEST_RADAR") == "1":
            # Prova do radar com queda REAL recente que passa nas regras
            # (genero dele/casal/DLC de jogo dele/alvo), primaria no Pix.
            radar_alerts = [dict(a, type="radar") for a in alerts
                            if _alert_allowed(a, catalog, cfg0)]
            print("[radar] alertas reais que passam no radar:", len(radar_alerts))
            if radar_alerts:
                send_push(radar_alerts[:1])
        if os.environ.get("PLAYFRAME_TEST_PUSH") == "1":
            send_push([{"type": "price_drop", "title": "Playframe",
                        "message": "Aviso teste: notificacoes ativadas e conferindo precos."}])
        cfg = _push_config()
        # Alertas recentes ainda nao empurrados (ex.: push falhou numa
        # rodada) entram na proxima; marcados so apos envio com sucesso.
        seen_path = "state/pushed_alerts.json"
        try:
            pushed = set(json.load(open(seen_path, encoding="utf-8")))
        except Exception:
            pushed = set()
        recent = [a for a in alerts if str(a["id"]) not in pushed]
        push_alerts = [a for a in recent if _alert_allowed(a, catalog, cfg)]
        push_alerts += _target_alerts(catalog, cfg)
        if send_push(push_alerts):
            pushed |= {str(a["id"]) for a in push_alerts if a.get("id") is not None}
            os.makedirs("state", exist_ok=True)
            with open(seen_path, "w", encoding="utf-8") as f:
                json.dump(sorted(pushed), f)
    except Exception as e:  # push falhar não derruba a conferência
        print("[push] erro:", e)


if __name__ == "__main__":
    send_queue() if "--fila" in sys.argv else main()
