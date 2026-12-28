"""
Resumen de noticias del final del día.

Lee los medios de resumen.json, elige las noticias de hoy más útiles para quien vive en Bruselas,
traduce el titular y la primera frase, y prepara la tarjeta y el texto. No publica nada: de eso
se encarga bot.py, y solo si "activo" es true.

Para ver una muestra sin publicar: python muestra.py
"""
import calendar, html, json, os, pathlib, re, warnings
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from playwright.sync_api import sync_playwright

import marca
from traductor import deepl

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
CONFIG = pathlib.Path("resumen.json")
NEWS = pathlib.Path("noticias.json")   # lo ya publicado, lo escribe bot.py
TIMEZONE = ZoneInfo("Europe/Brussels")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; avisos-bot/1.0)"}
MONTHS = ("janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro").split()
CAPTION_START = "Notícias de hoje em Bruxelas e na Bélgica, "   # bot.py reconoce así los resúmenes
MAX_PHRASE = 200      # una primera frase más larga no se pone: cortarla podría cambiar lo que dice

CARD_PHRASE = 110     # en la tarjeta solo caben frases cortas; las demás van en el texto de la publicación


def config():
    return json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {"activo": False}


def plain(text):
    return " ".join(BeautifulSoup(text or "", "html.parser").get_text(" ").split())


def first_sentence(text):
    sentence = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý\"«“])", text)[0].strip()
    ok = 30 <= len(sentence) <= MAX_PHRASE and sentence[-1] in ".!?" and not sentence.endswith(("...", "[…]"))
    return sentence if ok else ""


def read_sitemap(content):
    """Lista de noticias en formato Google News, para medios que no dan RSS. No trae resumen."""
    soup = BeautifulSoup(content.decode("utf-8", "replace").split("?>", 1)[-1], "html.parser")
    return [{"title": u.find("news:title").get_text(), "link": u.find("loc").get_text(strip=True),
             "published_parsed": datetime.fromisoformat(u.find("news:publication_date").get_text(strip=True))
             .astimezone(timezone.utc).timetuple()}
            for u in soup.find_all("url") if u.find("news:title") and u.find("news:publication_date")]


def page_phrase(url):
    """Primera frase de la descripción que el propio medio pone en la página, si la lista no la trae."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=20)
        r.raise_for_status()
        tag = BeautifulSoup(r.content, "html.parser").find("meta", attrs={"name": "description"})
        return first_sentence(plain(tag.get("content"))) if tag else ""
    except Exception:
        return ""


def read_feed(src, today):
    """Noticias que el medio ha publicado hoy, hora de Bruselas."""
    r = requests.get(src["url"], headers=HEADERS, timeout=30)
    r.raise_for_status()
    entries = read_sitemap(r.content) if src.get("tipo") == "sitemap" else feedparser.parse(r.content).entries
    news = []
    for e in entries:
        stamp = e.get("published_parsed") or e.get("updated_parsed")
        if not (stamp and e.get("title") and e.get("link")):
            continue
        when = datetime.fromtimestamp(calendar.timegm(stamp), timezone.utc).astimezone(TIMEZONE)
        if when.date() != today:
            continue
        news.append({"title": plain(e["title"]), "phrase": first_sentence(plain(e.get("summary"))),
                     "link": e["link"], "source": src["nombre"], "lang": src["idioma"],
                     "local": src.get("local", False), "when": when.isoformat()})
    return news


def has(word, text):
    """Busca la palabra entera (o su plural). Con * al final, cualquier palabra que empiece así."""
    end = "" if word.endswith("*") else r"(?:s|es|en)?(?!\w)"
    return re.search(rf"(?<!\w){re.escape(word.rstrip('*'))}{end}", text) is not None


def score(item, cfg):
    """Utilidad de la noticia. 0 si no trata de ningún tema de la lista."""
    title, text = item["title"].lower(), f"{item['title']} {item['phrase']}".lower()
    if any(has(w, text) for w in cfg["fuera"]):
        return 0
    useful = cfg["temas"]["4"] + cfg["temas"]["2"]   # transporte, huelgas, avisos y Bruselas
    if any(has(w, text) for w in cfg["sucesos"]) and not item["local"] and not any(has(w, text) for w in useful):
        return 0   # un suceso de otra ciudad no interesa en Bruselas
    points = 0
    for weight, words in cfg["temas"].items():
        if any(has(w, title) for w in words):
            points += int(weight)
        elif any(has(w, text) for w in words):
            points += int(weight) / 2
    return points + (1 if points and item["local"] else 0)


def same_story(a, b):
    """True si dos titulares en portugués cuentan lo mismo."""
    x, y = ({w for w in re.findall(r"\w+", t.lower()) if len(w) > 3} for t in (a, b))
    common = len(x & y)
    share = common / min(len(x), len(y)) if x and y else 0
    return share >= 0.5 or common >= 3 and share >= 0.4


def topic(text):
    """Las palabras que dicen de qué va un titular, sin género ni número y sin las que salen en todos."""
    words = {w[:5] for w in re.findall(r"[^\W\d]+", text.lower()) if len(w) > 3}
    jail = {"prisã", "prisõ", "prisi", "penit", "cadei"}   # prisão, prisões, prisional y penitenciário son el mismo asunto
    if words & jail:
        words = words - jail | {"prisã"}
    return words - {"bruxe", "bélgi", "belga", "belgo", "sobre", "desde", "entre", "segun", "após", "para", "pela", "pelo",
                    "está", "será", "mais", "como", "devid"}


def past_news(cfg, today):
    """Lo que ya salió en los resúmenes de los últimos días."""
    since = (today - timedelta(days=cfg["dias_sin_repetir"])).isoformat()
    days = json.loads(NEWS.read_text(encoding="utf-8")) if NEWS.exists() else []
    return [n for d in days if since <= d["date"] < today.isoformat() for n in d["news"]]


def already_told(item, past, cfg):
    """True si la noticia ya salió otro día y el titular nuevo no trae un cambio importante."""
    title, new = item["pt"].lower(), topic(item["pt"])
    for old in past:
        before = topic(old["title"])
        common = len(new & before)
        same = common >= 3 and common / min(len(new), len(before)) >= 0.4
        if (same or item["link"] == old["url"]) and not any(
                has(w, title) and not has(w, old["title"].lower()) for w in cfg["cambios"]):
            return True
    return False


def choose(cfg, today):
    """Las noticias del resumen, ya traducidas, de la más útil a la menos."""
    news = []
    for src in cfg["medios"]:
        try:
            found = read_feed(src, today)
            print(f"[resumen] {src['nombre']}: {len(found)} noticias de hoy")
            news += found
        except Exception as e:
            print(f"[resumen] {src['nombre']} no se pudo leer: {type(e).__name__}")
    for item in news:
        item["score"] = score(item, cfg)
    news = sorted((n for n in news if n["score"] >= 2), key=lambda n: (n["score"], n["when"]), reverse=True)
    chosen, per_source, past = [], {}, past_news(cfg, today)
    for item in news[:20]:   # tope de traducciones al día
        if len(chosen) >= cfg["maximo"]:
            break
        if per_source.get(item["source"], 0) >= cfg["por_medio"]:
            continue
        item["pt"] = deepl(item["title"], item["lang"])
        if not item["pt"] or any(same_story(item["pt"], c["pt"]) for c in chosen):
            continue
        if already_told(item, past, cfg):
            print(f"[resumen] ya salió otro día: {item['es']}")
            continue
        item["phrase"] = item["phrase"] or page_phrase(item["link"])
        item["phrase_pt"] = deepl(item["phrase"], item["lang"]) if item["phrase"] else ""
        per_source[item["source"]] = per_source.get(item["source"], 0) + 1
        chosen.append(item)
    return chosen


def day_text(day):
    return f"{day.day} de {MONTHS[day.month - 1]}"


def caption(items, day):
    lines = [CAPTION_START + day_text(day), ""]
    for n in items:
        lines.append(n["pt"])
        if n["phrase_pt"]:
            lines.append(n["phrase_pt"])
        lines += [f"{n['source']}: {n['link']}", ""]
    lines += ["Link de cada notícia na bio.",
              "Títulos e frases traduzidos automaticamente. O texto válido é o original.", "",
              "Conta não oficial."]
    text = "\n".join(lines)
    if len(text) > 2200:   # tope de Instagram: se quitan las frases y quedan titulares y enlaces
        return caption([{**n, "phrase_pt": ""} for n in items], day) if any(n["phrase_pt"] for n in items) else text[:2200]
    return text


CARD = marca.poner("""<!doctype html><html lang="pt"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,100..900&display=swap" rel="stylesheet">
<style>* { margin: 0; box-sizing: border-box; } .c { font-weight: 800; font-stretch: 78%; letter-spacing: -0.012em; }
.l { flex: 1; min-height: 0; overflow: hidden; padding: 44px 80px 0; display: flex; flex-direction: column; justify-content: space-evenly; font-size: 40px; }
.n h2 { font-size: 1em; line-height: 1.08; } .n p { font-size: .66em; line-height: 1.3; margin-top: .3em; font-weight: 500; } .n b { color: __HOME__; white-space: nowrap; }</style></head><body>
<div style="width: 1080px; height: 1350px; background: #FFFFFF; color: __INK__; font-family: Archivo, 'DejaVu Sans', sans-serif; display: flex; flex-direction: column">
<div style="flex: none; height: 300px; background: __HOME__; color: #FFFFFF; padding: 0 80px; display: flex; justify-content: space-between; align-items: flex-end; gap: 30px">
<div style="align-self: center"><h1 class="c" style="font-size: 98px; line-height: 1; white-space: nowrap">Notícias de hoje</h1>
<p style="font-size: 31px; font-weight: 600; margin-top: 12px; white-space: nowrap">Bruxelas e Bélgica, __DAY__</p></div>
<div style="flex: none; width: 240px; height: 141px">__BIRDS__</div></div>
<div class="l">__ITEMS__</div>
<div style="flex: none; padding: 36px 80px 40px; display: flex; justify-content: space-between; align-items: flex-end; gap: 40px">
<p style="font-size: 24px; line-height: 1.35; font-weight: 500; color: #4A5669">Link de cada notícia na bio.<br>Tradução automática. Conta não oficial.<br>Publicado por __ACCOUNT__</p><div style="flex: none; width: 130px; height: 130px">__LOGO__</div></div>
</div></body></html>""")

# La letra más grande con la que cabe la lista
FIT = """() => { const l = document.querySelector('.l'); let s = 54;
  while (s > 24 && l.scrollHeight > l.clientHeight) l.style.fontSize = --s + 'px'; }"""


def short(n):
    phrase = n["phrase_pt"] or ""
    return phrase if len(phrase) <= CARD_PHRASE else ""


def render(items, day, out_jpg):
    rows = "".join(
        f'<div class="n"><h2 class="c">{html.escape(n["pt"])}</h2><p>{html.escape(short(n))} '
        f'<b>{html.escape(n["source"])}</b></p></div>' for n in items)
    page_html = (CARD.replace("__DAY__", f"{day_text(day)} de {day.year}").replace("__ITEMS__", rows))
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 1350})
        page.set_content(page_html, wait_until="networkidle")
        page.wait_for_timeout(500)
        page.evaluate(FIT)
        page.screenshot(path=str(out_jpg), type="jpeg", quality=92)
        browser.close()
