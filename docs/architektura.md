# Architektura: Výhodný nákup

Dokumentace podle modelu [C4](https://c4model.com): kontext systému (úroveň 1), kontejnery (úroveň 2) a komponenty jednoho kontejneru (úroveň 3). Diagramy jsou ve formátu Mermaid, takže se vykreslí přímo na GitHubu.

Úroveň kódu (třídy a funkce) není zdokumentována zvlášť; odpovídá ji [CLAUDE.md](../CLAUDE.md) a samotné moduly.

## Úroveň 1: Kontext systému

Kdo systém používá a se kterými externími službami komunikuje.

```mermaid
flowchart LR
    user["<b>Uživatel</b><br/>Chce vědět, co koupit<br/>za nejmenší cenu"]
    app["<b>Výhodný nákup</b><br/>CLI aplikace v Pythonu<br/>doporučí recept a najde akce"]
    kupi["<b>kupi.cz</b><br/>Akční nabídky<br/>(primární zdroj)"]
    akci["<b>akcniceny.cz</b><br/>Akční nabídky<br/>(sekundární zdroj)"]
    leta["<b>letakomat.cz</b><br/>Akční nabídky<br/>(terciární zdroj)"]
    nomi["<b>OpenStreetMap Nominatim</b><br/>Geokódování adresy"]
    over["<b>Overpass API</b><br/>Pobočky supermarketů"]
    osrm["<b>OSRM</b><br/>Trasa po ulicích"]

    user -->|"jídlo, přepínače"| app
    app -->|"HTML stránky (GET)"| kupi
    app -->|"HTML stránky (GET)"| akci
    app -->|"HTML stránky (GET)"| leta
    app -->|"adresa → souřadnice<br/>(jen s --kde)"| nomi
    app -->|"dotaz na pobočky<br/>(jen s --kde)"| over
    app -->|"žádost o trasu<br/>(jen s --kde)"| osrm
    app -->|"výpis v terminálu<br/>+ HTML mapa"| user
```

Aplikace nemá vlastní server ani účty. Běží lokálně a z externích služeb jen čte veřejné stránky a geodata. Adresa uživatele odchází jen do Nominatimu, Overpassu a OSRM, a jen když je zadaný přepínač `--kde`.

## Úroveň 2: Kontejnery

Spustitelné části a úložiště dat. Projekt je jeden Python balíček, takže „kontejnery“ jsou procesy a soubory na disku.

```mermaid
flowchart TB
    user["Uživatel<br/>(terminál)"]
    skill["Claude Code<br/>skill /novy-recept<br/>(jen při neznámém jídle)"]

    subgraph app["Výhodný nákup (Python proces)"]
        cli["CLI<br/>vyhodny-nakup"]
    end

    subgraph disk["Lokální úložiště (složka projektu)"]
        recipes[("data/recipes.json<br/>databáze receptů")]
        excl[("data/excludes.json<br/>vylučovací slova")]
        config[("config.toml<br/>nastavení")]
        httpcache[("data/cache/http/<br/>HTML cache, TTL 6 h")]
        geocache[("data/cache/geo/<br/>odpovědi geo služeb")]
        map[("data/trasa.html<br/>mapa trasy")]
    end

    web["Webové zdroje<br/>kupi.cz, akcniceny.cz, letakomat.cz"]
    geo["Geo služby<br/>Nominatim, Overpass, OSRM"]

    user --> cli
    skill -->|"--pridat (JSON)"| cli
    cli --> recipes
    cli --> excl
    cli --> config
    cli --> httpcache
    cli --> geocache
    cli --> map
    httpcache <-->|"GET, 1 s odstup"| web
    geocache <-->|"GET, cache"| geo
    cli -->|"otevře v prohlížeči"| user
```

Klíčové vlastnosti:

- **Známé jídlo nestojí žádné tokeny.** Recept se hledá lokálně v `recipes.json`. Model se zapojí jen u neznámého jídla, a to jednou, přes skill `/novy-recept`.
- **Všechna externí data jdou přes cache.** HTML z webů se ukládá na 6 hodin, geo odpovědi trvale. Dotazy na stejný web mají odstup 1 s.
- **Nastavení a data jsou oddělená od kódu.** Změna obchodů, zdrojů nebo limitů nevyžaduje úpravu Pythonu.

## Úroveň 3: Komponenty

Moduly balíčku `deal_finder` a jejich závislosti. Šipka značí „volá / používá“.

```mermaid
flowchart TB
    cli["<b>cli.py</b><br/>Argumenty, konfigurace,<br/>orchestrace běhu"]

    subgraph recipes_grp["Recepty"]
        recipes["<b>recipes.py</b><br/>Fuzzy hledání, validace,<br/>ukládání nových receptů"]
    end

    subgraph offers_grp["Nabídky"]
        optimize["<b>optimize.py</b><br/>Stažení nabídek,<br/>výběr nejlevnější položky"]
        matching["<b>matching.py</b><br/>Párování na ingredience,<br/>přepočet na množství"]
        subgraph sources_grp["sources/"]
            base["<b>base.py</b><br/>Model Offer, HTTP klient,<br/>cache, rate-limit"]
            kupi["<b>kupi.py</b>"]
            akci["<b>akcniceny.py</b>"]
            leta["<b>letakomat.py</b>"]
        end
    end

    subgraph trip_grp["Nákupní trasa (--kde)"]
        route["<b>route.py</b><br/>Geokódování, pobočky,<br/>plán obchodů, trasa"]
        map_html["<b>map_html.py</b><br/>HTML mapa (Leaflet)"]
    end

    report["<b>report.py</b><br/>Výpis do terminálu<br/>(rich)"]

    cli --> recipes
    cli --> optimize
    cli --> report
    cli -->|"jen s --kde"| route
    cli -->|"jen s --kde"| map_html

    optimize --> matching
    optimize --> sources_grp
    kupi --> base
    akci --> base
    leta --> base
    matching --> base
    recipes --> matching

    route --> optimize
    map_html --> route
    map_html --> report
    report --> optimize
```

### Popis komponent

| Komponenta | Odpovědnost | Vstupy a výstupy |
|---|---|---|
| `cli.py` | Čte argumenty a `config.toml`, škáluje recept na počet porcí, spouští hledání, výpis a trasu | vstup: příkazová řádka; výstup: terminál, `trasa.html` |
| `recipes.py` | Vyhledá recept podle názvu nebo aliasu (fuzzy, práh 82), validuje JSON a ukládá nové recepty | `data/recipes.json` |
| `sources/base.py` | Sdílený model `Offer`, parsování množství a cen, HTTP klient s diskovou cache a odstupem dotazů | `data/cache/http/` |
| `sources/kupi.py`, `akcniceny.py`, `letakomat.py` | Parsují HTML jednotlivých webů do `Offer`; každý zdroj má vlastní `search_url` a `parse` | HTML z webu → `Offer` |
| `matching.py` | Rozhodne, zda nabídka odpovídá ingredienci (slova musí být v názvu jako tvar téhož slova), a spočítá cenu za potřebné množství | `Offer` + množství → `Priced` |
| `optimize.py` | Pro každou ingredienci vybere nejlevnější nabídku, respektuje věrnostní akce (`--bez-klubu`) a odstraní duplicity podle priority zdrojů | ingredience → `ItemResult` |
| `route.py` | Geokóduje adresu, najde nejbližší pobočku každého řetězce, rozhodne, do kterých obchodů se vyplatí zajít (`priplatek_za_obchod`), seřadí zastávky a spočítá trasu | `ItemResult` + adresa → `TripPlan` |
| `report.py` | Tiskne recepty, výsledky a trasu v terminálu | `ItemResult`, `TripPlan` → terminál |
| `map_html.py` | Vygeneruje samostatné HTML s mapou, zastávkami a cenami (Leaflet, dlaždice OpenStreetMap) | `TripPlan` → `data/trasa.html` |

## Tok dat při běhu `vyhodny-nakup svíčková --kde "adresa"`

```mermaid
sequenceDiagram
    actor U as Uživatel
    participant CLI as cli.py
    participant R as recipes.py
    participant O as optimize.py
    participant S as sources/*
    participant M as matching.py
    participant RT as route.py
    participant MAP as map_html.py

    U->>CLI: svíčková --kde "adresa"
    CLI->>R: search("svíčková")
    R-->>CLI: recept (lokálně, 0 tokenů)
    par pro každou ingredienci
        O->>S: search_url + GET (cache, 1 s odstup)
        S-->>O: Offer[]
        O->>M: matches(), price_for()
        M-->>O: Priced[]
    end
    O-->>CLI: ItemResult[] (nejlevnější na položku)
    CLI->>RT: plan_trip(results, adresa)
    RT-->>CLI: TripPlan (pobočky, trasa)
    CLI->>MAP: write_map(trip)
    MAP-->>U: data/trasa.html otevřeno v prohlížeči
```

## Rozhodnutí, která stojí za zapamatování

- **Párování bez LLM.** Shoda je deterministická a řídí se slovy a vylučovacími seznamy. Výsledek je tak stejný při každém běhu a nic se neposílá do modelu.
- **Pevný počet zdrojů v kódu, pořadí v konfiguraci.** Přidání zdroje vyžaduje nový modul v `sources/`; pořadí priority a seznam zdrojů se nastavují v `config.toml`.
- **Trasa jen na vyžádání.** Bez `--kde` se žádné geo služby nevolají.
- **Mapa zůstává na disku.** Nikam se neodesílá, jen se otevře v prohlížeči.
- **Fallback na odhad.** Když OSRM neodpoví, trasa se počítá vzdušnou čarou s koeficientem 1,3 a rychlostí podle dopravy. Mapa to uvede.
