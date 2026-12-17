"""Stažení nabídek pro ingredience a výběr nejlevnější nabídky pro každou položku zvlášť."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from .matching import Priced, matches, normalize, price_for, to_base
from .sources import SOURCES
from .sources.base import Offer


MIN_PRICE = 3.0


@dataclass
class ItemResult:
    ingredient: dict
    best: Priced | None
    alternatives: list[Priced] = field(default_factory=list)
    candidates: list[Priced] = field(default_factory=list)  # všechny vyhovující nabídky (pro trasu)


async def fetch_offers(fetcher, terms: list[str], sources: list[str], warn) -> dict[str, list[Offer]]:
    """Pro každý hledaný výraz stáhne nabídky ze všech zdrojů souběžně. Výpadek zdroje = varování, ne pád."""

    async def one(src_name: str, term: str) -> list[Offer]:
        try:
            return await SOURCES[src_name].search(fetcher, term)
        except Exception as exc:  # noqa: BLE001 – zdroj může kdykoli změnit HTML nebo nás zablokovat
            warn(f"{src_name}: '{term}' selhalo ({type(exc).__name__}: {exc})")
            return []

    unique = list(dict.fromkeys(terms))
    jobs = [(t, s) for t in unique for s in sources]
    results = await asyncio.gather(*(one(s, t) for t, s in jobs))
    out: dict[str, list[Offer]] = {t: [] for t in unique}
    for (t, _), offers in zip(jobs, results):
        out[t].extend(offers)
    return out


def _dedupe(priced: list[Priced]) -> list[Priced]:
    """Stejná akce z více webů: nechá první (zdroje jsou seřazené podle priority)."""
    seen, out = set(), []
    for p in priced:
        o = p.offer
        key = (normalize(o.shop).split(" ")[0], round(o.price, 2), o.amount, o.club)
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return out


def choose(
    ingredients: list[dict],
    offers_by_term: dict[str, list[Offer]],
    *,
    allow_club: bool = True,
    exclude_shops: list[str] = (),
    n_alternatives: int = 2,
) -> list[ItemResult]:
    excluded = {normalize(s) for s in exclude_shops}
    results = []
    for ing in ingredients:
        term = ing.get("search") or ing["item"]
        cands = []
        for o in offers_by_term.get(term, []):
            if normalize(o.shop) in excluded or (o.club and not allow_club):
                continue
            if o.price < MIN_PRICE:
                continue  # "1,99 Kč" bývá cena za 100 g vytržená z letáku, ne cena balení
            if not matches(o.product, term, ing.get("exclude")):
                continue
            cands.append(price_for(o, ing.get("qty") or 1, ing.get("unit") or "ks"))
        # Řazení: u vážených ingrediencí (g/ml) nejdřív nabídky se známou velikostí balení –
        # jinak by 200ml smetana "neznámé velikosti" porazila dvě balení, která opravdu stačí.
        weighed = to_base(1, ing.get("unit") or "ks")[1] in ("g", "ml")
        cands.sort(key=lambda p: (weighed and not p.exact, p.total, p.offer.price))
        cands = _dedupe(cands)
        results.append(ItemResult(ing, cands[0] if cands else None, cands[1 : 1 + n_alternatives], cands))
    return results
