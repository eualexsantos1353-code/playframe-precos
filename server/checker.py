"""Verificador: percorre as ofertas do catalogo, confere preco nas lojas,
grava historico e gera alertas (queda, flash sale, cupom novo, preco-alvo).
Falha de uma oferta/loja nao derruba as outras."""
import os
import time

from . import parsers, store

DELAY = float(os.environ.get("PLAYFRAME_DELAY", os.environ.get("CHECKPOINT_DELAY", "1.5")))  # segundos entre requisicoes
FLASH_SALE_PCT = 15.0  # queda >= 15% da primaria = flash sale

HOME_PAGES = {
    "ngcp": "https://ngcpgames.com.br/",
    "fonte": "https://fontedosgames.com.br/",
    "dw": "https://www.dwgames.com.br/",
    "rafa": "https://www.rafagamer.com/",
    "hometeky": "https://htgames.lojavirtualnuvem.com.br/",
    "nexus": "https://nexusgamesdigital.com/",
}


def _brl(v):
    return f"R$ {v:.2f}".replace(".", ",")


def check_offers(seed=None, db_path=None, stores=None, game_ids=None, limit=None,
                 delay=DELAY, fetcher=parsers.fetch, log=print):
    seed = seed or store.load_seed()
    # Lancamentos/pre-vendas entram na mesma conferencia (id "rel-<id>"),
    # com os mesmos alertas de queda/flash sale dos outros jogos.
    items = list(seed["games"]) + [
        {**r, "id": "rel-" + r["id"]} for r in seed.get("releases", [])]
    titles = {g["id"]: g["title"] for g in items}
    todo = [(g["id"], o) for g in items for o in g["offers"]
            if (not stores or o["store"] in stores)
            and (not game_ids or g["id"] in game_ids)]
    if limit:
        todo = todo[:limit]

    context = {}  # desconto do Pix confirmado 1x por loja nesta rodada
    summary = {"checked": 0, "ok": 0, "error": 0, "alerts": 0}
    conn = store.connect(db_path)
    try:
        for i, (game_id, offer) in enumerate(todo):
            if i:
                time.sleep(delay)
            summary["checked"] += 1
            previous = store.last_good(conn, game_id, offer["store"])
            try:
                result = parsers.parse_offer(offer["store"], offer["url"],
                                             fetcher=fetcher, context=context)
            except parsers.ParseError as e:
                store.record_check(conn, game_id, offer["store"], offer["url"],
                                   "error", error=str(e))
                conn.commit()
                summary["error"] += 1
                log(f"[erro] {game_id} @ {offer['store']}: {e}")
                continue
            store.record_check(conn, game_id, offer["store"], offer["url"],
                               "ok", result=result)
            summary["ok"] += 1
            new_price = result["primary"]["pix"]
            log(f"[ok] {game_id} @ {offer['store']}: primaria {_brl(new_price)} no Pix")
            if previous and previous["primary_pix"] and new_price < previous["primary_pix"] - 0.004:
                old = previous["primary_pix"]
                pct = (old - new_price) / old * 100
                type_ = "flash_sale" if pct >= FLASH_SALE_PCT else "price_drop"
                store.add_alert(
                    conn, type_, game_id, offer["store"],
                    f"{titles.get(game_id, game_id)} caiu de {_brl(old)} para "
                    f"{_brl(new_price)} na primaria ({offer['store']}, -{pct:.0f}%)",
                    old=old, new=new_price,
                    details={"url": offer["url"], "pct": round(pct, 1)})
                summary["alerts"] += 1
            conn.commit()
        summary["alerts"] += _check_coupons(conn, stores, delay, fetcher, log)
        summary["alerts"] += _check_targets(conn, seed, log)
        conn.commit()
    finally:
        conn.close()
    return summary


def _check_coupons(conn, stores, delay, fetcher, log):
    """Procura 'cupom XXXX' na home de cada loja; codigo novo vira alerta."""
    created = 0
    for store_id, home in HOME_PAGES.items():
        if stores and store_id not in stores:
            continue
        time.sleep(delay)
        try:
            codes = parsers.find_coupons(fetcher(home))
        except parsers.ParseError as e:
            log(f"[erro] cupons {store_id}: {e}")
            continue
        for code in codes:
            cur = conn.execute(
                "INSERT OR IGNORE INTO coupons VALUES (?,?,?,?,?,?)",
                (store_id, code, "Detectado na pagina inicial da loja.",
                 None, store.now_iso(), "detected"))
            if cur.rowcount:
                store.add_alert(conn, "coupon", None, store_id,
                                f"Cupom novo na {store_id}: {code}",
                                details={"code": code})
                created += 1
                log(f"[cupom] {store_id}: {code}")
    return created


def _check_targets(conn, seed, log):
    created = 0
    titles = {g["id"]: g["title"] for g in seed["games"]}
    titles.update({"rel-" + r["id"]: r["title"] for r in seed.get("releases", [])})
    for target in conn.execute("SELECT * FROM targets").fetchall():
        best = conn.execute(
            "SELECT store, primary_pix FROM checks WHERE game_id=? AND status='ok'"
            " AND primary_pix IS NOT NULL AND id IN"
            " (SELECT MAX(id) FROM checks WHERE game_id=? AND status='ok' GROUP BY store)"
            " ORDER BY primary_pix ASC LIMIT 1",
            (target["game_id"], target["game_id"])).fetchone()
        if not best or best["primary_pix"] > target["target_pix"]:
            continue
        if target["last_hit_price"] is not None \
                and best["primary_pix"] >= target["last_hit_price"] - 0.004:
            continue  # ja avisado neste preco; so avisa de novo se cair mais
        store.add_alert(
            conn, "target_hit", target["game_id"], best["store"],
            f"{titles.get(target['game_id'], target['game_id'])} atingiu seu alvo: "
            f"{_brl(best['primary_pix'])} na primaria ({best['store']},"
            f" alvo {_brl(target['target_pix'])})",
            old=target["target_pix"], new=best["primary_pix"])
        conn.execute("UPDATE targets SET last_hit_price=?, last_hit_at=?"
                     " WHERE game_id=?",
                     (best["primary_pix"], store.now_iso(), target["game_id"]))
        created += 1
        log(f"[alvo] {target['game_id']}: {_brl(best['primary_pix'])} @ {best['store']}")
    return created
