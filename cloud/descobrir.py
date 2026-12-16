"""Procura nas lojas jogos de PS4 que o catalogo ainda nao tem.

Nesta fase so LISTA (nao muda o catalogo): imprime o que achou em pelo
menos duas lojas, para ser aprovado antes de entrar no app.
"""
import html
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server import parsers, store  # noqa: E402

SHOPIFY = {"rafa": "https://www.rafagamer.com", "ngcp": "https://ngcpgames.com.br"}
WOO = {"fonte": "https://fontedosgames.com.br", "nexus": "https://nexusgamesdigital.com"}

# Nao e jogo completo (ou nao e de PS4).
SKIP = re.compile(r"ps ?plus|playstation plus|assinatura|gift ?card|cartao|credito|"
                  r"v-?bucks|points|coins|moedas|\bdlc\b|expansao|season pass|passe de|"
                  r"xbox|nintendo|switch|steam|\bps3\b|\bpc\b|combo|\bkit\b|\d em 1| \+ ")
NOISE = re.compile(r"\b(ps4|ps5|psn|e|midia|digital|legendado|dublado|leg|dub|em|portugues|"
                   r"pt|br|ptbr|jogo|para|primaria|secundaria|aluguel|original|oficial|"
                   r"playstation|promocao|oferta)\b")


def clean(name):
    """Nome sem os enfeites de loja: chave para casar o mesmo jogo."""
    t = parsers.norm(html.unescape(name)).replace("’", "'")
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", t)
    t = NOISE.sub(" ", t.replace("pt-br", " "))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def wanted(name, labels=""):
    t = parsers.norm(name)
    return not SKIP.search(t) and not parsers.is_ps5_only(name) and "ps4" in parsers.norm(f"{name} {labels}")


def shopify(base):
    for page in range(1, 21):
        items = json.loads(parsers.fetch(f"{base}/products.json?limit=250&page={page}")).get("products") or []
        if not items:
            return
        for p in items:
            variants = p.get("variants") or []
            labels = " ".join(str(v.get("title")) for v in variants)
            primary = [v for v in variants if parsers.classify(v.get("title")) == "primary"
                       and not parsers.is_ps5_only(v.get("title")) and v.get("available", True)]
            if primary and wanted(p.get("title", ""), labels):
                images = p.get("images") or []
                yield p["title"], f"{base}/products/{p['handle']}", images[0]["src"] if images else None
        time.sleep(1.5)


def woo(base):
    for page in range(1, 41):
        try:
            items = json.loads(parsers.fetch(f"{base}/wp-json/wc/store/v1/products?per_page=100&page={page}"))
        except parsers.ParseError:
            if page == 1:
                raise
            return
        if not items:
            return
        for p in items:
            if p.get("is_in_stock", True) and wanted(p.get("name", "")):
                images = p.get("images") or []
                yield p["name"], p["permalink"], images[0]["src"] if images else None
        time.sleep(1.5)


def main():
    seed = store.load_seed()
    games = seed["games"] + seed.get("releases", [])
    known_urls = {o["url"].rstrip("/") for g in games for o in g["offers"]}
    known_names = {clean(g["title"]) for g in games}
    found = {}
    for shop, base in list(SHOPIFY.items()) + list(WOO.items()):
        total = 0
        try:
            for name, url, image in (shopify if shop in SHOPIFY else woo)(base):
                total += 1
                key = clean(name)
                entry = found.setdefault(key, {"title": html.unescape(name), "cover": image, "offers": {}})
                entry["offers"].setdefault(shop, url)
                entry["known"] = entry.get("known") or url.rstrip("/") in known_urls
        except Exception as e:  # loja fora do ar nao derruba as outras
            print(f"[loja] {shop}: erro {e}")
        print(f"[loja] {shop}: {total} produtos de PS4")
    new = {k: v for k, v in found.items()
           if k and not v.get("known") and k not in known_names and len(v["offers"]) >= 2}
    print(f"[novos] {len(new)} jogos em 2 lojas ou mais")
    for key, v in sorted(new.items(), key=lambda kv: (-len(kv[1]["offers"]), kv[0])):
        print(f"[jogo] {len(v['offers'])} | {key} | {v['title']} | {','.join(v['offers'])}")


if __name__ == "__main__":
    main()
