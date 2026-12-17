"""Deterministické párování nabídek na ingredience a výpočet ceny za potřebné množství (bez LLM)."""
from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

from . import DATA_DIR
from .sources.base import Offer

_UNIT_BASE = {"g": ("g", 1), "kg": ("g", 1000), "ml": ("ml", 1), "l": ("ml", 1000),
              "ks": ("ks", 1), "bal": ("ks", 1)}


def normalize(text: str) -> str:
    s = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9%]+", " ", s).strip()


_FLAVOUR_WORDS = {"s", "se", "z", "ze", "a", "prichuti", "prichut", "with", "aroma", "prichutou"}


def _stem(token: str) -> str:
    # Hrubé "kmenování" pro češtinu: smetana -> smeta (sedí na smetany, smetanový...).
    return token if len(token) <= 4 else token[: max(4, len(token) - 2)]


@lru_cache(maxsize=1)
def global_excludes() -> dict[str, list[str]]:
    path = DATA_DIR / "excludes.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def matches(product: str, search: str, exclude: list[str] | None = None) -> bool:
    """Každé slovo hledaného výrazu musí začínat některé slovo produktu; žádné vyloučené slovo nesmí být obsaženo."""
    prod = normalize(product)
    tokens = prod.split()
    for term in normalize(search).split():
        stem = _stem(term)
        # Jen tvar téhož slova (smetana/smetany), ne odvozenina (česnek -> česneková pomazánka).
        hits = [i for i, t in enumerate(tokens) if t.startswith(stem) and len(t) <= len(term) + 2]
        # "paštika s brusinkami", "jogurt s citronem" = jiný výrobek s příchutí
        if not hits or all(_FLAVOUR_WORDS & set(tokens[max(0, i - 2):i]) for i in hits):
            return False
    excl = list(exclude or [])
    search_n = normalize(search)
    for key, words in global_excludes().items():
        if normalize(key) in search_n:
            excl += words
    return not any(normalize(x) in prod for x in excl if normalize(x) not in search_n)


def to_base(qty: float, unit: str) -> tuple[float, str]:
    base, factor = _UNIT_BASE.get((unit or "ks").lower(), ("ks", 1))
    return qty * factor, base


@dataclass
class Priced:
    offer: Offer
    packs: int
    total: float
    exact: bool  # False = balení/jednotku nešlo porovnat, počítá se 1 balení


def price_for(offer: Offer, qty: float, unit: str) -> Priced:
    need, base = to_base(qty, unit)
    have = offer.unit
    if offer.by_weight and base in ("g", "ml"):
        # vážené zboží: platí se jen potřebné množství (cena je za kg)
        return Priced(offer, 1, round(offer.price * need / 1000, 2), True)
    # g a ml bereme pro potraviny jako zaměnitelné (smetana 200 g vs 200 ml).
    compatible = have == base or {have, base} == {"g", "ml"}
    if offer.amount and compatible:
        packs = max(1, math.ceil(need / offer.amount - 1e-9))
        exact = True
    else:
        packs, exact = 1, False
    return Priced(offer, packs, round(packs * offer.price, 2), exact)
