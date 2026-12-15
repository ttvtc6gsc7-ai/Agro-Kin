"""Contrôle des trois guides statiques et des liens d’aide de l’application."""
from html.parser import HTMLParser
from pathlib import Path
import re

DOC = Path(__file__).resolve().parent.parent


class Guide(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.ids = set()
        self.links = []
        self.content = path.read_text(encoding="utf-8")
        self.feed(self.content)
        self.close()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if anchor := values.get("id"):
            assert anchor not in self.ids, f"{self.path} : doublon #{anchor}"
            self.ids.add(anchor)
        if tag == "a":
            self.links.append(values.get("href", ""))
        if tag == "script" or (tag == "link" and values.get("rel") == "stylesheet"):
            name = values.get("src") or values.get("href")
            assert (self.path.parent / name).is_file(), f"Ressource absente : {name}"


guides = {name: Guide(DOC / name) for name in (
    "backend/index.html", "frontend.html", "base-de-donnees.html"
)}
for name, guide in guides.items():
    for href in guide.links:
        if href.startswith("/"):
            continue
        target, _, anchor = href.partition("#")
        destination = guides[target or name]
        assert not anchor or anchor in destination.ids, f"{name} : lien cassé {href}"
    assert {"print", "search", "menu", "chapitres", "contenu"} <= guide.ids

backend = guides["backend/index.html"]
assert "django-insecure-" not in backend.content
assert "{{sources}}" not in backend.content and "{{models}}" not in backend.content
models = {key[6:] for key in backend.ids if key.startswith("model-")}
tables = {key[6:] for key in guides["base-de-donnees.html"].ids if key.startswith("table-")}
assert models == tables and models, f"Fiches manquantes : {models ^ tables}"
pages = 0
for page in (DOC.parent / "frontend").glob("*.html"):
    match = re.search(r'data-page="([^"]+)"', page.read_text(encoding="utf-8"))
    if match:
        key = "dashboard" if match[1] == "index" else match[1]
        assert "page-" + key in guides["frontend.html"].ids, page
        pages += 1

print(f"OK : {len(guides)} guides, {len(models)} modèles, {pages} écrans, "
      f"{sum(len(g.links) for g in guides.values())} liens contrôlés (hors application).")
