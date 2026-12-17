"""Lokální databáze receptů s fuzzy vyhledáváním. Nové recepty přidává skill /novy-recept přes --pridat."""
from __future__ import annotations

import json
from pathlib import Path

from rapidfuzz import fuzz

from . import DATA_DIR
from .matching import normalize

DB_PATH = DATA_DIR / "recipes.json"


def load(path: Path = DB_PATH) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def save(recipes: list[dict], path: Path = DB_PATH) -> None:
    path.write_text(json.dumps(recipes, ensure_ascii=False, indent=1), encoding="utf-8")


def _score(query: str, recipe: dict) -> float:
    q = normalize(query)
    best = 0.0
    for label in [recipe["name"], *recipe.get("aliases", [])]:
        lab = normalize(label)
        # token_set_ratio: "svickova" ~ "svickova na smetane"; WRatio řeší překlepy.
        best = max(best, fuzz.token_set_ratio(q, lab), fuzz.WRatio(q, lab) * 0.95)
    return best


def search(query: str, recipes: list[dict] | None = None, limit: int = 3, threshold: float = 82) -> list[dict]:
    recipes = load() if recipes is None else recipes
    scored = sorted(((_score(query, r), r) for r in recipes), key=lambda x: -x[0])
    return [r for s, r in scored[:limit] if s >= threshold]


UNITS = {"g", "kg", "ml", "l", "ks", "lžíce"}


def validate(data) -> list[dict]:
    """Zkontroluje recepty (seznam nebo {"recipes": [...]}) a vrátí je v normalizovaném tvaru.

    Vyhodí ValueError s popisem první chyby – do DB se nesmí dostat nic, co by rozbilo hledání.
    """
    if isinstance(data, dict):
        data = data.get("recipes", [data] if "name" in data else None)
    if not isinstance(data, list) or not data:
        raise ValueError("čekám seznam receptů nebo {\"recipes\": [...]}")
    out = []
    for n, r in enumerate(data, 1):
        where = f"recept {n}"
        if not isinstance(r, dict) or not str(r.get("name", "")).strip():
            raise ValueError(f"{where}: chybí name")
        where = f"recept „{r['name']}“"
        portions = r.get("portions", 4)
        if not isinstance(portions, int) or portions < 1:
            raise ValueError(f"{where}: portions musí být kladné celé číslo")
        ings = r.get("ingredients")
        if not isinstance(ings, list) or not ings:
            raise ValueError(f"{where}: chybí ingredients")
        clean_ings = []
        for ing in ings:
            item = str(ing.get("item", "")).strip() if isinstance(ing, dict) else ""
            if not item:
                raise ValueError(f"{where}: ingredience bez item")
            qty, unit = ing.get("qty"), ing.get("unit")
            if not isinstance(qty, (int, float)) or isinstance(qty, bool) or qty <= 0:
                raise ValueError(f"{where}, {item}: qty musí být kladné číslo")
            if unit not in UNITS:
                raise ValueError(f"{where}, {item}: unit musí být jedno z {sorted(UNITS)}")
            c = {"item": item, "qty": qty, "unit": unit,
                 "search": str(ing.get("search") or item).strip().lower()}
            if ing.get("pantry") is True:
                c["pantry"] = True
            clean_ings.append(c)
        aliases = [str(a) for a in r.get("aliases", []) if str(a).strip()]
        out.append({"name": r["name"].strip(), "aliases": aliases, "portions": portions,
                    "ingredients": clean_ings})
    return out


def add(new: list[dict], query: str, path: Path | None = None) -> list[str]:
    """Uloží nové recepty do DB (dotaz jako alias), aby příští běh stál 0 tokenů. Vrátí názvy uložených."""
    path = path or DB_PATH
    db = load(path)
    names = {normalize(r["name"]) for r in db}
    added = []
    for r in new:
        if normalize(r["name"]) in names:
            continue
        aliases = r.setdefault("aliases", [])
        if query and query not in aliases:
            aliases.append(query)
        r["source"] = "claude-code"
        db.append(r)
        names.add(normalize(r["name"]))
        added.append(r["name"])
    save(db, path)
    return added
