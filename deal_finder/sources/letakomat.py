"""letakomat.cz – terciární zdroj. GET /hledat/?q=<dotaz>; bere jen položky s uvedenou cenou."""
from __future__ import annotations

from urllib.parse import quote_plus

from selectolax.lexbor import LexborHTMLParser

from .base import Offer, clean, parse_amount, parse_price, sold_by_weight

NAME = "letakomat"
BASE = "https://www.letakomat.cz"


def search_url(term: str) -> str:
    return f"{BASE}/hledat/?q={quote_plus(term)}"


def parse(html: str) -> list[Offer]:
    tree = LexborHTMLParser(html)
    offers, seen = [], set()
    for item in tree.css(".brochure-thumb"):
        price_el = item.css_first(".price")
        price_txt = clean(price_el.text()) if price_el else ""
        if "Kč" not in price_txt:
            continue  # "Cena v letáku" = bez ceny, nepoužitelné
        price = parse_price(price_txt)
        title = item.css_first("figcaption h3")
        shop = item.css_first(".shop-name")
        if not (price and title and shop):
            continue
        product = clean(title.text())
        dates = item.css_first(".valid-dates .hidden-sm")
        key = (shop.text(), product, price)
        if key in seen:
            continue  # stejná položka bývá ve více variantách letáku
        seen.add(key)
        link = item.css_first("a[href]")
        amount, unit = parse_amount(product)
        offers.append(
            Offer(
                source=NAME,
                shop=clean(shop.text()),
                product=product,
                price=price,
                amount=amount,
                unit=unit,
                valid=clean(dates.text()) if dates else "",
                url=BASE + link.attributes.get("href", "") if link else BASE,
                by_weight=sold_by_weight(product),
            )
        )
    return offers


async def search(fetcher, term: str) -> list[Offer]:
    return parse(await fetcher.get(search_url(term)))
