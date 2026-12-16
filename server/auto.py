"""Catalogo que cresce sozinho: jogos de PS4 achados em 2 lojas ou mais.

Usa as listas publicas das lojas (poucas requisicoes), so a primaria no
Pix. Estado compacto em state/auto.json: preco atual e as mudancas. Esses
jogos nao geram alerta de queda (so preco-alvo que ele marcar) e nao tem
genero, nota nem horas: nada disso e inventado.
"""
import html
import json
import os
import re
import time
from datetime import datetime, timezone
from decimal import ROUND_FLOOR, ROUND_HALF_UP

from server import parsers

SHOPIFY = {"rafa": "https://www.rafagamer.com", "ngcp": "https://ngcpgames.com.br"}
WOO = {"fonte": "https://fontedosgames.com.br", "nexus": "https://nexusgamesdigital.com"}
MIN_STORES = 2
DELAY = 1.0

SKIP = re.compile(r"ps ?plus|playstation plus|assinatura|gift ?card|cartao|credito|"
                  r"v-?bucks|points|coins|moedas|\bdlc\b|expansao|season pass|passe de|"
                  r"xbox|nintendo|switch|steam|\bps3\b|\bpc\b|combo|\bkit\b|\d em 1| \+ |"
                  r"pre-?venda")
NOISE = re.compile(r"\b(ps4|ps5|psn|e|midia|digital|legendado|dublado|leg|dub|em|portugues|"
                   r"pt|br|ptbr|jogo|para|primaria|secundaria|aluguel|original|oficial|"
                   r"playstation|promocao|oferta)\b")


def clean(name):
    """Nome sem os enfeites de loja: chave para casar o mesmo jogo."""
    t = parsers.norm(html.unescape(name)).replace("’", "").replace("'", "")
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", t)
    t = NOISE.sub(" ", t.replace("pt-br", " "))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def pretty(name):
    t = html.unescape(name).split("|")[0]
    t = re.sub(r"(?i)\bps4\s*(?:e|&|/|\+|-)?\s*ps5\b", " ", t)
    t = re.sub(r"(?i)\b(m[ií]dia\s+digital|ps4|ps5|psn|legendado|dublado|em\s+portugu[eê]s|"
               r"leg\.?\s+portugu[eê]s|portugu[eê]s|pt-?br)\b", " ", t)
    t = re.sub(r"\(\s*\)|\[\s*\]", " ", t)
    t = " ".join(t.split()).strip(" -–—&/|.,")
    return t.title() if t.isupper() else t


def wanted(name, labels=""):
    t = parsers.norm(name)
    return (not SKIP.search(t) and not parsers.is_ps5_only(name)
            and "ps4" in parsers.norm(f"{name} {labels}"))


def _image(item):
    images = item.get("images") or []
    return images[0].get("src") if images else None


def shopify(store, base, fetcher=parsers.fetch):
    discount = None
    for page in range(1, 30):
        items = json.loads(fetcher(f"{base}/products.json?limit=250&page={page}")).get("products") or []
        if not items:
            return
        for p in items:
            variants = p.get("variants") or []
            labels = " ".join(str(v.get("title")) for v in variants)
            prim = [v for v in variants if parsers.classify(v.get("title")) == "primary"
                    and not parsers.is_ps5_only(v.get("title"))]
            if not prim or not wanted(p.get("title", ""), labels):
                continue
            v = sorted(prim, key=lambda v: "ps4" not in parsers.norm(v.get("title")))[0]
            price = float(v.get("price") or 0)
            if price <= 0:
                continue
            url = f"{base}/products/{p['handle']}"
            if discount is None:
                discount = parsers._shopify_pix_discount(store, fetcher(url))
            compare = float(v.get("compare_at_price") or 0)
            yield p["title"], url, _image(p), {
                "pix": parsers.pix_from_base(price, discount, ROUND_FLOOR if store == "ngcp" else ROUND_HALF_UP),
                "list": compare or None,
                "primary_url": f"{url}?variant={v.get('id')}",
                "available": bool(v.get("available", True))}
        time.sleep(DELAY)


def woo(store, base, fetcher=parsers.fetch):
    discount = None
    for page in range(1, 400):
        try:
            items = json.loads(fetcher(
                f"{base}/wp-json/wc/store/v1/products?type=variation&per_page=100&page={page}"))
        except parsers.ParseError:
            if page == 1:
                raise
            print(f"[auto] {store}: lista parou na pagina {page}")
            return
        if not items:
            return
        for p in items:
            label = str(p.get("variation") or "")
            link = p.get("permalink") or ""
            tail = link.split("?", 1)[1] if "?" in link else ""
            if (parsers.classify(label) != "primary" or parsers.is_ps5_only(label)
                    or parsers.is_ps5_only(tail.replace("-", " "))
                    or not wanted(p.get("name", ""), f"{label} {tail}")):
                continue
            prices = p.get("prices") or {}
            unit = 10 ** int(prices.get("currency_minor_unit", 2))
            price = float(prices.get("price") or 0) / unit
            if price <= 0:
                continue
            url = link.split("?")[0]
            if discount is None:
                discount = parsers._woo_pix_discount(store, fetcher(url))
            regular = float(prices.get("regular_price") or 0) / unit
            yield p["name"], url, _image(p), {
                "pix": parsers.pix_from_base(price, discount),
                "list": regular if regular > price else None,
                "primary_url": link,
                "available": bool(p.get("is_in_stock", True))}
        time.sleep(DELAY)


def collect(fetcher=parsers.fetch):
    """{chave: {name, cover, offers: {loja: oferta}, urls}} de tudo que as lojas listam."""
    found = {}
    for store, base in list(SHOPIFY.items()) + list(WOO.items()):
        total = 0
        try:
            source = shopify if store in SHOPIFY else woo
            for name, url, image, offer in source(store, base, fetcher):
                total += 1
                game = found.setdefault(clean(name), {"name": name, "cover": image, "offers": {}})
                game["cover"] = game["cover"] or image
                if game["name"].isupper() and not name.isupper():
                    game["name"] = name
                old = game["offers"].get(store)
                if not old or (offer["available"], -offer["pix"]) > (old["available"], -old["pix"]):
                    game["offers"][store] = {**offer, "url": url}
        except Exception as e:  # loja fora do ar nao derruba as outras
            print(f"[auto] {store}: erro {e}")
        print(f"[auto] {store}: {total} ofertas de PS4")
    return found


def merge(state, found, known_urls, known_names, now):
    """Atualiza o estado com a rodada. Oferta nao vista fica com o ultimo preco e status error."""
    games = state.setdefault("games", {})
    seen = set()
    for key, item in found.items():
        slug = "auto-" + key.replace(" ", "-")
        if not key or key in known_names or any(
                o["url"].rstrip("/") in known_urls for o in item["offers"].values()):
            games.pop(slug, None)  # entrou no catalogo feito a mao
            continue
        game = games.get(slug)
        if not game:
            if len(item["offers"]) < MIN_STORES:
                continue
            game = games[slug] = {"title": pretty(item["name"]), "cover": item["cover"],
                                  "offers": {}, "hist": []}
        game["cover"] = game["cover"] or item["cover"]
        for store, offer in item["offers"].items():
            old = game["offers"].get(store)
            if not old or old["pix"] != offer["pix"]:
                game["hist"] = (game["hist"] + [[now, store, offer["pix"]]])[-40:]
            game["offers"][store] = {**offer, "status": "ok", "checked_at": now}
            seen.add((slug, store))
    for slug, game in games.items():
        for store, offer in game["offers"].items():
            if (slug, store) not in seen:
                offer["status"] = "error"
    return state


def catalog_games(state):
    out = []
    for slug, game in sorted(state.get("games", {}).items(), key=lambda kv: kv[1]["title"].lower()):
        offers = [{"store": store, "url": o["url"], "status": o["status"], "checked_at": o["checked_at"],
                   "primary": {"pix": o["pix"], "list": o["list"]}, "secondary": None, "rental": None,
                   "available": o["available"], "primary_url": o["primary_url"], "opens_on": "primary"}
                  for store, o in game["offers"].items()]
        out.append({"id": slug, "title": game["title"], "platform": "PS4", "genre": "",
                    "cover_url": game["cover"], "offers": offers})
    return out


def history_and_lowest(state):
    """So jogos com preco visto em 2 momentos ou mais: menor preco precisa de historico real."""
    history, lowest = {}, {}
    for slug, game in state.get("games", {}).items():
        dates = {h[0] for h in game["hist"]}
        if len(dates) < 2:
            continue
        history[slug] = [{"game_id": slug, "checked_at": at, "store": store, "status": "ok",
                          "primary_pix": pix} for at, store, pix in reversed(game["hist"])]
        low = min(h[2] for h in game["hist"])
        current = min(o["pix"] for o in game["offers"].values())
        lowest[slug] = {"lowest_pix": low, "current_pix": current, "checks": len(dates),
                        "is_new_low": current <= low + 0.001}
    return history, lowest


def update(curated, path, fetcher=parsers.fetch):
    """Roda a rodada inteira. curated = jogos e lancamentos do catalogo feito a mao."""
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    known_urls = {o["url"].split("?")[0].rstrip("/") for g in curated for o in g["offers"]}
    known_names = {clean(g["title"]) for g in curated}
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    merge(state, collect(fetcher), known_urls, known_names, now)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, separators=(",", ":"))
    return state
