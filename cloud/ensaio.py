"""Ensaio do catalogo automatico: nada e publicado; confere amostras contra a pagina do produto."""
import json, os, random, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server import auto, parsers, store  # noqa: E402

t = time.time()
found = auto.collect()
print(f"[ensaio] coleta em {time.time() - t:.0f}s")
seed = store.load_seed()
curated = seed["games"] + seed.get("releases", [])
# 1) jogos ja conferidos a mao: lista x pagina do produto
checks, context = [], {}
listed = {(o["url"].rstrip("/"), s): o for g in found.values() for s, o in g["offers"].items()}
pairs = [(o["store"], o["url"].split("?")[0]) for g in curated for o in g["offers"]]
pairs = [(s, u) for s, u in pairs if (u.rstrip("/"), s) in listed]
random.seed(1)
new = [(s, o["url"]) for g in found.values() if len(g["offers"]) >= 2 for s, o in g["offers"].items()]
for shop, url in random.sample(pairs, min(16, len(pairs))) + random.sample(new, 24):
    try:
        page = parsers.parse_offer(shop, url, context=context)["primary"]["pix"]
    except Exception as e:
        print("[ensaio] sem comparar", shop, url, e); continue
    bulk = listed[(url.rstrip("/"), shop)]["pix"]
    checks.append(abs(page - bulk) < 0.011)
    if not checks[-1]:
        print(f"[ensaio] DIFERE {shop} {url} pagina={page} lista={bulk}")
    time.sleep(1)
print(f"[ensaio] precos iguais: {sum(checks)}/{len(checks)}")
state = auto.merge({}, found, {o["url"].split('?')[0].rstrip('/') for g in curated for o in g["offers"]},
                   {auto.clean(g["title"]) for g in curated}, "2026-12-16T09:00:00+00:00")
games = auto.catalog_games(state)
print(f"[ensaio] jogos novos {len(games)} | catalogo extra {len(json.dumps(games, ensure_ascii=False, separators=(',', ':')).encode())//1024} KB | sem capa {sum(not g['cover_url'] for g in games)}")
for g in random.sample(games, 30):
    print("[ensaio] titulo:", g["title"], "|", ", ".join(f"{o['store']} {o['primary']['pix']}" for o in g["offers"]))
have = [auto.clean(g["title"]) for g in curated]
for g in games:
    k = auto.clean(g["title"])
    if any(k.startswith(h) or h.startswith(k) for h in have if h):
        print("[ensaio] parecido com o catalogo:", g["title"])
