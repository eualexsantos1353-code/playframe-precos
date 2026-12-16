"""Sonda: a API das lojas WooCommerce entrega o preco de cada variacao em lista?"""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from server import parsers  # noqa: E402

for base in ("https://fontedosgames.com.br", "https://nexusgamesdigital.com"):
    for q in ("type=variation&per_page=5", "per_page=2&search=hades"):
        try:
            data = json.loads(parsers.fetch(f"{base}/wp-json/wc/store/v1/products?{q}"))
            for p in data[:5]:
                print("[sonda]", base[8:16], q[:8], json.dumps({k: p.get(k) for k in
                      ("id", "parent", "name", "type", "variation", "permalink", "is_in_stock", "prices", "attributes", "variations")},
                      ensure_ascii=False)[:900])
            print("[sonda]", base[8:16], q[:8], "itens", len(data))
        except Exception as e:
            print("[sonda]", base[8:16], q[:8], "erro", e)
