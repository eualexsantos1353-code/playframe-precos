import json, re, unicodedata
c = json.load(open('/tmp/out/catalog.json'))
ED = re.compile(r"\b(edicao|edition|deluxe|gold|ultimate|complete|completa|definitive|goty|standard|padrao|digital|game of the year|ps4|ps5)\b")
def key(t):
    t = "".join(x for x in unicodedata.normalize("NFD", t) if not unicodedata.combining(x)).lower()
    return re.sub(r"[^a-z0-9]+", " ", ED.sub(" ", t)).strip()
plus = {key(g["title"]) for g in c["ps_plus"]["games"]}
out = []
for g in c["games"]:
    if g.get("kind") == "dlc" or g["id"].startswith("rel-") or key(g["title"]) in plus:
        continue
    o = sorted([o for o in g["offers"] if o["status"] == "ok" and o.get("available") is not False and o.get("primary")], key=lambda o: o["primary"]["pix"])
    if len(o) < 2:
        continue
    gap = (o[1]["primary"]["pix"] - o[0]["primary"]["pix"]) / o[1]["primary"]["pix"]
    if gap > 0:
        out.append((gap + (0 if g["id"].startswith("auto-") else 0.1), gap, g["title"], o))
out.sort(key=lambda x: (-x[0], x[2]))
def dist(a):
    return " ".join(f"{int(a*100)}".split())
print("[espia] total", len(out), "gap>30%", sum(x[1] > .3 for x in out), "gap>50%", sum(x[1] > .5 for x in out))
for _, gap, t, o in out[:45]:
    print(f"[espia] {int(gap*100)}% | {t} | " + " ; ".join(f"{x['store']} {x['primary']['pix']} {x['url'].rstrip('/').split('/')[-1][:70]}" for x in o))
