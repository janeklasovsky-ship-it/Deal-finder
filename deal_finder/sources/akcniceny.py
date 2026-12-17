"""akcniceny.cz – sekundární zdroj. Vyhledávání: GET /zbozi/<slug>/ se schema.org microdaty."""
from __future__ import annotations

import re
import unicodedata

from selectolax.lexbor import LexborHTMLParser

from .base import Offer, clean, parse_amount, parse_price, sold_by_weight

NAME = "akcniceny"
BASE = "https://www.akcniceny.cz"

# "cena s aplikací Můj Albert19,90 Kč", "Tesco Clubcard cena12,90 Kč", "Cena s Kaufland Card XTRA15,90 Kč"
_CLUB_PRICE_RE = re.compile(r"((?:cena s|clubcard cena)[^\d]*?)(\d+,\d{2})\s*Kč", re.IGNORECASE)
_VALID_RE = re.compile(r"Platí do:\s*([\d.]+)")
_URL_AMOUNT_RE = re.compile(r"-(\d+)-(\d+)-(kg|g|ml|l|ks)/")


def slugify(term: str) -> str:
    s = unicodedata.normalize("NFKD", term).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def search_url(term: str) -> str:
    return f"{BASE}/zbozi/{slugify(term)}/"


def parse(html: str) -> list[Offer]:
    if not html:
        return []
    tree = LexborHTMLParser(html)
    offers = []
    for prod in tree.css('[itemtype="http://schema.org/Product"]'):
        name_el = prod.css_first('[itemprop="name"]')
        product = clean(name_el.attributes.get("content") or "") if name_el else ""
        url_el = prod.css_first('[itemprop="url"]')
        url = BASE + (url_el.attributes.get("content") or "") if url_el else BASE
        amount, unit = parse_amount(product)
        if amount is None:  # gramáž bývá jen v URL: /akce/smetana-ke-slehani-31-200-00-g/
            m = _URL_AMOUNT_RE.search(url)
            if m:
                amount, unit = parse_amount(f"{m.group(1)},{m.group(2)} {m.group(3)}")
        for off in prod.css('[itemtype="http://schema.org/Offer"]'):
            price_el = off.css_first('[itemprop="price"]')
            seller = off.css_first('[itemprop="seller"] [itemprop="name"]')
            if not (price_el and seller):
                continue
            price = parse_price(price_el.attributes.get("content") or "")
            if not price:
                continue
            text = clean(off.text())
            valid_m = _VALID_RE.search(text)
            common = dict(
                source=NAME,
                shop=clean(seller.attributes.get("content") or ""),
                product=product,
                amount=amount,
                unit=unit,
                valid=f"do {valid_m.group(1)}" if valid_m else "",
                url=url,
                by_weight=sold_by_weight(product),
            )
            member_only = "členy klubu" in text.lower()
            offers.append(Offer(price=price, club=member_only,
                                note="cena pro členy klubu" if member_only else "", **common))
            club = _CLUB_PRICE_RE.search(text)
            if club:
                club_price = parse_price(club.group(2))
                if club_price and club_price < price:
                    offers.append(Offer(price=club_price, club=True, note=clean(club.group(1)), **common))
    return offers


async def search(fetcher, term: str) -> list[Offer]:
    return parse(await fetcher.get(search_url(term)))
