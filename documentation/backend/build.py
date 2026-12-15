"""Construit le guide statique à partir des déclarations Django, sans ouvrir SQLite."""
import ast
from html import escape
from pathlib import Path
import re

OUT = Path(__file__).resolve().parent
BACK = OUT.parents[1] / "backend"
DOMAINS = ("parcelles", "missions", "mesures", "irrigation", "incidents")


def source_id(path):
    return "src-" + path.replace("/", "-").replace(".", "-")


def dictionary():
    for app in DOMAINS:
        path = f"{app}/models.py"
        source = (BACK / path).read_text(encoding="utf-8-sig")
        for model in ast.parse(source).body:
            if not isinstance(model, ast.ClassDef):
                continue
            fields = {"id": "BigAutoField (clé primaire automatique)"}
            for node in model.body:
                if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                        and ast.unparse(node.value.func).startswith("models.")):
                    fields[node.targets[0].id] = ast.get_source_segment(source, node.value)
            rows = "".join(f"<tr><th>{key}</th><td><code>{escape(value)}</code></td></tr>"
                           for key, value in fields.items())
            name = model.name
            yield f'''<details id="model-{name}">
  <summary><i class="bi bi-table"></i>{name}<small>{app}_{name.lower()}</small></summary>
  <p><a href="base-de-donnees.html#table-{name}">Rôle et description des champs</a> · <a href="#{source_id(path)}">{path}</a></p>
  <div class="scroll"><table><thead><tr><th>Champ</th><th>Déclaration Django</th></tr></thead><tbody>{rows}</tbody></table></div>
</details>'''


def sources():
    # Limiter la publication aux répertoires de code du projet.
    files = [BACK / "manage.py", BACK / "requirements.txt"]
    for folder in (*DOMAINS, "api", "roboagri_config", "templates", "tests"):
        files.extend(p for p in (BACK / folder).rglob("*") if p.suffix in (".py", ".html"))
    for path in sorted(files):
        rel = path.relative_to(BACK).as_posix()
        anchor = source_id(rel)
        source = path.read_text(encoding="utf-8-sig")
        source = re.sub(r"(?m)^SECRET_KEY\s*=.*$", "SECRET_KEY = '[CLÉ MASQUÉE]'", source)
        symbols = []
        if path.suffix == ".py":
            symbols = sorted((n.lineno, n.name) for n in ast.walk(ast.parse(source))
                             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
        links = " · ".join(f'<a href="#{anchor}-L{i}">{name} <small>L{i}</small></a>'
                           for i, name in symbols)
        lines = "".join(f'<span id="{anchor}-L{i}"><i>{i}</i>{escape(line)}\n</span>'
                        for i, line in enumerate(source.splitlines(), 1))
        body = f'<p class="symbols">{links}</p>' if links else ""
        body += f'<pre class="source-code"><code>{lines}</code></pre>' if lines else "<p>Fichier vide.</p>"
        yield f'''<details class="source-file" id="{anchor}">
  <summary><i class="bi bi-file-earmark-code"></i>{escape(rel)}<small>{len(source.splitlines())} lignes</small></summary>
  {body}
</details>'''


def build():
    page = (OUT / "template.html").read_text(encoding="utf-8")
    models = list(dictionary())
    page = page.replace("{{count}}", str(len(models))).replace("{{models}}", "\n".join(models))
    page = page.replace("{{sources}}", "\n".join(sources()))
    if "django-insecure-" in page:
        raise ValueError("La clé Django doit être masquée avant publication.")
    (OUT / "index.html").write_text(page, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    build()
