"""kupi.cz – primární zdroj. Vyhledávání: GET /hledej?f=<dotaz> (server-rendered HTML)."""
from __future__ import annotations

from urllib.parse import quote_plus

from selectolax.lexbor import LexborHTMLParser

from .base import Offer, clean, parse_amount

NAME = "kupi"
BASE = "https://www.kupi.cz"
CLUB_WORDS = ("aplikac", "věrnostn", "kupon", "člen", "card", "clubcard")


def search_url(term: str) -> str:
    return f"{BASE}/hledej?f={quote_plus(term)}"


def _text(node, selector: str) -> str:
    el = node.css_first(selector)
    return clean(el.text()) if el else ""


def parse(html: str) -> list[Offer]:
    tree = LexborHTMLParser(html)
    names = {}
    for wrap in tree.css(".product--wrap"):
        el = wrap.css_first(".product_name h2 strong")
        if el:
            names[wrap.attributes.get("data-product")] = clean(el.text())

    offers, seen = [], set()
    for row in tree.css(".discount_row"):
        disc_id = row.attributes.get("data-discount")
        if disc_id in seen:
            continue  # stejná akce je na stránce v bloku "Doporučené" i u produktu
        seen.add(disc_id)

        btn = row.css_first(".btn_list_add")
        product = (btn.attributes.get("data-product") if btn else None) or names.get(
            row.attributes.get("data-product"), ""
        )
        try:
            price = float(btn.attributes.get("data-price")) if btn else None
        except (TypeError, ValueError):
            price = None
        if not product or not price:
            continue

        amount, unit = parse_amount(_text(row, ".discount_amount"))
        club_txt = _text(row, ".discounts_club")
        note = _text(row, ".discount_note")
        club = bool(club_txt) or any(w in note.lower() for w in CLUB_WORDS)
        link = row.css_first(".discounts_shop_name a")
        slug = link.attributes.get("data-product") if link else None

        offers.append(
            Offer(
                source=NAME,
                shop=_text(row, ".discounts_shop_name"),
                product=product,
                price=price,
                amount=amount,
                unit=unit,
                valid=_text(row, ".discounts_validity"),
                club=club,
                note="; ".join(x for x in (club_txt, note) if x),
                url=f"{BASE}/sleva/{slug}" if slug else search_url(product),
            )
        )
    return offers


async def search(fetcher, term: str) -> list[Offer]:
    return parse(await fetcher.get(search_url(term)))
