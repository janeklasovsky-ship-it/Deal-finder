---
name: novy-recept
description: Přidá do databáze aplikace Výhodný nákup 1–3 recepty pro jídlo, které tam ještě není, a najde k nim nejlevnější akční ingredience. Použij, když uživatel napíše /novy-recept <jídlo> nebo když `vyhodny-nakup` odpoví „Jídlo … v databázi nemám“.
---

# /novy-recept <jídlo>

Cíl: co nejméně tokenů. Nečti zdrojáky ani `data/recipes.json` (je velký), formát je níže.

## 1. Vymysli recepty

1–3 nejběžnější domácí varianty jídla `<jídlo>`, 4 porce, jen ingredience (žádný postup). JSON:

```json
{"recipes": [{"name": "Pad thai s kuřecím masem", "aliases": ["pad thai"], "portions": 4, "ingredients": [
  {"item": "Rýžové nudle", "qty": 250, "unit": "g", "search": "rýžové nudle"},
  {"item": "Kuřecí prsní řízky", "qty": 400, "unit": "g", "search": "kuřecí prsní"},
  {"item": "Vejce", "qty": 2, "unit": "ks", "search": "vejce"},
  {"item": "Sójová omáčka", "qty": 1, "unit": "ks", "search": "sójová omáčka"},
  {"item": "Sůl, cukr, olej", "qty": 1, "unit": "ks", "search": "sůl", "pantry": true}
]}]}
```

- `unit`: jen `g`, `kg`, `ml`, `l`, `ks`, `lžíce`. Maso, zeleninu, mléčné výrobky v `g`/`ml`, ať jde spočítat počet balení.
- `search`: jak se zboží jmenuje v českých letácích – 1–3 slova, 1. pád, bez značky („hovězí zadní“, „smetana ke šlehání“, „kuřecí prsní“). Každé slovo musí být v názvu produktu, takže žádná zbytečná přídavná jména.
- `pantry: true` pro sůl, pepř, koření, cukr, ocet, vodu, hladkou mouku a olej v malém množství – ty se nehledají.
- `aliases`: další názvy jídla, jak by je člověk napsal (bez diakritiky, hovorově).

## 2. Ulož je

```bash
.venv/bin/vyhodny-nakup "<jídlo>" --pridat - <<'JSON'
{ ...JSON z kroku 1... }
JSON
```

Když příkaz vypíše „Recept nejde uložit: …“, oprav uvedenou chybu a ulož znovu.

## 3. Najdi akce

```bash
.venv/bin/vyhodny-nakup "<jídlo>" --recept 1
```

Uživateli napiš jen celkovou cenu a „Co koupit kde“ z výstupu (tabulku neopakuj) a že ostatní varianty najde přes `--recept 2` / `--recept 3`. Příště už stačí spustit `vyhodny-nakup "<jídlo>"` v terminálu – za 0 tokenů.
