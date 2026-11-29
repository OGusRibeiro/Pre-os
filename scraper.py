#!/usr/bin/env python3
"""Scraper de precos da PS Store. So biblioteca padrao do Python (3.9+).

Uso:
  python scraper.py                 # le jogos.txt e grava precos.json
  python scraper.py --test [URL]    # so imprime HTTP + preco (diagnostico)

jogos.txt aceita NOMES (o script acha o jogo sozinho), URLs ou IDs.
"""
import json, os, re, sys, time, random, unicodedata, urllib.parse, urllib.request, urllib.error
from datetime import datetime, timezone

LOCALE = os.environ.get("PS_LOCALE", "pt-br")
BASE = "https://store.playstation.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
OUT = "precos.json"


def fetch(url, tries=3):
    """Devolve (http, html, erro). Repete em 5xx/rede; 403/429 nao adianta repetir."""
    last = (0, "", "sem tentativa")
    for i in range(tries):
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": f"{LOCALE},en;q=0.8",
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read().decode("utf-8", "replace"), ""
        except urllib.error.HTTPError as e:
            last = (e.code, "", f"HTTP {e.code}")
            if e.code in (403, 404, 429):
                return last
        except Exception as e:
            last = (0, "", f"{type(e).__name__}: {e}")
        time.sleep(3 * (i + 1))
    return last


def to_url(entry):
    """Aceita URL completa, 'concept/123', 'product/XX0000-...' ou so o numero (concept)."""
    entry = entry.strip()
    if entry.startswith("http"):
        return entry.split("?")[0].split("#")[0]
    if re.fullmatch(r"\d+", entry):
        return f"{BASE}/{LOCALE}/concept/{entry}"
    return f"{BASE}/{LOCALE}/{entry.lstrip('/')}"


def game_key(url):
    g = re.search(r"playstation\.com/[a-z]{2}-[a-z]{2}/games/([^/?#]+)", url)
    if g:
        return "games:" + g.group(1)
    m = re.search(r"/(concept|product)/([^/?#]+)", url)
    return f"{m.group(1)}:{m.group(2)}" if m else url


def money(s):
    """'R$ 1.299,90' -> 1299.90 ; 'Gratuito' -> 0.0 ; desconhecido -> None."""
    if s is None:
        return None
    s = str(s)
    if re.search(r"gr[aá]t|free|incluso|included", s, re.I):
        return 0.0
    m = re.search(r"\d[\d.,\s]*", s)
    if not m:
        return None
    n = m.group(0).strip().replace(" ", "")
    if "," in n and "." in n:
        if n.rfind(",") > n.rfind("."):
            n = n.replace(".", "").replace(",", ".")
        else:
            n = n.replace(",", "")
    elif "," in n:
        n = n.replace(",", ".") if len(n.split(",")[-1]) <= 2 else n.replace(",", "")
    elif "." in n and len(n.split(".")[-1]) == 3:
        n = n.replace(".", "")
    try:
        return float(n)
    except ValueError:
        return None


def next_data(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def walk(o, found, depth=0):
    if depth > 40:
        return
    if isinstance(o, dict):
        if "basePrice" in o and "discountedPrice" in o:
            found.append(o)
        for v in o.values():
            walk(v, found, depth + 1)
    elif isinstance(o, list):
        for v in o:
            walk(v, found, depth + 1)


def clean_title(t):
    t = re.sub(r"\s*[|\-–]\s*PlayStation.*$", "", t)
    t = re.sub(r"\s*[|\-–]\s*(Jogos|Games|Juegos|Spiele|Jeux)\b.*$", "", t, flags=re.I)
    return t.strip()


def fmt_money(v, cur):
    if v is None:
        return None
    if cur == "BRL":
        return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{cur or ''} {v:,.2f}".strip()


def jsonld_offers(html):
    out = []
    for m in re.finditer(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            continue
        stack = [data]
        while stack:
            o = stack.pop()
            if isinstance(o, dict):
                if "price" in o and ("priceCurrency" in o or "@type" in o):
                    out.append(o)
                stack.extend(o.values())
            elif isinstance(o, list):
                stack.extend(o)
    return out


def find_name(html, data):
    m = re.search(r'<meta property="og:title" content="([^"]+)"', html)
    if m:
        return clean_title(m.group(1))
    m = re.search(r"<title>([^<]+)</title>", html)
    return clean_title(m.group(1)) if m else ""


def parse(html):
    """Devolve dict com preco ou None. Primeira oferta = principal; 'offers' = ate 6 unicas."""
    data = next_data(html)
    found = []
    if data:
        walk(data, found)
    offers, seen = [], set()
    for o in found:
        key = (o.get("basePrice"), o.get("discountedPrice"), o.get("discountText"))
        if key in seen:
            continue
        seen.add(key)
        offers.append({
            "base": o.get("basePrice"),
            "price": o.get("discountedPrice"),
            "base_value": money(o.get("basePrice")),
            "price_value": money(o.get("discountedPrice")),
            "discount": o.get("discountText"),
            "ends": o.get("endTime"),
            "currency": o.get("currencyCode"),
        })
    if not offers:
        for o in jsonld_offers(html):
            v = money(o.get("price"))
            if v is None:
                continue
            cur = o.get("priceCurrency")
            txt = fmt_money(v, cur)
            offers.append({"base": txt, "price": txt, "base_value": v, "price_value": v,
                           "discount": None, "ends": None, "currency": cur})
    if not offers:
        m = re.search(r'"price"\s*:\s*"?(\d[\d.,]*\d|\d)"?', html)
        c = re.search(r'"priceCurrency"\s*:\s*"([A-Z]{3})"', html)
        if m:
            v = money(m.group(1))
            cur = c.group(1) if c else None
            txt = fmt_money(v, cur)
            offers.append({"base": txt, "price": txt, "base_value": v, "price_value": v,
                           "discount": None, "ends": None, "currency": cur})
    if not offers:
        return None
    top = dict(offers[0])
    top["name"] = find_name(html, data)
    top["offers"] = offers[:6]
    return top



# ───────── v1.1: achar o jogo pelo NOME ─────────
GRID_HASH = "9845afc0dbaab4965f6563fffc703f588c8e76792000e8610843b8d3ee9c4c09"
GRID_CATEGORY = "44d8bb20-653e-431e-8ad0-c0a365f68d2f"
IDS = "ids.json"          # cache nome -> URL ja resolvida
_EDITION = re.compile(r"\b(ps4|ps5|digital|deluxe|standard|ultimate|gold|complete|definitive|goty|"
                      r"remastered|remaster|edition|directors cut|bundle)\b")
_NUM = re.compile(r"^(\d+|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii|xiii|xiv|xv|xvi|xvii|xviii|xix|xx)$")


def nkey(raw):
    s = unicodedata.normalize("NFD", (raw or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.replace("&", " and ")
    s = re.sub(r"[’'`]", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = _EDITION.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def same_game(a, b):
    """Mesma regra do app (Names.sameGame): iguais, ou mesmos numeros e >= 80% das palavras."""
    a, b = nkey(a), nkey(b)
    if not a or not b:
        return False
    if a == b:
        return True
    ta, tb = set(a.split()), set(b.split())
    if {t for t in ta if _NUM.match(t)} != {t for t in tb if _NUM.match(t)}:
        return False
    return len(ta & tb) / len(ta | tb) >= 0.8


def fetch_json(url, headers):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def grid_page(offset, size):
    vars_ = {"id": GRID_CATEGORY, "pageArgs": {"size": size, "offset": offset},
             "sortBy": {"name": "productReleaseDate", "isAscending": False},
             "filterBy": [], "facetOptions": []}
    ext = {"persistedQuery": {"version": 1, "sha256Hash": GRID_HASH}}
    url = ("https://web.np.playstation.com/api/graphql/v1/op?operationName=categoryGridRetrieve"
           "&variables=" + urllib.parse.quote(json.dumps(vars_, separators=(",", ":")))
           + "&extensions=" + urllib.parse.quote(json.dumps(ext, separators=(",", ":"))))
    p = LOCALE.split("-")
    loc = f"{p[0].lower()}-{p[1].upper()}" if len(p) == 2 else "en-US"
    return fetch_json(url, {"User-Agent": UA, "Accept": "application/json",
                            "x-psn-store-locale-override": loc,
                            "Origin": BASE, "Referer": BASE + "/"})


def scan_catalog(pending, max_pages=150):
    """Varre o catalogo da PS Store (paginas de 100) ate achar todos os nomes pendentes.
    pending: {nome_original: None}. Devolve {nome_original: offer_dict|{'url':...}}."""
    found, offset, size, pages = {}, 0, 100, 0
    while pending and pages < max_pages:
        try:
            root = grid_page(offset, size)
        except Exception as e:
            if pages == 0 and size > 24:
                size = 24
                continue
            print(f"  catalogo: parou ({type(e).__name__}: {e})")
            break
        grid = (root.get("data") or {}).get("categoryGridRetrieve")
        if not grid:
            err = ((root.get("errors") or [{}])[0]).get("message") or str(root)[:80]
            print(f"  catalogo: sem dados ({err})")
            break
        products = grid.get("products") or []
        for pr in products:
            for want in list(pending):
                if same_game(want, pr.get("name", "")):
                    price = pr.get("price") or {}
                    pid = pr.get("id") or ""
                    found[want] = {
                        "name": pr.get("name"),
                        "base": price.get("basePrice"), "price": price.get("discountedPrice"),
                        "base_value": money(price.get("basePrice")),
                        "price_value": money(price.get("discountedPrice")),
                        "discount": price.get("discountText"), "ends": price.get("endTime"),
                        "currency": price.get("currencyCode"),
                        "url": f"{BASE}/{LOCALE}/product/{pid}" if pid else "",
                    }
                    pending.pop(want, None)
        pages += 1
        offset += len(products)
        if (grid.get("pageInfo") or {}).get("isLast") or not products:
            break
        time.sleep(0.3)
    print(f"  catalogo: {pages} paginas lidas, {len(found)} achados")
    return found


def slugify(t):
    t = unicodedata.normalize("NFD", (t or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[’'`]", "", t).replace("&", " ")
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def slug_candidates(name):
    c = [slugify(name),
         slugify(re.split(r"\s*[:\-–—]\s+", name)[0]),
         slugify(_EDITION.sub(" ", name.lower()))]
    out = []
    for x in c:
        if x and x not in out:
            out.append(x)
    return out


def resolve_by_slug(name):
    """Pagina oficial www.playstation.com/<locale>/games/<slug>/ (traz JSON-LD com o preco)."""
    for slug in slug_candidates(name):
        url = f"https://www.playstation.com/{LOCALE}/games/{slug}/"
        code, html, _ = fetch(url, tries=1)
        time.sleep(0.8)
        if code != 200:
            continue
        p = parse(html)
        if p and same_game(name, p.get("name", "")):
            p["url"] = url
            p["status"] = "ok"
            return p
    return None


def links_from_html(html):
    ids = []
    for m in re.finditer(r"store\.playstation\.com(?:/[a-z]{2}-[a-z]{2})?/(concept|product)/([A-Za-z0-9_\-]+)", html):
        t = f"{m.group(1)}/{m.group(2)}"
        if t not in ids:
            ids.append(t)
    for m in re.finditer(r"/(concept|product)/([A-Za-z0-9_\-]+)", html):
        t = f"{m.group(1)}/{m.group(2)}"
        if t not in ids:
            ids.append(t)
    return ids[:6]


def resolve_by_search(name):
    """Plano B: pagina de busca da loja e, se falhar, DuckDuckGo/Bing. Confere o nome na pagina do jogo."""
    q = urllib.parse.quote(name)
    sources = [
        f"{BASE}/{LOCALE}/search/{q}",
        f"https://html.duckduckgo.com/html/?q={urllib.parse.quote('site:store.playstation.com ' + name)}",
        f"https://www.bing.com/search?q={urllib.parse.quote('site:store.playstation.com ' + name)}",
    ]
    for src in sources:
        code, html, _ = fetch(src, tries=1)
        if code != 200:
            continue
        html = urllib.parse.unquote(html)
        for ident in links_from_html(html):
            url = f"{BASE}/{LOCALE}/{ident}"
            c2, h2, _ = fetch(url, tries=1)
            time.sleep(1)
            if c2 != 200:
                continue
            p = parse(h2)
            if p and same_game(name, p.get("name", "")):
                p["url"] = url
                p["status"] = "ok"
                return p
    return None


def is_direct(entry):
    e = entry.strip()
    return (e.startswith("http") or re.fullmatch(r"\d+", e) is not None
            or re.match(r"^(concept|product)/", e) is not None)


def load_list(path="jogos.txt"):
    games = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            entry, _, label = line.partition("|")
            entry = entry.strip()
            games.append((to_url(entry) if is_direct(entry) else entry, label.strip()))
    return games


def test(arg):
    print(f"Locale: {LOCALE}")
    code, html, err = fetch(f"{BASE}/{LOCALE}/pages/latest", tries=1)
    print(f"[1] Pagina inicial: HTTP {code} {err}")
    target = arg or (load_list()[0][0] if os.path.exists("jogos.txt") and load_list() else "")
    if target and not target.startswith("http") and not is_direct(target):
        print(f"[2] Nome '{target}': tentando a pagina oficial (slug)...")
        p = resolve_by_slug(target)
        if p:
            print(f"    >> OK (slug): {p.get('name')} | {p['price']} | {p['url']}")
            return 0
        print("    slug nao achou; tentando catalogo...")
        f = scan_catalog({target: None}, max_pages=40).get(target)
        if f:
            print(f"    >> OK (catalogo): {f['name']} | {f['price']} (de {f['base']}) | desconto: {f['discount']}")
            return 0
        print("    catalogo nao achou; tentando busca...")
        p = resolve_by_search(target)
        if p:
            print(f"    >> OK (busca): {p.get('name')} | {p['price']} | {p['url']}")
            return 0
        print("    >> nome nao encontrado. Use a URL da PS Store desse jogo.")
        return 1
    url = to_url(target) if target else None
    if not url:
        print("[2] Sem URL de jogo para testar (passe uma URL ou preencha jogos.txt).")
        return 1 if code != 200 else 0
    code2, html2, err2 = fetch(url, tries=1)
    print(f"[2] {url}\n    HTTP {code2} {err2}")
    if code2 != 200:
        if code2 in (403, 429):
            print("    >> IP barrado/limitado: a opcao 2 (GitHub Actions) nao serve.")
        return 1
    p = parse(html2)
    if not p:
        print(f"    >> 200, mas sem preco no HTML (__NEXT_DATA__={'sim' if next_data(html2) else 'nao'}, {len(html2)} bytes).")
        return 1
    print(f"    >> OK: {p.get('name')} | {p['price']} (de {p['base']}) | desconto: {p['discount']}")
    return 0


def main():
    if "--test" in sys.argv:
        i = sys.argv.index("--test")
        sys.exit(test(sys.argv[i + 1] if len(sys.argv) > i + 1 else os.environ.get("TEST_URL", "")))
    old = {}
    prev = {}
    if os.path.exists(OUT):
        try:
            prev = json.load(open(OUT, encoding="utf-8"))
            old = prev.get("games", {})
        except ValueError:
            pass
    ids = {}
    if os.path.exists(IDS):
        try:
            ids = json.load(open(IDS, encoding="utf-8"))
        except ValueError:
            pass
    items = load_list()
    resolved, unresolved = {}, []
    # 1) nomes ainda sem URL guardada: slug da pagina oficial
    for entry, _ in items:
        if entry.startswith("http") or entry in ids or entry in resolved:
            continue
        p = resolve_by_slug(entry)
        if p:
            resolved[entry] = p
            ids[entry] = p["url"]
        else:
            unresolved.append(entry)
    # 2) o que sobrou: catalogo da loja e, por fim, busca
    if unresolved:
        print(f"{len(unresolved)} nome(s) sem pagina oficial; tentando catalogo...")
        found = scan_catalog({n: None for n in unresolved})
        for n, p in found.items():
            p["status"] = "ok"
            resolved[n] = p
            if p.get("url"):
                ids[n] = p["url"]
        for n in [n for n in unresolved if n not in resolved]:
            p = resolve_by_search(n)
            if p:
                resolved[n] = p
                ids[n] = p["url"]
    games, ok, fail = {}, 0, 0
    for n, (entry, label) in enumerate(items):
        is_name = not entry.startswith("http")
        key = ("nome:" + nkey(entry)) if is_name else game_key(entry)
        p, why = resolved.get(entry), ""
        if not p:
            url = entry if not is_name else ids.get(entry)
            if not url:
                why = "nome nao encontrado (pagina oficial, catalogo e busca falharam); use a URL do jogo"
            else:
                code, html, err = fetch(url)
                p = parse(html) if code == 200 else None
                if p:
                    p.update({"url": url, "status": "ok"})
                else:
                    why = err or ("sem preco na pagina" if code == 200 else f"HTTP {code}")
                if n < len(items) - 1:
                    time.sleep(random.uniform(1.5, 3))
        if p:
            ok += 1
            if label:
                p["name"] = label
            p.setdefault("name", entry)
            p["query"] = entry if is_name else p.get("name", "")
            games[key] = p
            print(f"OK   {key}: {p.get('name')} {p.get('price')}")
        else:
            fail += 1
            keep = dict(old.get(key, {"url": "" if is_name else entry, "name": label or entry}))
            keep["status"] = f"falhou: {why}"
            games[key] = keep
            print(f"FAIL {key}: {why}")
    if ids:
        with open(IDS, "w", encoding="utf-8") as f:
            json.dump(ids, f, ensure_ascii=False, indent=2, sort_keys=True)
    if ok == 0 and items:
        print("Nenhum preco obtido; precos.json nao foi alterado.")
        sys.exit(1)
    if prev.get("games") == games and prev.get("locale") == LOCALE:
        print("Sem mudancas.")
        return
    doc = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "locale": LOCALE, "games": games}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2, sort_keys=True)
    print(f"Gravado {OUT}: {ok} ok, {fail} falhas.")


if __name__ == "__main__":
    main()
