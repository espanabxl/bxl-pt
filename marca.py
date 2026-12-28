"""
Nombre de la cuenta, colores y logo. Se cambian en marca.json y en la carpeta marca/, sin tocar código:

  marca/simbolo.svg   el logo redondo
  marca/aves.svg      el gallo y el tucán, cortados por abajo para que se apoyen en una línea
  marca/letras.svg    "bxl". Usa currentColor: cada tarjeta le da su color
  marca/icono.svg     el icono de la página web

color_casa es el fondo de los avisos de Portugal y Brasil, y color_belgica el de los belgas.
Mientras "activo" sea false, el bot no lee fuentes, no escribe por Telegram y no publica.
"""
import json, pathlib, sys

CONFIG = json.loads(pathlib.Path("marca.json").read_text(encoding="utf-8"))
CUENTA = CONFIG["cuenta"] or "@(nome por decidir)"
COLOR_CASA, COLOR_BELGICA = CONFIG["color_casa"], CONFIG["color_belgica"]


def poner(plantilla):
    """Pone el nombre, los colores y el logo en una plantilla de tarjeta o de story."""
    for marca, valor in {"__LOGO__": pathlib.Path("marca/simbolo.svg").read_text(encoding="utf-8"),
                         "__BIRDS__": pathlib.Path("marca/aves.svg").read_text(encoding="utf-8"),
                         "__LETTERS__": pathlib.Path("marca/letras.svg").read_text(encoding="utf-8"),
                         "__ACCOUNT__": CUENTA, "__HOME__": COLOR_CASA,
                         "__ACCENT__": CONFIG["color_acento"], "__INK__": CONFIG["color_tinta"]}.items():
        plantilla = plantilla.replace(marca, valor)
    return plantilla


def comprobar():
    """Para el bot si la cuenta no está lista."""
    if not CONFIG["activo"] or not CONFIG["cuenta"]:
        sys.exit('La cuenta no está en marcha: falta "cuenta" o "activo" en marca.json.')
