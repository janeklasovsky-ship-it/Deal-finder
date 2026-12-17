# CLAUDE.md

Pokyny pro Claude Code v tomto repozitáři. Uživatelský popis je v [README.md](README.md), architektura v [docs/architektura.md](docs/architektura.md).

## Co projekt dělá

CLI „Výhodný nákup“: uživatel napíše jídlo, aplikace vybere recept z lokální databáze a pro každou ingredienci najde nejlevnější akční nabídku na kupi.cz, akcniceny.cz a letakomat.cz. Volitelně (`--kde`) sestaví nákupní trasu po obchodech.

## Příkazy

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"   # instalace
.venv/bin/vyhodny-nakup svíčková                              # spuštění
.venv/bin/python -m pytest -q                                 # testy (musí být 50 zelených)
```

Používej `.venv/bin/python`, ne systémový Python. Projekt vyžaduje Python 3.11+.

## Struktura

| Cesta | Role |
|---|---|
| `deal_finder/cli.py` | vstupní bod, argumenty, načtení `config.toml`, orchestrace |
| `deal_finder/recipes.py` | databáze receptů (`data/recipes.json`), fuzzy hledání, validace, `--pridat` |
| `deal_finder/sources/` | parsery jednotlivých webů (`kupi.py`, `akcniceny.py`, `letakomat.py`) a sdílený klient `base.py` (HTTP cache, rate-limit, model `Offer`) |
| `deal_finder/matching.py` | deterministické párování nabídek na ingredience a přepočet ceny na množství |
| `deal_finder/optimize.py` | stažení nabídek a výběr nejlevnější nabídky pro každou položku |
| `deal_finder/route.py` | geokódování, hledání poboček, plán obchodů a trasa (Nominatim, Overpass, OSRM) |
| `deal_finder/report.py`, `map_html.py` | výpis do terminálu a HTML mapa trasy |
| `data/` | `recipes.json`, `excludes.json` (vylučovací slova) jsou verzované; `cache/` a `trasa.html` jsou generované |
| `tests/` | testy; parsery se testují nad uloženými stránkami v `tests/fixtures/` |
| `.claude/skills/novy-recept/` | skill `/novy-recept`, který přidá recept do databáze |

## Konvence

- **Komentáře, texty pro uživatele i dokumentace jsou česky.** Názvy kódu (funkce, proměnné) jsou anglicky, jak už to v kódu je.
- **Žádný LLM v běhu aplikace.** Stahování, párování a výpočet ceny jsou čistý Python. Do modelu se nikdy neposílá HTML.
- **Párování je deterministické.** Když se objeví špatná shoda, oprav ji vylučovacími slovy v `data/excludes.json`, ne přidáváním výjimek do kódu.
- **Web se mění.** Když parser přestane fungovat, ulož novou stránku do `tests/fixtures/`, uprav parser v `deal_finder/sources/` a doplň test.
- **Buď zdvořilý k webům.** Zachovej cache (`cache_ttl_hours`) a odstup dotazů (`request_delay_s`) z `config.toml`. Neodstraňuj User-Agent ani rate-limit.
- **Nastavení patří do `config.toml`,** ne do kódu.

## Co necommitovat

- `.venv/`, `data/cache/`, `data/trasa.html`, `deal_finder.egg-info/`, `.pytest_cache/`, `.DS_Store` (jsou v `.gitignore`)
- Osobní adresy uživatele. Trasa se počítá z adresy zadané na příkazové řádce a výsledek zůstává na disku.
- Klíče a tokeny. Projekt žádné nepoužívá a nemá je potřebovat.

## Při úpravách

- Po každé změně kódu spusť testy.
- Změnu chování v CLI promítni do tabulky přepínačů v README.
- Změnu architektury (nový zdroj, nový modul, nová externí služba) promítni do [docs/architektura.md](docs/architektura.md).
