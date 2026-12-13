"""Parsers de preco por loja (somente biblioteca padrao).

Regra de ouro: preco nunca e inventado. O preco no Pix so e calculado a
partir do preco-base quando o desconto do Pix e confirmado na propria
pagina do produto (na mesma rodada de conferencia). Se nao der para
confirmar, levanta ParseError e a oferta fica com status "error".
"""
import html as html_lib
import json
import re
import unicodedata
import urllib.error
import urllib.request
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP

USER_AGENT = ("Mozilla/5.0 (Linux; Android 14; SM-A546E) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")


class ParseError(Exception):
    """Nao foi possivel extrair o preco com certeza."""


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept-Language": "pt-BR,pt;q=0.9",
        "Accept": "text/html,application/json,*/*",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.read().decode(charset, errors="replace")
    except urllib.error.HTTPError as e:
        raise ParseError(f"HTTP {e.code} em {url}") from e
    except Exception as e:  # timeout, DNS, TLS...
        raise ParseError(f"falha ao buscar {url}: {e}") from e


def norm(text):
    """minusculas, sem acento: 'PS4 Primária' -> 'ps4 primaria'"""
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def classify(label):
    """Rotulo da variante -> 'primary' | 'secondary' | 'rental' | None."""
    t = norm(label)
    if "aluguel" in t:
        return "rental"
    if "primaria" in t:
        return "primary"
    if "secundaria" in t:
        return "secondary"
    return None


def rental_days(label, default=None):
    t = norm(label)
    m = re.search(r"(\d+)\s*\+\s*(\d+)\s*dias", t)  # "10+1 dias" = 11
    if m:
        return int(m.group(1)) + int(m.group(2))
    m = re.search(r"(\d+)\s*dias", t)
    return int(m.group(1)) if m else default


def is_ps5_only(label):
    t = norm(label)
    return "ps5" in t and "ps4" not in t


def pix_from_base(base, discount_pct, rounding=ROUND_HALF_UP):
    """Preco no Pix a partir do preco-base e do desconto confirmado."""
    value = Decimal(str(base)) * (Decimal(100) - Decimal(str(discount_pct))) / Decimal(100)
    return float(value.quantize(Decimal("0.01"), rounding=rounding))


def empty_result():
    return {"primary": None, "secondary": None, "rental": None, "available": None,
            "primary_url": None, "opens_on": None}


def _require_primary(result, store, url):
    if not result["primary"] or not result["primary"].get("pix"):
        raise ParseError(f"{store}: variante primaria PS4 nao encontrada em {url}")
    return result


# ---------------------------------------------------------------- Shopify
# NGCP e Rafa Gamer: /products/<handle>.js devolve JSON com as variantes
# (preco-base em centavos). O desconto do Pix e confirmado no HTML:
#   NGCP: script da loja define "var PIX = 5;" e trunca os centavos
#         (funcao trunc() no JS da pagina) -> ROUND_FLOOR.
#   Rafa: texto "no PIX com 5% OFF" na pagina -> arredonda (HALF_UP).

def _shopify_pix_discount(store, page_html):
    if store == "ngcp":
        m = re.search(r"var\s+PIX\s*=\s*(\d+(?:\.\d+)?)\s*;", page_html)
        if m:
            return float(m.group(1))
    m = re.search(r"(?:no PIX com|PIX com|desconto no Pix[^<]{0,30}?)\s*(\d+(?:[.,]\d+)?)\s*%",
                  page_html, re.I)
    if not m:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*%\s*(?:OFF\s*)?(?:no\s*)?PIX", page_html, re.I)
    if m:
        return float(m.group(1).replace(",", "."))
    raise ParseError(f"{store}: desconto do Pix nao confirmado na pagina; preco nao calculado")


def parse_shopify(store, url, fetcher=fetch, context=None):
    context = context if context is not None else {}
    json_url = url.split("?")[0].rstrip("/") + ".js"
    try:
        data = json.loads(fetcher(json_url))
    except (ValueError, TypeError) as e:
        raise ParseError(f"{store}: JSON de variantes invalido em {json_url}") from e
    variants = data.get("variants") or []
    if not variants:
        raise ParseError(f"{store}: produto sem variantes em {url}")

    discount = context.get(f"pix_discount:{store}")
    if discount is None:
        discount = _shopify_pix_discount(store, fetcher(url))
        context[f"pix_discount:{store}"] = discount
    rounding = ROUND_FLOOR if store == "ngcp" else ROUND_HALF_UP

    result = empty_result()
    for v in variants:
        label = v.get("title") or " ".join(v.get("options") or [])
        kind = classify(label)
        if not kind or is_ps5_only(label):
            continue
        # havendo PS4 e PS5, fica a PS4; variante sem plataforma vale (NGCP)
        current = result[kind]
        if current and "ps4" in norm(current.get("_label")):
            continue
        if current and "ps4" not in norm(label):
            continue
        base = (v.get("price") or 0) / 100.0
        if base <= 0:
            continue
        entry = {"pix": pix_from_base(base, discount, rounding), "_label": label,
                  "_available": bool(v.get("available", True)), "_variant_id": v.get("id")}
        if kind == "primary":
            compare = v.get("compare_at_price")
            entry["list"] = compare / 100.0 if compare else None
        if kind == "rental":
            entry["days"] = rental_days(label)
        result[kind] = entry
    result["available"] = (result["primary"] or {}).get("_available")
    # URL que ja abre com a primaria selecionada (testado: NGCP e Rafa
    # respeitam ?variant=<id>; sem ele a Rafa abre no aluguel).
    vid = (result["primary"] or {}).get("_variant_id")
    if vid:
        result["primary_url"] = url.split("?")[0] + f"?variant={vid}"
        result["opens_on"] = "primary"
    for kind in ("primary", "secondary", "rental"):
        if result[kind]:
            result[kind].pop("_label", None)
            result[kind].pop("_available", None)
            result[kind].pop("_variant_id", None)
    return _require_primary(result, store, url)


# ------------------------------------------- WooCommerce (Fonte e Nexus)
# Variacoes em data-product_variations (JSON): Fonte usa attribute_pa_tipo
# ("jogos-digitais-primaria-ps4"), Nexus usa attribute_licenca ("Primária");
# display_price = preco-base, display_regular_price = preco "de".
# Desconto do Pix confirmado na pagina: Fonte "5% OFF no Pix";
# Nexus "Pix pela Woovi com 10% de desconto" / "10% OFF" junto de Pix.

def _woo_pix_discount(store, page):
    patterns = [
        r"(\d+(?:[.,]\d+)?)\s*%\s*OFF\s*no\s*Pix",
        r"Pix[^<]{0,40}?com\s*(\d+(?:[.,]\d+)?)\s*%\s*de\s*desconto",
        r"(\d+(?:[.,]\d+)?)\s*%\s*de\s*desconto[^<]{0,40}?Pix",
    ]
    for pat in patterns:
        m = re.search(pat, page, re.I)
        if m:
            return float(m.group(1).replace(",", "."))
    raise ParseError(f"{store}: desconto do Pix nao confirmado na pagina; preco nao calculado")


def parse_woo(store, url, fetcher=fetch, context=None):
    page = fetcher(url)
    discount = _woo_pix_discount(store, page)

    result = empty_result()
    attr = re.search(r'data-product_variations="([^"]+)"', page)
    if attr:
        try:
            variations = json.loads(html_lib.unescape(attr.group(1)))
        except ValueError as e:
            raise ParseError(f"{store}: JSON de variacoes invalido") from e
        for v in variations:
            label = " ".join(str(x) for x in (v.get("attributes") or {}).values())
            kind = classify(label.replace("-", " "))
            if not kind or is_ps5_only(label):
                continue
            if "expans" in norm(label) and "somente" not in norm(label) \
                    and "jogo" in norm(label):
                continue  # DLC: vale "somente expansao", nao jogo+expansao
            base = v.get("display_price")
            if not base:
                continue
            entry = {"pix": pix_from_base(base, discount)}
            if kind == "primary":
                attrs = v.get("attributes") or {}
                if attrs:
                    from urllib.parse import quote
                    qs = "&".join(f"{k}={quote(str(val))}"
                                  for k, val in attrs.items() if val)
                    sep = "&" if "?" in url else "?"
                    result["primary_url"] = f"{url}{sep}{qs}"
                    result["opens_on"] = "primary"
                regular = v.get("display_regular_price")
                entry["list"] = float(regular) if regular and float(regular) > float(base) else None
                result["available"] = bool(v.get("is_in_stock", True))
            if kind == "rental":
                entry["days"] = rental_days(label.replace("-", " "))
            result[kind] = entry
        return _require_primary(result, store, url)

    # Produto simples (sem variacoes): so aceita preco Pix explicito na pagina
    m = re.search(r"Prim[aá]ria\s*R\$\s*([\d.]+,\d{2})\s*no\s*Pix", page, re.I)
    if m:
        result["primary"] = {"pix": float(m.group(1).replace(".", "").replace(",", ".")),
                             "list": None}
        return result
    raise ParseError(f"{store}: sem variacoes nem preco Pix explicito em {url}")


# ------------------------------------------------------------ DW (Yampi)
# JSON embutido na pagina: "skus":{"data":[{variations:[{value:"Primária"}],
# prices:{data:{price_sale, pix:{price}}}}]} -- preco Pix explicito por SKU.

def parse_dw(url, fetcher=fetch, context=None):
    page = fetcher(url)
    idx = page.find('"skus"')
    if idx < 0:
        raise ParseError(f"dw: JSON de SKUs nao encontrado em {url}")
    brace = page.find("{", idx)
    try:
        skus, _ = json.JSONDecoder().raw_decode(page[brace:])
    except ValueError as e:
        raise ParseError("dw: JSON de SKUs invalido") from e

    result = empty_result()
    for sku in skus.get("data") or []:
        labels = [v.get("value", "") for v in sku.get("variations") or []]
        label = " ".join(labels) or sku.get("title", "")
        kind = classify(label)
        if result["opens_on"] is None and kind:
            result["opens_on"] = kind  # Yampi abre no primeiro SKU
        if not kind or is_ps5_only(label):
            continue
        prices = ((sku.get("prices") or {}).get("data") or {})
        pix = (prices.get("pix") or {}).get("price")
        if not pix:
            continue
        entry = {"pix": float(pix)}
        if kind == "primary":
            sale = prices.get("price_sale") or sku.get("price_sale")
            base = prices.get("price_discount") or prices.get("price")
            entry["list"] = float(sale) if sale and base and float(sale) > float(base) else None
            result["available"] = sku.get("stock_status") == "in_stock" \
                and not sku.get("blocked_sale")
        if kind == "rental":
            entry["days"] = rental_days(label)
        result[kind] = entry
    return _require_primary(result, "dw", url)


# ------------------------------------------------- Hometeky (Nuvemshop)
# Primaria e secundaria sao PRODUTOS separados (slug ...-ps4-primaria /
# ...-ps4-secundaria): a URL da oferta ja e a da primaria, sem vitrine.
# Preco do produto em id="price_display" data-product-price="<centavos>".
# Pix confirmado na pagina ("Pix 0% de desconto pagando com Pix").

def _hometeky_price(page, url):
    m = re.search(r'id="price_display"\s+data-product-price="(\d+)"', page)
    if not m:
        raise ParseError(f"hometeky: preco do produto nao encontrado em {url}")
    d = re.search(r"(\d+(?:[.,]\d+)?)%\s*de\s*desconto(?:\s|<[^>]+>)*pagando\s*com\s*Pix",
                  page, re.I)
    if not d:
        raise ParseError("hometeky: desconto do Pix nao confirmado na pagina; "
                         "preco nao calculado")
    discount = float(d.group(1).replace(",", "."))
    return pix_from_base(int(m.group(1)) / 100.0, discount)


def parse_hometeky(url, fetcher=fetch, context=None):
    if "primaria" not in norm(url):
        raise ParseError(f"hometeky: URL nao e do produto primaria: {url}")
    page = fetcher(url)
    result = empty_result()
    result["primary"] = {"pix": _hometeky_price(page, url), "list": None}
    result["primary_url"] = url
    result["opens_on"] = "primary"
    stock = re.search(r'twitter:data2" content="(\d+)"', page)
    result["available"] = int(stock.group(1)) > 0 if stock else None
    # Secundaria: produto irmao (mesmo slug trocando primaria->secundaria).
    # Se nao existir, fica sem secundaria -- nunca chuta preco.
    sibling = url.replace("-primaria", "-secundaria")
    if sibling != url:
        try:
            result["secondary"] = {"pix": _hometeky_price(fetcher(sibling), sibling)}
        except ParseError:
            pass
    return _require_primary(result, "hometeky", url)


PARSERS = {
    "ngcp": lambda url, fetcher, context: parse_shopify("ngcp", url, fetcher, context),
    "rafa": lambda url, fetcher, context: parse_shopify("rafa", url, fetcher, context),
    "fonte": lambda url, fetcher, context: parse_woo("fonte", url, fetcher, context),
    "nexus": lambda url, fetcher, context: parse_woo("nexus", url, fetcher, context),
    "hometeky": lambda url, fetcher, context: parse_hometeky(url, fetcher, context),
    "dw": lambda url, fetcher, context: parse_dw(url, fetcher, context),
}


def parse_offer(store, url, fetcher=fetch, context=None):
    """Retorna {primary:{pix,list}, secondary:{pix}|None,
    rental:{pix,days}|None, available} ou levanta ParseError."""
    parser = PARSERS.get(store)
    if not parser:
        raise ParseError(f"loja desconhecida: {store}")
    return parser(url, fetcher, context if context is not None else {})


_COUPON_RE = re.compile(r"cupom[:\s\"']*([A-Z][A-Z0-9]{3,19})\b")


def find_coupons(page_html):
    """Codigos anunciados como 'cupom XXXX' (conservador, maiusculas)."""
    text = re.sub(r"<[^>]+>", " ", page_html)
    return sorted(set(_COUPON_RE.findall(text)))
