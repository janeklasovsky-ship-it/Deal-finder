"""Nákupní trasa: poloha → pobočky v okolí → poskládání nákupu do co nejméně obchodů → pořadí zastávek.

Síťové služby (všechny zdarma, bez klíče, nad daty OpenStreetMap):
  - Nominatim: adresa → souřadnice
  - Overpass:  supermarkety v okruhu
  - OSRM (routing.openstreetmap.de): trasa po ulicích; když neodpoví, počítá se vzdušnou čarou
Odpovědi se cachují v data/cache/geo/. Výpočet samotný je čistý Python (bez LLM).
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .matching import Priced, normalize, to_base
from .optimize import ItemResult

# Služby OSM chtějí identifikovatelného klienta; nic osobního se do hlavičky nedává.
USER_AGENT = "deal-finder/0.1 (osobni nakupni pomocnik)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
# Hlavní server Overpass bývá přetížený, proto záložní instance (stejná data OSM).
OVERPASS = ["https://overpass-api.de/api/interpreter",
            "https://overpass.private.coffee/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter"]
OVERPASS_TIMEOUT_S = 20
# (čekání, servery): nejdřív všechny, pak ještě jednou hlavní – při „at capacity“ za chvíli obvykle odpoví
OVERPASS_ROUNDS = ((0, OVERPASS), (4, OVERPASS[:1]))
OSRM = "https://routing.openstreetmap.de/routed-{profile}/route/v1/driving/{coords}"
PROFILES = {"pesky": "foot", "kolo": "bike", "auto": "car"}
SPEED_KMH = {"pesky": 4.5, "kolo": 14, "auto": 30}   # odhad, když OSRM neodpoví
DETOUR = 1.3                                            # vzdušná čára → ulice
MAX_CHAINS = 14                                         # 2^14 kombinací obchodů je pořád okamžik


class RouteError(Exception):
    """Chyba, kterou má smysl ukázat uživateli (adresa nenalezena, služba nedostupná…)."""


# --- geometrie ---------------------------------------------------------------------------

def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


# --- HTTP s cache ------------------------------------------------------------------------

class GeoClient:
    def __init__(self, cache_dir: Path, timeout: float = 30):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._client = httpx.Client(headers={"User-Agent": USER_AGENT, "Accept-Language": "cs"},
                                    timeout=timeout, follow_redirects=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._client.close()

    def _path(self, url: str, params: dict) -> Path:
        key = url + "?" + json.dumps(params, sort_keys=True, ensure_ascii=False)
        return self.cache_dir / (hashlib.sha1(key.encode()).hexdigest() + ".json")

    def cached(self, url: str, params: dict, ttl_hours: float) -> bool:
        path = self._path(url, params)
        return path.exists() and time.time() - path.stat().st_mtime < ttl_hours * 3600

    def get_json(self, url: str, params: dict, ttl_hours: float, timeout: float | None = None):
        path = self._path(url, params)
        if self.cached(url, params, ttl_hours):
            return json.loads(path.read_text(encoding="utf-8"))
        resp = self._client.get(url, params=params, **({"timeout": timeout} if timeout else {}))
        resp.raise_for_status()
        data = resp.json()
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data


# --- 1. poloha ---------------------------------------------------------------------------

_LATLON_RE = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[,; ]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


@dataclass
class Place:
    lat: float
    lon: float
    label: str

    @property
    def pos(self) -> tuple[float, float]:
        return self.lat, self.lon


def pick_geocode(results: list[dict], query: str) -> dict | None:
    """Nominatim u „Brno, Masarykova 10“ rád vrátí Masarykovu 10 v Hrušovanech u Brna.
    Přednost má výsledek, jehož obec je v dotazu, pak ten s víc shodnými slovy, pak důležitější."""
    words = set(normalize(query).split())

    def score(r: dict):
        addr = r.get("address", {})
        town = next((addr[k] for k in ("city", "town", "village", "municipality") if k in addr), "")
        town_hit = bool(town) and set(normalize(town).split()) <= words
        hits = len(words & set(normalize(r.get("display_name", "")).split()))
        return town_hit, hits, float(r.get("importance") or 0)

    return max(results, key=score) if results else None


def geocode(geo: GeoClient, query: str) -> Place:
    m = _LATLON_RE.match(query)
    if m:
        return Place(float(m.group(1)), float(m.group(2)), query.strip())
    params = {"q": query, "format": "jsonv2", "limit": 8, "countrycodes": "cz,sk", "addressdetails": 1}
    try:
        best = pick_geocode(geo.get_json(NOMINATIM, params, ttl_hours=24 * 30), query)
    except httpx.HTTPError as e:
        raise RouteError(f"Adresu se nepodařilo dohledat (Nominatim: {e})") from e
    if not best:
        raise RouteError(f"Adresu „{query}“ jsem nenašel. Zkus ji napsat přesněji, třeba „Masarykova 10, Brno“.")
    parts = [x.strip() for x in best.get("display_name", query).split(",")]
    return Place(float(best["lat"]), float(best["lon"]), ", ".join(dict.fromkeys(parts[:4])))


# --- 2. pobočky --------------------------------------------------------------------------

def chain_key(name: str) -> str:
    """'Penny Market' → 'penny', 'Albert hypermarket' → 'albert', 'FLOP TOP' → 'flop'."""
    words = normalize(name).split()
    return words[0] if words else ""


@dataclass
class Branch:
    chain: str          # klíč řetězce (lidl, albert…)
    name: str           # jak se pobočka jmenuje v OSM
    lat: float
    lon: float
    address: str
    dist_m: float       # vzdušnou čarou od startu

    @property
    def pos(self) -> tuple[float, float]:
        return self.lat, self.lon


def overpass_query(start: Place, radius_m: int) -> str:
    # Přesné shody shop=… jdou přes index, regulární výraz nad 'shop' je na serveru mnohem pomalejší.
    around = f"(around:{radius_m},{start.lat:.5f},{start.lon:.5f})"
    parts = "".join(f'nwr["shop"="{t}"]{around};' for t in ("supermarket", "convenience", "discount"))
    return f"[out:json][timeout:25];({parts});out center tags;"


def parse_branches(data: dict, start: Place, chains: set[str]) -> dict[str, Branch]:
    """Pro každý hledaný řetězec nejbližší pobočka z odpovědi Overpass."""
    nearest: dict[str, Branch] = {}
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        lat = el.get("lat") or el.get("center", {}).get("lat")
        lon = el.get("lon") or el.get("center", {}).get("lon")
        if lat is None or lon is None:
            continue
        keys = {chain_key(tags.get(k, "")) for k in ("brand", "name", "operator")} & chains
        if not keys:
            continue
        street = " ".join(x for x in (tags.get("addr:street") or tags.get("addr:place"),
                                      tags.get("addr:housenumber")) if x)
        d = haversine_m(start.pos, (lat, lon))
        for k in keys:
            if k not in nearest or d < nearest[k].dist_m:
                nearest[k] = Branch(k, tags.get("name") or tags.get("brand") or k, lat, lon, street, d)
    return nearest


def _overpass(geo: GeoClient, start: Place, chains: set[str], radius_m: int, errors: list[str]):
    params = {"data": overpass_query(start, radius_m)}
    for wait, urls in OVERPASS_ROUNDS:
        time.sleep(wait)
        for url in urls:
            host = url.split("/")[2]
            try:
                data = geo.get_json(url, params, ttl_hours=24 * 7, timeout=OVERPASS_TIMEOUT_S)
                if "elements" in data:
                    return parse_branches(data, start, chains)
                errors.append(f"{host}: bez dat")
            except httpx.HTTPStatusError as e:
                errors.append(f"{host}: HTTP {e.response.status_code}")
            except (httpx.HTTPError, ValueError) as e:
                errors.append(f"{host}: {type(e).__name__}")
    return None


def _nominatim_branches(geo: GeoClient, start: Place, names: dict[str, set[str]], radius_m: int,
                        errors: list[str]) -> dict[str, Branch] | None:
    """Záloha za Overpass: hledání „Lidl“ apod. v obdélníku kolem startu (1 dotaz na řetězec, 1/s)."""
    dlat = radius_m / 111_320
    dlon = radius_m / (111_320 * math.cos(math.radians(start.lat)))
    box = f"{start.lon - dlon:.5f},{start.lat + dlat:.5f},{start.lon + dlon:.5f},{start.lat - dlat:.5f}"
    out: dict[str, Branch] = {}
    ok = False
    for k, shop_names in sorted(names.items()):
        for q in sorted(shop_names, key=len) + [k]:
            params = {"q": q, "format": "jsonv2", "limit": 15, "bounded": 1, "viewbox": box,
                      "addressdetails": 1, "countrycodes": "cz,sk"}
            try:
                fresh = not geo.cached(NOMINATIM, params, 24 * 7)
                results = geo.get_json(NOMINATIM, params, ttl_hours=24 * 7)
                ok = True
                if fresh:
                    time.sleep(1.0)   # pravidla Nominatimu: max. 1 dotaz za sekundu
            except (httpx.HTTPError, ValueError) as e:
                errors.append(f"nominatim: {type(e).__name__}")
                continue
            for r in results:
                if r.get("category") != "shop" or chain_key(r.get("name", "")) != k:
                    continue
                lat, lon = float(r["lat"]), float(r["lon"])
                d = haversine_m(start.pos, (lat, lon))
                if d > radius_m:
                    continue
                a = r.get("address", {})
                addr = " ".join(x for x in (a.get("road"), a.get("house_number")) if x)
                if k not in out or d < out[k].dist_m:
                    out[k] = Branch(k, r.get("name") or q, lat, lon, addr, d)
            if k in out:
                break
    return out if ok else None


def find_branches(geo: GeoClient, start: Place, names: dict[str, set[str]], radius_m: int) -> dict[str, Branch]:
    """names: klíč řetězce → názvy obchodů z akcí (např. 'penny' → {'Penny Market'})."""
    errors: list[str] = []
    found = _overpass(geo, start, set(names), radius_m, errors)
    if found is None:
        found = _nominatim_branches(geo, start, names, radius_m, errors)
    if found is None:
        raise RouteError("Pobočky se nepodařilo načíst, mapové služby teď neodpovídají. Zkus to za chvíli. "
                         f"[dim]({'; '.join(dict.fromkeys(errors))})[/]")
    return found


# --- 3. poskládání nákupu ----------------------------------------------------------------

@dataclass
class Assignment:
    ingredient: dict
    priced: Priced
    cheapest_nearby: Priced    # nejlevnější nabídka v okolí, kdyby se šlo do všech obchodů


@dataclass
class ShopPlan:
    chains: list[str]
    items: list[Assignment]
    not_nearby: list[dict]     # ingredience v akci, ale ne v žádném obchodě poblíž
    not_on_sale: list[dict]    # ingredience bez akce vůbec

    @property
    def total(self) -> float:
        return round(sum(a.priced.total for a in self.items), 2)

    @property
    def extra(self) -> float:
        """Kolik stojí navíc, že se nejde do všech obchodů s nejlevnější nabídkou."""
        return round(sum(a.priced.total - a.cheapest_nearby.total for a in self.items), 2)


def plan_shops(results: list[ItemResult], nearby: set[str], surcharge: float,
               dist_m: dict[str, float] | None = None) -> ShopPlan:
    """Vybere sadu obchodů s nejnižší cenou nákupu + `surcharge` Kč za každý obchod.

    Každá ingredience se pak koupí v nejlevnějším obchodě z vybrané sady. Při shodě vyhraje
    menší počet obchodů a pak kratší vzdálenost. Obchody, které nejsou nejlevnější pro žádnou
    položku, se nezkoušejí – nikdy by nepomohly.
    """
    dist_m = dist_m or {}
    per_item: list[tuple[dict, dict[str, Priced]]] = []
    not_nearby, not_on_sale = [], []
    for r in results:
        cands = r.candidates or ([r.best] if r.best else [])
        if not cands:
            not_on_sale.append(r.ingredient)
            continue
        # stejně jako hlavní výběr: u g/ml mají přednost nabídky se známou velikostí balení,
        # jinak by „1 balení neznámé velikosti“ vždycky vyšlo nejlevněji
        if to_base(1, r.ingredient.get("unit") or "ks")[1] in ("g", "ml") and any(p.exact for p in cands):
            cands = [p for p in cands if p.exact]
        by_chain: dict[str, Priced] = {}
        for p in cands:
            k = chain_key(p.offer.shop)
            if k in nearby and (k not in by_chain or p.total < by_chain[k].total):
                by_chain[k] = p
        if by_chain:
            per_item.append((r.ingredient, by_chain))
        else:
            not_nearby.append(r.ingredient)

    if not per_item:
        return ShopPlan([], [], not_nearby, not_on_sale)

    # kandidáti: řetězce, které jsou někde nejlevnější nebo do 'surcharge' od nejlevnějšího
    useful: dict[str, float] = {}
    for _, by_chain in per_item:
        low = min(p.total for p in by_chain.values())
        for k, p in by_chain.items():
            if p.total - low <= surcharge + 1e-9:
                useful[k] = useful.get(k, 0) + (low - p.total)
    chains = sorted(useful, key=lambda k: (-useful[k], dist_m.get(k, 0)))[:MAX_CHAINS]
    # aby šlo pokrýt každou položku, přidej i nejlevnější řetězec u položek, které by jinak vypadly
    for _, by_chain in per_item:
        if not set(by_chain) & set(chains):
            chains.append(min(by_chain, key=lambda k: by_chain[k].total))

    floor = sum(min(p.total for p in by_chain.values()) for _, by_chain in per_item)
    best_key, best_set = None, None
    for n in range(1, len(chains) + 1):
        for combo in itertools.combinations(chains, n):
            s = set(combo)
            cost = 0.0
            for _, by_chain in per_item:
                opts = [p.total for k, p in by_chain.items() if k in s]
                if not opts:
                    break
                cost += min(opts)
            else:
                key = (round(cost + surcharge * n, 2), n, sum(dist_m.get(k, 0) for k in s))
                if best_key is None or key < best_key:
                    best_key, best_set = key, s
        if best_key is not None and best_key[0] <= floor + surcharge * (n + 1):
            break  # větší sada obchodů už nemůže vyjít levněji

    items = []
    for ing, by_chain in per_item:
        k = min((k for k in by_chain if k in best_set), key=lambda k: by_chain[k].total)
        items.append(Assignment(ing, by_chain[k], min(by_chain.values(), key=lambda p: p.total)))
    used = sorted({chain_key(a.priced.offer.shop) for a in items})
    return ShopPlan(used, items, not_nearby, not_on_sale)


# --- 4. pořadí a trasa -------------------------------------------------------------------

def order_stops(start: tuple[float, float], stops: list[Branch], round_trip: bool) -> list[Branch]:
    """Nejkratší pořadí (vzdušnou čarou). Obchodů je pár, takže se zkusí všechna pořadí."""
    if len(stops) <= 1:
        return list(stops)
    if len(stops) > 8:   # 8! = 40 320; víc by bylo pomalé – pak stačí „vždy k nejbližšímu“
        left, out, here = list(stops), [], start
        while left:
            nxt = min(left, key=lambda b: haversine_m(here, b.pos))
            out.append(nxt)
            left.remove(nxt)
            here = nxt.pos
        return out

    def length(seq) -> float:
        pts = [start, *(b.pos for b in seq)] + ([start] if round_trip else [])
        return sum(haversine_m(a, b) for a, b in zip(pts, pts[1:]))

    return list(min(itertools.permutations(stops), key=length))


@dataclass
class Route:
    points: list[tuple[float, float]]      # body trasy pro mapu (lat, lon)
    legs: list[tuple[float, float]]        # (metry, sekundy) pro každý úsek
    estimated: bool = False                # True = vzdušnou čarou, OSRM neodpověděl

    @property
    def distance_m(self) -> float:
        return sum(d for d, _ in self.legs)

    @property
    def duration_s(self) -> float:
        return sum(t for _, t in self.legs)


def straight_route(waypoints: list[tuple[float, float]], mode: str) -> Route:
    speed = SPEED_KMH.get(mode, 4.5) / 3.6
    legs = []
    for a, b in zip(waypoints, waypoints[1:]):
        d = haversine_m(a, b) * DETOUR
        legs.append((d, d / speed))
    return Route(list(waypoints), legs, estimated=True)


def street_route(geo: GeoClient, waypoints: list[tuple[float, float]], mode: str) -> Route:
    if len(waypoints) < 2:
        return Route(list(waypoints), [])
    coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in waypoints)
    url = OSRM.format(profile=PROFILES.get(mode, "foot"), coords=coords)
    try:
        data = geo.get_json(url, {"overview": "full", "geometries": "geojson"}, ttl_hours=24 * 7)
        r = data["routes"][0]
        pts = [(lat, lon) for lon, lat in r["geometry"]["coordinates"]]
        return Route(pts, [(leg["distance"], leg["duration"]) for leg in r["legs"]])
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        return straight_route(waypoints, mode)


# --- vše dohromady -----------------------------------------------------------------------

@dataclass
class Stop:
    branch: Branch
    items: list[Assignment] = field(default_factory=list)

    @property
    def total(self) -> float:
        return round(sum(a.priced.total for a in self.items), 2)


@dataclass
class TripPlan:
    start: Place
    mode: str
    radius_m: int
    round_trip: bool
    surcharge: float
    stops: list[Stop]
    plan: ShopPlan
    route: Route
    missing_chains: list[str]      # obchody s nejlevnější nabídkou, které v okruhu nejsou


def plan_trip(results: list[ItemResult], where: str, cfg: dict, cache_dir: Path) -> TripPlan:
    mode = cfg.get("doprava", "pesky")
    radius_m = int(float(cfg.get("okruh_km", 3)) * 1000)
    surcharge = float(cfg.get("priplatek_za_obchod", 20))
    round_trip = bool(cfg.get("navrat_domu", True))

    wanted: dict[str, set[str]] = {}
    for r in results:
        for p in r.candidates or ([r.best] if r.best else []):
            if chain_key(p.offer.shop):
                wanted.setdefault(chain_key(p.offer.shop), set()).add(p.offer.shop)
    with GeoClient(cache_dir) as geo:
        start = geocode(geo, where)
        branches = find_branches(geo, start, wanted, radius_m) if wanted else {}
        plan = plan_shops(results, set(branches), surcharge, {k: b.dist_m for k, b in branches.items()})
        stops = {k: Stop(branches[k]) for k in plan.chains}
        for a in plan.items:
            stops[chain_key(a.priced.offer.shop)].items.append(a)
        ordered = order_stops(start.pos, [s.branch for s in stops.values()], round_trip)
        waypoints = [start.pos, *(b.pos for b in ordered)] + ([start.pos] if round_trip and ordered else [])
        route = street_route(geo, waypoints, mode)

    best_shops = {chain_key(r.best.offer.shop): r.best.offer.shop for r in results if r.best}
    return TripPlan(start, mode, radius_m, round_trip, surcharge,
                    [stops[b.chain] for b in ordered], plan, route,
                    sorted(v for k, v in best_shops.items() if k not in branches))
