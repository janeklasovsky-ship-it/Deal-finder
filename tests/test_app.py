import json
from pathlib import Path

import pytest

from deal_finder import recipes
from deal_finder.matching import matches, price_for
from deal_finder.optimize import choose
from deal_finder.sources import akcniceny, kupi, letakomat
from deal_finder.sources.base import Offer, parse_amount, sold_by_weight

FIX = Path(__file__).parent / "fixtures"


def read(name):
    return (FIX / name).read_text(encoding="utf-8")


# --- parsery nad uloženými stránkami -------------------------------------------------

def test_kupi_parser():
    offers = kupi.parse(read("kupi_smetana.html"))
    assert len(offers) >= 30
    o = offers[0]
    assert o.shop == "Albert supermarket" and o.price == 19.9 and (o.amount, o.unit) == (200, "g")
    assert o.club and "aplikac" in o.note
    assert len({(x.shop, x.product, x.price, x.valid) for x in offers}) == len(offers)  # bez duplicit


def test_akcniceny_parser_club_price_and_url_amount():
    offers = akcniceny.parse(read("akcniceny_smetana.html"))
    kaufland = [o for o in offers if o.shop == "Kaufland" and "Olma" in o.product]
    assert {(o.price, o.club) for o in kaufland} == {(17.9, False), (15.9, True)}
    kunin = next(o for o in offers if o.product.startswith("Kunín Smetana ke šlehání"))
    assert (kunin.amount, kunin.unit) == (200, "g")  # gramáž jen v URL


def test_letakomat_parser_skips_unpriced():
    offers = letakomat.parse(read("letakomat_smetana.html"))
    assert offers and all(o.price > 0 for o in offers)
    assert any(o.shop == "Lidl" and o.price == 24.9 and o.amount == 400 for o in offers)


# --- množství a ceny -----------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("Máslo 250 g", (250, "g")),
    ("Jogurt 4 x 100 g", (400, "g")),
    ("Mléko 1,5 l", (1500, "ml")),
    ("MILKPÓL Máslo, 250 g, max. 12 ks na nákup, 1 kg = 99,60 Kč", (250, "g")),
    ("Knedlík, 600 g, 1 kg = 38,17 Kč", (600, "g")),
    ("Citrony", (None, None)),
])
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


def test_price_for_packs_and_weight():
    smetana = Offer("kupi", "Lidl", "Smetana ke šlehání", 20.0, 200, "ml")
    assert price_for(smetana, 400, "ml").packs == 2
    assert price_for(smetana, 401, "g").packs == 3          # g ~ ml
    hovezi = Offer("letakomat", "Kaufland", "Hovězí zadní, cena za 1 kg", 290.0, None, None, by_weight=True)
    assert sold_by_weight(hovezi.product)
    assert price_for(hovezi, 800, "g").total == 232.0


# --- párování ------------------------------------------------------------------------

@pytest.mark.parametrize("product,search,ok", [
    ("Smetana ke šlehání Mlékárna Kunín 31%", "smetana ke šlehání", True),
    ("Smetana zakysaná Olma 16%", "smetana ke šlehání", False),
    ("Bohemilk máslo, 250 g", "smetana ke šlehání", False),
    ("Smetana zakysaná Olma 16%", "zakysaná smetana", True),
    ("K-Jarmark Paštika s brusinkami", "brusinky", False),
    ("Brusinky Albert Excellent", "brusinky", True),
    ("Staročech polotmavý, citron", "citron", False),
    ("Kuřecí prsní řízky", "kuřecí prsní", True),
    ("Máslo pomazánkové", "máslo", False),
])
def test_matches(product, search, ok):
    assert matches(product, search) is ok


def test_choose_prefers_known_pack_size_and_respects_club():
    ing = {"item": "Smetana", "qty": 400, "unit": "ml", "search": "smetana ke šlehání"}
    offers = {"smetana ke šlehání": [
        Offer("letakomat", "Albert", "Smetana ke šlehání 31%", 17.9, None, None),          # neznámé balení
        Offer("kupi", "Lidl", "Smetana ke šlehání 31%", 15.0, 200, "ml"),
        Offer("kupi", "Tesco", "Smetana ke šlehání 31%", 12.0, 200, "ml", club=True),
        Offer("kupi", "Košík.cz", "Smetana ke šlehání 31%", 5.0, 200, "ml"),
    ]}
    best = choose([ing], offers, exclude_shops=["Košík.cz"])[0].best
    assert (best.offer.shop, best.packs, best.total) == ("Tesco", 2, 24.0)
    best = choose([ing], offers, allow_club=False, exclude_shops=["Košík.cz"])[0].best
    assert (best.offer.shop, best.total) == ("Lidl", 30.0)


# --- recepty -------------------------------------------------------------------------

@pytest.mark.parametrize("query,name", [
    ("svíčková", "Svíčková na smetaně"),
    ("smažák", "Smažený sýr s hranolky"),
    ("buřt guláš", "Buřtguláš"),
])
def test_recipe_search(query, name):
    assert recipes.search(query)[0]["name"] == name


def test_unknown_recipe_not_found():
    assert recipes.search("bouillabaisse") == []


PAD_THAI = {"recipes": [{"name": "Pad thai", "portions": 4, "ingredients": [
    {"item": "Rýžové nudle", "qty": 250, "unit": "g", "search": "Rýžové nudle"},
    {"item": "Sůl", "qty": 1, "unit": "ks", "pantry": True},
]}]}


def test_validate_normalizes():
    r = recipes.validate(PAD_THAI)[0]
    assert r["ingredients"][0] == {"item": "Rýžové nudle", "qty": 250, "unit": "g", "search": "rýžové nudle"}
    assert r["ingredients"][1] == {"item": "Sůl", "qty": 1, "unit": "ks", "search": "sůl", "pantry": True}


@pytest.mark.parametrize("bad,msg", [
    ({"recipes": []}, "seznam"),
    ({"recipes": [{"portions": 4, "ingredients": []}]}, "name"),
    ({"recipes": [{"name": "X", "ingredients": []}]}, "ingredients"),
    ({"recipes": [{"name": "X", "ingredients": [{"item": "A", "qty": 0, "unit": "g"}]}]}, "qty"),
    ({"recipes": [{"name": "X", "ingredients": [{"item": "A", "qty": 1, "unit": "hrnek"}]}]}, "unit"),
])
def test_validate_rejects(bad, msg):
    with pytest.raises(ValueError, match=msg):
        recipes.validate(bad)


def test_add_saves_alias_and_skips_duplicates(tmp_path, monkeypatch):
    db = tmp_path / "recipes.json"
    db.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(recipes, "DB_PATH", db)
    assert recipes.add(recipes.validate(PAD_THAI), "pad thai") == ["Pad thai"]
    assert recipes.add(recipes.validate(PAD_THAI), "pad thai") == []
    saved = recipes.load(db)
    assert len(saved) == 1 and saved[0]["source"] == "claude-code"
    assert recipes.search("pad thai", saved)[0]["name"] == "Pad thai"


def test_cli_pridat_and_unknown(tmp_path, monkeypatch, capsys):
    from deal_finder import cli
    db = tmp_path / "recipes.json"
    db.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(recipes, "DB_PATH", db)
    monkeypatch.setattr(recipes.load, "__defaults__", (db,))
    assert cli.main(["pad", "thai", "--recept", "1"]) == 2
    assert "/novy-recept pad thai" in capsys.readouterr().out
    src = tmp_path / "in.json"
    src.write_text(json.dumps(PAD_THAI), encoding="utf-8")
    assert cli.main(["pad thai", "--pridat", str(src)]) == 0
    src.write_text('{"recipes": [{"name": "Y"}]}', encoding="utf-8")
    assert cli.main(["y", "--pridat", str(src)]) == 1
    assert [r["name"] for r in recipes.load(db)] == ["Pad thai"]


@pytest.mark.parametrize("product,search", [
    ("Špenátový protlak mražený Freshona", "protlak"),
    ("KANIA Česnek granulovaný, 30 g", "česnek"),
    ("Toustový chléb Crip Crop 500g", "chléb"),
    ("Instantní polévka Přidej vejce Maggi", "vejce"),
])
def test_matches_rejects_live_false_positives(product, search):
    assert not matches(product, search)


@pytest.mark.parametrize("product,search", [
    ("Česneková pomazánka se sýrem", "česnek"),
    ("Tesco Toastový chléb světlý, 500 g", "chléb"),
])
def test_matches_rejects_derived_words(product, search):
    assert not matches(product, search)


def test_matches_rejects_flavour_two_words_back():
    assert not matches("Klobása s medvědím česnekem Bivoj", "česnek")
    assert matches("Česnek", "česnek")


def test_matches_rejects_chicken_ham():
    assert not matches("Šunka kuřecí prsní standardní", "kuřecí prsní")
