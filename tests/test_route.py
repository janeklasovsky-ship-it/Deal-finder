"""Nákupní trasa: poskládání do obchodů, pořadí zastávek, párování poboček a mapa (bez sítě)."""
from deal_finder.map_html import render
from deal_finder.matching import price_for
from deal_finder.optimize import ItemResult
from deal_finder.route import (Branch, Place, Route, ShopPlan, Stop, TripPlan, chain_key,
                               order_stops, parse_branches, pick_geocode, plan_shops,
                               straight_route)
from deal_finder.sources.base import Offer

START = Place(49.1950, 16.6080, "Start")


def item(name, *offers):
    """offers: (obchod, cena) – vrátí ItemResult s kandidáty seřazenými podle ceny."""
    priced = sorted((price_for(Offer("kupi", s, name, p, 1, "ks"), 1, "ks") for s, p in offers),
                    key=lambda p: p.total)
    return ItemResult({"item": name, "qty": 1, "unit": "ks"}, priced[0] if priced else None,
                      priced[1:3], priced)


def test_chain_key():
    assert chain_key("Penny Market") == "penny"
    assert chain_key("Albert hypermarket") == "albert"
    assert chain_key("FLOP TOP") == "flop"
    assert chain_key("Hruška") == "hruska"


def test_small_saving_merges_into_one_shop():
    res = [item("Máslo", ("Lidl", 40), ("Kaufland", 45)),
           item("Mléko", ("Kaufland", 20), ("Lidl", 22))]
    plan = plan_shops(res, {"lidl", "kaufland"}, surcharge=20)
    assert plan.chains == ["lidl"]               # Kaufland by ušetřil 2 Kč < 20 Kč
    assert plan.total == 62 and plan.extra == 2


def test_big_saving_adds_shop():
    res = [item("Hovězí", ("Lidl", 300), ("Kaufland", 220)),
           item("Mléko", ("Lidl", 20), ("Kaufland", 45))]
    plan = plan_shops(res, {"lidl", "kaufland"}, surcharge=20)
    assert plan.chains == ["kaufland", "lidl"]
    assert plan.total == 240 and plan.extra == 0


def test_cheapest_shop_not_nearby_falls_back():
    res = [item("Smetana", ("Globus", 15), ("Billa", 19)),
           item("Šafrán", ("Globus", 99)),
           item("Citron")]
    plan = plan_shops(res, {"billa"}, surcharge=20)
    assert plan.chains == ["billa"] and plan.total == 19
    assert [x["item"] for x in plan.not_nearby] == ["Šafrán"]
    assert [x["item"] for x in plan.not_on_sale] == ["Citron"]


def test_order_stops_shortest_round_trip():
    a = Branch("a", "A", 49.1950, 16.6180, "", 0)   # východ
    b = Branch("b", "B", 49.1950, 16.6280, "", 0)   # dál na východ
    c = Branch("c", "C", 49.1950, 16.5980, "", 0)   # západ
    order = [s.chain for s in order_stops(START.pos, [b, c, a], round_trip=False)]
    assert order == ["c", "a", "b"]                 # nejdřív krátce na západ, pak jedním směrem
    assert len(order_stops(START.pos, [b, c, a], round_trip=True)) == 3


def test_parse_branches_nearest_per_chain():
    data = {"elements": [
        {"type": "node", "lat": 49.1960, "lon": 16.6080, "tags": {"name": "Lidl", "brand": "Lidl",
                                                                 "addr:street": "Cejl", "addr:housenumber": "5"}},
        {"type": "node", "lat": 49.2100, "lon": 16.6080, "tags": {"name": "Lidl", "brand": "Lidl"}},
        {"type": "way", "center": {"lat": 49.1900, "lon": 16.6100}, "tags": {"name": "Penny"}},
        {"type": "node", "lat": 49.1951, "lon": 16.6081, "tags": {"name": "Večerka"}},
    ]}
    br = parse_branches(data, START, {"lidl", "penny", "kaufland"})
    assert set(br) == {"lidl", "penny"}
    assert br["lidl"].address == "Cejl 5" and br["lidl"].dist_m < 200


def test_pick_geocode_prefers_town_from_query():
    results = [
        {"display_name": "10, Masarykova, Hrušovany u Brna, okres Brno-venkov", "importance": 0.0001,
         "address": {"village": "Hrušovany u Brna"}, "lat": "49.03", "lon": "16.59"},
        {"display_name": "Masarykova, Brno-střed, Brno, okres Brno-město", "importance": 0.05,
         "address": {"city": "Brno"}, "lat": "49.19", "lon": "16.61"},
    ]
    assert pick_geocode(results, "Brno, Masarykova 10")["address"]["city"] == "Brno"


def test_straight_route_estimate():
    r = straight_route([START.pos, (49.2040, 16.6080), START.pos], "pesky")
    assert r.estimated and len(r.legs) == 2
    assert 2000 < r.distance_m < 3000                  # 2× 1 km × objížďka 1,3


def test_render_map_escapes_and_lists_stops():
    res = [item("Máslo <script>", ("Lidl", 40))]
    plan = plan_shops(res, {"lidl"}, 20)
    br = Branch("lidl", "Lidl", 49.1960, 16.6080, "Cejl 5", 110)
    stop = Stop(br, plan.items)
    trip = TripPlan(START, "pesky", 3000, True, 20, [stop], plan,
                    Route([START.pos, br.pos, START.pos], [(120, 90), (120, 90)]), [])
    page = render(trip, {"name": "Test", "portions": 4})
    assert "Máslo &lt;script&gt;" in page and "<script>alert" not in page
    assert 'data-i="1"' in page and "Zpět domů" in page and "40,00 Kč" in page


def test_known_pack_size_wins_over_estimate():
    exact = price_for(Offer("kupi", "Lidl", "Smetana 200 ml", 15.0, 200, "ml"), 400, "ml")      # 2× = 30
    guess = price_for(Offer("kupi", "Albert", "Smetana", 17.9, None, None), 400, "ml")         # ≈ 1× = 17,90
    res = [ItemResult({"item": "Smetana", "qty": 400, "unit": "ml"}, exact, [guess], [exact, guess])]
    plan = plan_shops(res, {"lidl", "albert"}, 20)
    assert plan.chains == ["lidl"] and plan.total == 30
