#!/usr/bin/env python3
"""Scraper de precos da PS Store. So biblioteca padrao do Python (3.9+).

Uso:
  python scraper.py                 # le jogos.txt e grava precos.json
  python scraper.py --test [URL]    # so imprime HTTP + preco (diagnostico)
"""
import json, os, re, sys, time, random, urllib.request, urllib.error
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
        return entry
    if re.fullmatch(r"\d+", entry):
        return f"{BASE}/{LOCALE}/concept/{entry}"
    return f"{BASE}/{LOCALE}/{entry.lstrip('/')}"


def game_key(url):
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


def find_name(html, data):
    m = re.search(r'<meta property="og:title" content="([^"]+)"', html)
    if m:
        return re.sub(r"\s*[|\-–]\s*PlayStation.*$", "", m.group(1)).strip()
    m = re.search(r"<title>([^<]+)</title>", html)
    return re.sub(r"\s*[|\-–]\s*PlayStation.*$", "", m.group(1)).strip() if m else ""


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
        # reserva: JSON-LD <script type="application/ld+json"> com offers.price
        m = re.search(r'"price"\s*:\s*"?([\d.,]+)"?', html)
        c = re.search(r'"priceCurrency"\s*:\s*"([A-Z]{3})"', html)
        if m:
            v = money(m.group(1))
            offers.append({"base": m.group(1), "price": m.group(1), "base_value": v,
                           "price_value": v, "discount": None, "ends": None,
                           "currency": c.group(1) if c else None})
    if not offers:
        return None
    top = dict(offers[0])
    top["name"] = find_name(html, data)
    top["offers"] = offers[:6]
    return top


def load_list(path="jogos.txt"):
    games = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            url, _, label = line.partition("|")
            games.append((to_url(url), label.strip()))
    return games


def test(arg):
    print(f"Locale: {LOCALE}")
    code, html, err = fetch(f"{BASE}/{LOCALE}/pages/latest", tries=1)
    print(f"[1] Pagina inicial: HTTP {code} {err}")
    url = to_url(arg) if arg else (load_list()[0][0] if os.path.exists("jogos.txt") and load_list() else None)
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
    if os.path.exists(OUT):
        try:
            old = json.load(open(OUT, encoding="utf-8")).get("games", {})
        except ValueError:
            pass
    games, ok, fail = {}, 0, 0
    items = load_list()
    for n, (url, label) in enumerate(items):
        key = game_key(url)
        code, html, err = fetch(url)
        p = parse(html) if code == 200 else None
        if p:
            ok += 1
            if label:
                p["name"] = label
            p.update({"url": url, "status": "ok"})
            games[key] = p
            print(f"OK   {key}: {p.get('name')} {p['price']}")
        else:
            fail += 1
            why = err or ("sem preco na pagina" if code == 200 else f"HTTP {code}")
            keep = dict(old.get(key, {"url": url, "name": label}))
            keep["status"] = f"falhou: {why}"
            games[key] = keep   # mantem o ultimo preco conhecido
            print(f"FAIL {key}: {why}")
        if n < len(items) - 1:
            time.sleep(random.uniform(2, 4))
    if ok == 0 and items:
        print("Nenhum preco obtido; precos.json nao foi alterado.")
        sys.exit(1)
    prev = {}
    if os.path.exists(OUT):
        try:
            prev = json.load(open(OUT, encoding="utf-8"))
        except ValueError:
            pass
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
