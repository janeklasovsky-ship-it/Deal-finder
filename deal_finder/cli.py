"""CLI: vyhodny-nakup "svíčková" [--recept N] [--porce N] [--bez-klubu] [--spiz]
     vyhodny-nakup "svíčková" --kde "Masarykova 10, Brno" [--doprava pesky|kolo|auto] [--okruh 3]
     vyhodny-nakup "pad thai" --pridat recepty.json   (uloží recepty z /novy-recept)"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import math
import sys
import tomllib
import webbrowser

from . import DATA_DIR, ROOT, recipes as recipe_db
from .optimize import choose, fetch_offers
from .report import console, show_recipes, show_results, show_trip
from .sources.base import Fetcher


def load_config() -> dict:
    path = ROOT / "config.toml"
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def scale(recipe: dict, portions: int | None) -> dict:
    r = copy.deepcopy(recipe)
    base = r.get("portions") or 4
    if not portions or portions == base:
        return r
    k = portions / base
    for ing in r["ingredients"]:
        if ing.get("pantry") or not ing.get("qty"):
            continue
        q = ing["qty"] * k
        ing["qty"] = math.ceil(q) if ing.get("unit") in ("ks", "lžíce") else round(q)
    r["portions"] = portions
    return r


def add_recipes(query: str, source: str) -> int:
    """Uloží recepty z JSON (soubor nebo '-' = stdin) do DB; dotaz se přidá jako alias."""
    raw = sys.stdin.read() if source == "-" else open(source, encoding="utf-8").read()
    try:
        new = recipe_db.validate(json.loads(raw))
    except json.JSONDecodeError as e:
        console.print(f"[red]Neplatný JSON: {e}[/]")
        return 1
    except ValueError as e:
        console.print(f"[red]Recept nejde uložit: {e}[/]")
        return 1
    added = recipe_db.add(new, query)
    console.print("Uloženo: " + (", ".join(added) if added else "nic nového (recept už v databázi je)"))
    return 0


def pick(recipes: list[dict], index: int | None) -> dict | None:
    if index:
        return recipes[index - 1] if 0 < index <= len(recipes) else None
    if len(recipes) == 1 or not sys.stdin.isatty():
        return recipes[0]
    while True:
        ans = console.input(f"Vyber recept [1-{len(recipes)}] (Enter = 1): ").strip() or "1"
        if ans.isdigit() and 0 < int(ans) <= len(recipes):
            return recipes[int(ans) - 1]


async def shop(recipe: dict, cfg: dict, args) -> None:
    to_buy = [i for i in recipe["ingredients"] if args.spiz or not i.get("pantry")]
    pantry = [i for i in recipe["ingredients"] if i not in to_buy]
    sources = args.zdroje.split(",") if args.zdroje else cfg.get("sources", ["kupi", "akcniceny", "letakomat"])
    warnings: list[str] = []
    with console.status(f"Hledám akce pro {len(to_buy)} ingrediencí na {', '.join(sources)}…"):
        async with Fetcher(DATA_DIR / "cache" / "http", cfg.get("cache_ttl_hours", 6),
                           cfg.get("request_delay_s", 1.0)) as f:
            offers = await fetch_offers(f, [i.get("search") or i["item"] for i in to_buy], sources, warnings.append)
    results = choose(
        to_buy, offers,
        allow_club=cfg.get("allow_club", True) and not args.bez_klubu,
        exclude_shops=cfg.get("exclude_shops", []),
        n_alternatives=cfg.get("alternatives", 2),
    )
    show_results(recipe, results, pantry)
    for w in dict.fromkeys(warnings):
        console.print(f"[yellow]Varování: {w}[/]")
    if args.kde:
        trip_route(recipe, results, cfg, args)


def trip_route(recipe: dict, results, cfg: dict, args) -> None:
    """Jen na vyžádání (--kde): pobočky v okolí, poskládání nákupu, pořadí zastávek a mapa."""
    from .map_html import write_map
    from .route import RouteError, plan_trip

    cfg = dict(cfg)
    if args.doprava:
        cfg["doprava"] = args.doprava
    if args.okruh:
        cfg["okruh_km"] = args.okruh
    try:
        with console.status("Hledám obchody kolem tebe a skládám trasu…"):
            trip = plan_trip(results, args.kde, cfg, DATA_DIR / "cache" / "geo")
    except RouteError as e:
        console.print(f"[red]{e}[/]")
        return
    path = write_map(trip, recipe, DATA_DIR / "trasa.html")
    show_trip(trip, path)
    if trip.stops and sys.stdout.isatty() and not args.neotvirat:
        webbrowser.open(path.as_uri())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="vyhodny-nakup", description="Recept podle chuti + nejlevnější akční ingredience.")
    p.add_argument("chut", nargs="+", help="na co máš chuť, např. svíčková")
    p.add_argument("--recept", type=int, help="číslo receptu z nabídky (jinak se zeptá)")
    p.add_argument("--porce", type=int, help="počet porcí (výchozí podle receptu)")
    p.add_argument("--bez-klubu", action="store_true", help="vynechat akce jen pro věrnostní kartu/aplikaci")
    p.add_argument("--spiz", action="store_true", help="hledat i ingredience ze spíže (sůl, koření…)")
    p.add_argument("--zdroje", help="čárkami oddělené zdroje, např. kupi,akcniceny")
    p.add_argument("--kde", metavar="ADRESA",
                   help="kde jsi (adresa nebo 'lat,lon'): najde obchody kolem, poskládá nákup a nakreslí trasu")
    p.add_argument("--doprava", choices=["pesky", "kolo", "auto"], help="jak se přesouváš (výchozí z config.toml)")
    p.add_argument("--okruh", type=float, metavar="KM", help="okruh hledání obchodů v km (výchozí z config.toml)")
    p.add_argument("--neotvirat", action="store_true", help="neotvírat mapu v prohlížeči")
    p.add_argument("--pridat", metavar="SOUBOR",
                   help="uložit recepty z JSON souboru ('-' = stdin) do databáze; jídlo se uloží jako alias")
    args = p.parse_args(argv)

    query = " ".join(args.chut)
    if args.pridat:
        return add_recipes(query, args.pridat)
    cfg = load_config()
    recipes = recipe_db.search(query)
    if not recipes:
        console.print(f"[yellow]Jídlo „{query}“ v databázi nemám.[/] "
                      f"V Claude Code v tomhle projektu napiš: [bold]/novy-recept {query}[/]")
        return 2
    show_recipes(recipes)
    recipe = pick(recipes, args.recept)
    if not recipe:
        console.print("[red]Neplatné číslo receptu.[/]")
        return 1
    asyncio.run(shop(scale(recipe, args.porce), cfg, args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
