"""Ensayo del bot: lee las fuentes y prepara tarjetas, stories y textos en la carpeta muestra/.

No publica, no escribe por Telegram y no guarda el estado. Una fuente que falla no para las demás.
"""
import os, pathlib, sys
from datetime import datetime

for name in ("TG_TOKEN", "TG_CHAT_ID", "IG_TOKEN", "IG_USER_ID"):   # bot.py los pide al cargarse. Aquí no se usan
    os.environ[name] = "muestra"
os.environ.setdefault("GITHUB_REPOSITORY", "cuenta/repositorio")

import bot, resumen

OUT = pathlib.Path("muestra")
OUT.mkdir(exist_ok=True)
bot.IMG_DIR = OUT
sent = {}


def no_network(*args, **kwargs):
    raise RuntimeError("la muestra no escribe por Telegram ni en Instagram")


def keep(state, pid, item, auto_at=None):
    item["message_id"] = 0
    sent[pid] = item


bot.tg = bot.create_container = bot.publish_container = bot.git_push = no_network
bot.send_proposal = keep


def show(pid, item):
    """Guarda el texto y la story de una propuesta y los enseña en el registro."""
    (OUT / f"{pid}.txt").write_text(item["caption"], encoding="utf-8")
    bot.render_story({"caption": item["caption"]}, OUT / f"{pid}-story.jpg")
    print(f"----- {pid}\n{item['caption']}\n", flush=True)


def main():
    failed = []
    state = {"pending": {}, "published": [], "titles": {}, "seen": {}, "last": {}}
    for src in bot.SOURCES:
        if not src.get("enabled", True):
            print(f"[{src['id']}] apagada")
            continue
        try:
            items = {"rss": bot.fetch_rss, "stib": bot.fetch_stib}.get(src["type"], bot.fetch_page)(src)
            print(f"[{src['id']}] {len(items)} elementos", flush=True)
            before = set(sent)
            for item in [i for i in items if src["type"] != "page" or len(i["title"]) > 25][:3]:
                bot.propose(src, item, state)
                if set(sent) - before:   # con un ejemplo por fuente basta
                    break
            for pid in set(sent) - before:
                show(pid, sent[pid])
        except Exception as e:
            failed.append(src["id"])
            print(f"[{src['id']}] ha fallado: {type(e).__name__}: {e}", flush=True)
    today = datetime.now(resumen.TIMEZONE).date()
    news = resumen.choose(resumen.config(), today)
    if news:
        resumen.render(news, today, OUT / "resumen.jpg")
        show("resumen", {"caption": resumen.caption(news, today)})
    else:
        print("[resumen] sin noticias traducidas")
    if failed:
        sys.exit(f"Fuentes con fallos: {', '.join(failed)}")


if __name__ == "__main__":
    main()
