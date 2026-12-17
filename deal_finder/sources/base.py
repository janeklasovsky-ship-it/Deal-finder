"""Společný model nabídky, parsování množství a HTTP klient s cache a rate-limitem."""
from __future__ import annotations

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


@dataclass
class Offer:
    source: str            # kupi | akcniceny | letakomat
    shop: str
    product: str
    price: float           # Kč za balení
    amount: float | None   # velikost balení v základní jednotce
    unit: str | None       # g | ml | ks
    valid: str = ""        # platnost tak, jak ji uvádí web
    club: bool = False     # jen s věrnostní kartou / aplikací / kuponem
    note: str = ""
    url: str = ""
    by_weight: bool = False  # cena je za 1 kg vážené zboží


_AMOUNT_RE = re.compile(
    r"(?:(\d+)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l|ks)\b", re.IGNORECASE
)
_TO_BASE = {"kg": ("g", 1000), "g": ("g", 1), "l": ("ml", 1000), "ml": ("ml", 1), "ks": ("ks", 1)}


# Jednotkové ceny v názvech ("1 kg = 99,60 Kč", "cena za 100 g") nejsou velikost balení.
_UNIT_PRICE_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:kg|g|ml|l)\s*=\s*[\d\s.,]+\s*Kč|cena\s+za\s+\d+\s*(?:kg|g|ml|l)", re.IGNORECASE
)
_BY_WEIGHT_RE = re.compile(r"cena\s+za\s+1\s*kg|/\s*kg\b|za\s+kg\b", re.IGNORECASE)


def sold_by_weight(text: str) -> bool:
    """'Hovězí zadní, cena za 1 kg' – cena je za kg, koupí se jen potřebné množství."""
    return bool(_BY_WEIGHT_RE.search(text or ""))


def parse_amount(text: str) -> tuple[float | None, str | None]:
    """'Máslo 250 g' -> (250, 'g'); '4 x 100 g' -> (400, 'g'); '1,5 l' -> (1500, 'ml')."""
    m = _AMOUNT_RE.search(_UNIT_PRICE_RE.sub(" ", text or ""))
    if not m:
        return None, None
    count = int(m.group(1)) if m.group(1) else 1
    value = float(m.group(2).replace(",", "."))
    unit, factor = _TO_BASE[m.group(3).lower()]
    return value * factor * count, unit


def parse_price(text: str) -> float | None:
    m = re.search(r"(\d[\d\s]*(?:[.,]\d+)?)", (text or "").replace("\xa0", " "))
    if not m:
        return None
    try:
        return float(m.group(1).replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def clean(text: str) -> str:
    return " ".join((text or "").replace("\xa0", " ").split())


class Fetcher:
    """Async HTTP GET s diskovou cache (TTL) a min. odstupem dotazů na stejný host."""

    def __init__(self, cache_dir: Path, ttl_hours: float = 6, delay: float = 1.0, timeout: float = 20):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl_hours * 3600
        self.delay = delay
        self._locks: dict[str, asyncio.Lock] = {}
        self._last: dict[str, float] = {}
        self._client = httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "cs-CZ,cs;q=0.9"},
            follow_redirects=True,
            timeout=timeout,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self._client.aclose()

    def _cache_path(self, url: str) -> Path:
        return self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".html")

    async def get(self, url: str) -> str:
        path = self._cache_path(url)
        if path.exists() and time.time() - path.stat().st_mtime < self.ttl:
            return path.read_text(encoding="utf-8")
        host = urlsplit(url).netloc
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            wait = self.delay - (time.monotonic() - self._last.get(host, 0))
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                resp = await self._client.get(url)
            finally:
                self._last[host] = time.monotonic()
        if resp.status_code == 404:
            return ""  # žádné výsledky (např. akcniceny bez dané kategorie)
        resp.raise_for_status()
        path.write_text(resp.text, encoding="utf-8")
        return resp.text
