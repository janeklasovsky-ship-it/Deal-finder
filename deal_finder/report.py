"""Výpis výsledků do terminálu."""
from __future__ import annotations

from collections import defaultdict

from rich.console import Console
from rich.table import Table

from .optimize import ItemResult

console = Console()
CLUB = "🎫"


def fmt_kc(x: float) -> str:
    return f"{x:,.2f} Kč".replace(",", " ").replace(".", ",")


def short(text: str, n: int = 42) -> str:
    """Zkrátí název produktu; letáky často opakují text ("Smetana 31%, Smetana 31%")."""
    first = text.split(", ")
    text = ", ".join(dict.fromkeys(first))
    return text if len(text) <= n else text[: n - 1].rstrip(" ,") + "…"


def fmt_qty(ing: dict) -> str:
    q = ing.get("qty")
    if not q:
        return ""
    q = int(q) if float(q).is_integer() else q
    return f"{q} {ing.get('unit', '')}".strip()


def show_recipes(recipes: list[dict]) -> None:
    for i, r in enumerate(recipes, 1):
        items = ", ".join(x["item"] for x in r["ingredients"] if not x.get("pantry"))
        console.print(f"[bold]{i}. {r['name']}[/] ({r.get('portions', 4)} porce) – {items}")


def show_results(recipe: dict, results: list[ItemResult], pantry: list[dict]) -> None:
    t = Table(title=f"Nejlevnější nákup: {recipe['name']} ({recipe.get('portions', 4)} porce)",
              show_lines=False, header_style="bold")
    t.add_column("Ingredience", overflow="fold")
    t.add_column("Potřeba", no_wrap=True)
    t.add_column("Obchod", overflow="fold")
    t.add_column("Produkt", overflow="fold", ratio=3)
    t.add_column("Ks", justify="right", no_wrap=True)
    t.add_column("Cena", justify="right", no_wrap=True)
    t.add_column("Platnost", overflow="fold")
    t.add_column("Zdroj", overflow="fold")
    t.add_column("", no_wrap=True)
    total, missing = 0.0, []
    by_shop: dict[str, list[str]] = defaultdict(list)
    for r in results:
        ing = r.ingredient
        if not r.best:
            missing.append(ing["item"])
            t.add_row(ing["item"], fmt_qty(ing), "[dim]není v akci[/]", "", "", "", "", "", "")
            continue
        o, b = r.best.offer, r.best
        total += b.total
        by_shop[o.shop].append(f"{ing['item']} ({b.packs}× {short(o.product, 50)})")
        flags = (CLUB if o.club else "") + ("≈" if not b.exact else "")
        t.add_row(f"[bold]{ing['item']}[/]", fmt_qty(ing), o.shop, short(o.product), str(b.packs),
                  fmt_kc(b.total), o.valid, o.source, flags)
        for a in r.alternatives:
            ao = a.offer
            t.add_row("", "", f"[dim]{ao.shop}[/]", f"[dim]{short(ao.product)}[/]", f"[dim]{a.packs}[/]",
                      f"[dim]{fmt_kc(a.total)}[/]", f"[dim]{ao.valid}[/]", f"[dim]{ao.source}[/]",
                      (CLUB if ao.club else "") + ("≈" if not a.exact else ""))
    console.print(t)
    console.print(f"[bold green]Celkem za akční položky: {fmt_kc(total)}[/]"
                  + (f"  ·  bez akce: {', '.join(missing)}" if missing else ""))
    console.print(f"[dim]{CLUB} = jen s věrnostní kartou / aplikací / kuponem · ≈ = velikost balení nešla porovnat, počítá se 1 ks[/]")
    if pantry:
        console.print("[dim]Ze spíže (nehledáno): " + ", ".join(p["item"] for p in pantry) + "[/]")
    console.print("\n[bold]Co koupit kde:[/]")
    for shop, items in sorted(by_shop.items(), key=lambda kv: -len(kv[1])):
        console.print(f"  [bold]{shop}[/]: " + "; ".join(items))


MODE_VERB = {"pesky": "pěšky", "kolo": "na kole", "auto": "autem"}


def show_trip(trip, map_path) -> None:
    """Výpis nákupní trasy (trip = route.TripPlan)."""
    from .map_html import fmt_km, fmt_min  # pozdní import: map_html importuje report

    plan, route = trip.plan, trip.route
    console.print(f"\n[bold]Nákupní trasa[/] z: {trip.start.label}")
    if not trip.stops:
        console.print(f"[yellow]V okruhu {trip.radius_m / 1000:g} km není žádný obchod s akční nabídkou. "
                      f"Zkus větší okruh (--okruh).[/]")
        return
    for i, stop in enumerate(trip.stops, 1):
        b = stop.branch
        d, t = route.legs[i - 1] if i - 1 < len(route.legs) else (b.dist_m, 0)
        console.print(f"  [bold]{i}. {b.name}[/], {b.address or 'adresa v OSM chybí'} "
                      f"[dim]({fmt_km(d)}, {fmt_min(t)})[/] – {fmt_kc(stop.total)}")
        for a in stop.items:
            o, p = a.priced.offer, a.priced
            more = p.total - a.cheapest_nearby.total
            extra = (f" [dim](v {a.cheapest_nearby.offer.shop} o {fmt_kc(more)} levněji)[/]"
                     if more > 0.005 else "")
            console.print(f"       {a.ingredient['item']}: {p.packs}× {short(o.product, 50)}"
                          f"{' ' + CLUB if o.club else ''}{' ≈' if not p.exact else ''} – {fmt_kc(p.total)}{extra}")
    if trip.round_trip and len(route.legs) > len(trip.stops):
        d, t = route.legs[-1]
        console.print(f"  [bold]⌂ zpět domů[/] [dim]({fmt_km(d)}, {fmt_min(t)})[/]")
    approx = "≈ " if route.estimated else ""
    console.print(f"[bold green]Po trase: {fmt_kc(plan.total)}[/] · {approx}{fmt_km(route.distance_m)} · "
                  f"{approx}{fmt_min(route.duration_s)} {MODE_VERB.get(trip.mode, '')}")
    if plan.extra > 0.005:
        console.print(f"[dim]Spojením do {len(trip.stops)} obchodů zaplatíš o {fmt_kc(plan.extra)} víc, "
                      f"než kdybys obešel všechny nejlevnější (hranice {fmt_kc(trip.surcharge)} za obchod).[/]")
    if trip.missing_chains:
        console.print("[yellow]Nejlevnější nabídka je v obchodě, který není v okruhu: "
                      + ", ".join(trip.missing_chains) + "[/]")
    if plan.not_nearby:
        console.print("[yellow]V okruhu není v akci: " + ", ".join(x["item"] for x in plan.not_nearby) + "[/]")
    if route.estimated:
        console.print("[dim]Trasa po ulicích nebyla k dispozici, vzdálenost je odhad.[/]")
    console.print(f"Mapa: [link={map_path.as_uri()}]{map_path}[/link]")
