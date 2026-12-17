# Výhodný nákup

Napíšeš, na co máš chuť. Aplikace doporučí 1–3 recepty a pro vybraný recept najde nejlevnější akční nabídku každé ingredience na **kupi.cz**, **akcniceny.cz** a **letakomat.cz**.

Jak je aplikace postavená (C4 diagramy, moduly, tok dat) je v [docs/architektura.md](docs/architektura.md). Pokyny pro práci s kódem s Claude Code jsou v [CLAUDE.md](CLAUDE.md).

## Instalace

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

## Použití

```bash
.venv/bin/vyhodny-nakup svíčková
```

| Přepínač | Co dělá |
|---|---|
| `--recept N` | vybere N-tý recept bez ptaní |
| `--porce N` | přepočítá množství na N porcí |
| `--bez-klubu` | vynechá akce jen pro věrnostní kartu / aplikaci (jinak jsou označené 🎫) |
| `--spiz` | hledá i sůl, koření, mouku apod. |
| `--zdroje kupi,akcniceny` | omezí zdroje |
| `--kde "adresa"` | najde obchody kolem tebe, poskládá nákup a nakreslí trasu (viz níže) |
| `--doprava pesky\|kolo\|auto` | jak se přesouváš (pro `--kde`) |
| `--okruh KM` | okruh hledání poboček (pro `--kde`) |
| `--neotvirat` | mapu jen uloží, neotevře prohlížeč |
| `--pridat SOUBOR` | uloží recepty z JSON (`-` = stdin) do databáze; používá ho skill `/novy-recept` |

Výchozí hodnoty (vyřazené obchody, TTL cache, odstup dotazů) jsou v [config.toml](config.toml).

## Nákupní trasa: `--kde`

Jen na vyžádání. Řekneš, kde jsi, a aplikace k nákupu přidá trasu po obchodech:

```bash
.venv/bin/vyhodny-nakup svíčková --kde "Masarykova 10, Brno" --doprava pesky
```

1. **Poloha:** adresa se převede na souřadnice přes OpenStreetMap Nominatim. Jde zadat i `"49.19,16.61"`.
2. **Pobočky:** jeden dotaz na Overpass API vrátí supermarkety v okruhu (`okruh_km`). Pro každý řetězec z akcí se vezme nejbližší pobočka.
3. **Poskládání:** hledá se sada obchodů s nejnižší cenou nákupu plus `priplatek_za_obchod` Kč za každý obchod. Když je položka v dalším obchodě levnější o méně, koupí se tam, kde už stejně jsi. Pokud nejlevnější řetězec v okruhu není, vezme se nabídka z obchodu poblíž.
4. **Pořadí:** zkusí se všechna pořadí zastávek a vybere se nejkratší (start → obchody → zpět, podle `navrat_domu`).
5. **Trasa a mapa:** trasa po ulicích z OSRM (routing.openstreetmap.de). Když neodpoví, počítá se vzdušnou čarou a mapa to přizná. Mapa se uloží do `data/trasa.html` a otevře se v prohlížeči: očíslované zastávky, co kde koupit, ceny, vzdálenost a čas.

Odpovědi geo služeb se cachují v `data/cache/geo/`. Kromě zadané adresy se nikam nic neposílá a mapa zůstává jen na disku. Albert supermarket a hypermarket se berou jako jeden řetězec, takže akce „jen v hypermarketu“ se může přiřadit i k menší prodejně.

## Nové jídlo: `/novy-recept`

Když jídlo v databázi není, aplikace napíše, ať v Claude Code v tomhle projektu zadáš `/novy-recept <jídlo>`. Skill ([.claude/skills/novy-recept/SKILL.md](.claude/skills/novy-recept/SKILL.md)) vymyslí 1–3 recepty, uloží je přes `--pridat` (s kontrolou formátu) a najde k nim akce. Nepotřebuješ API klíč, běží to v rámci předplatného Claude.

## Jak šetří tokeny

- Recepty se hledají v lokální databázi [data/recipes.json](data/recipes.json). Známé jídlo spuštěné v terminálu = **0 tokenů**.
- Neznámé jídlo stojí jeden tah v Claude Code, jen jednou: recept se uloží a příště se najde lokálně (i pod jiným názvem, třeba „padthai“).
- Stahování, párování nabídek a výpočet ceny jsou čistý Python: do modelu se nikdy neposílá HTML.

## Jak počítá cenu

- Pro každou ingredienci se vezme nejlevnější nabídka **za potřebné množství**: počet balení se zaokrouhluje nahoru, vážené zboží („cena za 1 kg“) se počítá poměrně.
- Nabídky se známou velikostí balení mají přednost; `≈` označuje odhad (1 balení).
- Párování je deterministické: slova hledaného výrazu musí být v názvu produktu, a to jako tvar téhož slova, ne jako příchuť („paštika s brusinkami“). Vylučovací slova pro jednotlivé suroviny jsou v [data/excludes.json](data/excludes.json). Sem patří první úprava, když se objeví špatně spárovaný produkt.
- HTTP odpovědi se cachují 6 h v `data/cache/`. Mezi dotazy na stejný web je odstup 1 s.

## Testy

```bash
.venv/bin/python -m pytest -q
```

Parsery se testují nad uloženými stránkami v `tests/fixtures/`. Když web změní HTML, uložte novou stránku a upravte parser v `deal_finder/sources/`.
