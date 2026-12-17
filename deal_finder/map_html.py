"""Mapa nákupní trasy: samostatné HTML (Leaflet + dlaždice OpenStreetMap), zůstává jen na disku."""
from __future__ import annotations

import html
import json
from datetime import date
from pathlib import Path

from .report import fmt_kc, fmt_qty, short
from .route import TripPlan

# Barvy řetězců (přibližně podle loga); neznámý řetězec dostane šedou.
CHAIN_COLORS = {
    "lidl": "#0050aa", "kaufland": "#e10915", "albert": "#1a8fd8", "billa": "#d4a000",
    "penny": "#cd1719", "tesco": "#00539f", "globus": "#e2001a", "coop": "#e30613",
    "cba": "#e2001a", "flop": "#ec6608", "hruska": "#5a9e2f", "norma": "#003d8f",
    "eso": "#00843d", "ratio": "#005ca9",
}
MODE_LABEL = {"pesky": "pěšky", "kolo": "na kole", "auto": "autem"}


def fmt_km(m: float) -> str:
    return f"{m:.0f} m" if m < 1000 else f"{m / 1000:.1f} km".replace(".", ",")


def fmt_min(s: float) -> str:
    m = round(s / 60)
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min"


def _e(x) -> str:
    return html.escape(str(x), quote=True)


def render(trip: TripPlan, recipe: dict) -> str:
    plan, route = trip.plan, trip.route
    stops_js = []
    cards = []
    for i, stop in enumerate(trip.stops, 1):
        b = stop.branch
        color = CHAIN_COLORS.get(b.chain, "#6b7280")
        rows = []
        for a in stop.items:
            o, p = a.priced.offer, a.priced
            flags = ("🎫 " if o.club else "") + ("≈ " if not p.exact else "")
            moved = p.total - a.cheapest_nearby.total
            note = (f'<div class="moved">jinde o {_e(fmt_kc(moved))} levněji '
                    f'({_e(a.cheapest_nearby.offer.shop)}) – nevyplatí se tam jít</div>') if moved > 0.005 else ""
            rows.append(
                f'<li><div class="row"><span class="ing">{_e(a.ingredient["item"])}</span>'
                f'<span class="price">{_e(fmt_kc(p.total))}</span></div>'
                f'<div class="prod">{_e(flags)}{p.packs}× {_e(short(o.product, 60))}'
                f'{" · " + _e(fmt_qty(a.ingredient)) if fmt_qty(a.ingredient) else ""}</div>'
                f'<div class="valid">{_e(o.valid)}</div>{note}</li>')
        leg = route.legs[i - 1] if i - 1 < len(route.legs) else None
        leg_txt = f'{fmt_km(leg[0])} · {fmt_min(leg[1])}' if leg else ""
        cards.append(
            f'<section class="stop" data-i="{i}"><header><span class="num" style="background:{color}">{i}</span>'
            f'<div><div class="shop">{_e(b.name)}</div><div class="addr">{_e(b.address or "adresa v OSM chybí")}</div></div>'
            f'<div class="sub">{_e(fmt_kc(stop.total))}</div></header>'
            f'<div class="leg">↳ {_e(leg_txt)} z předchozí zastávky</div><ul>{"".join(rows)}</ul></section>')
        stops_js.append({"lat": b.lat, "lon": b.lon, "n": i, "color": color, "name": b.name,
                         "addr": b.address, "total": fmt_kc(stop.total)})

    back = ""
    if trip.round_trip and trip.stops and len(route.legs) > len(trip.stops):
        d, t = route.legs[-1]
        back = f'<div class="home">⌂ Zpět domů · {_e(fmt_km(d))} · {_e(fmt_min(t))}</div>'

    notes = []
    if plan.not_nearby:
        notes.append("V akci, ale ne v obchodě v okruhu: " + ", ".join(_e(x["item"]) for x in plan.not_nearby))
    if plan.not_on_sale:
        notes.append("Není v akci: " + ", ".join(_e(x["item"]) for x in plan.not_on_sale))
    if trip.missing_chains:
        notes.append("Nejlevnější obchod není v okruhu: " + ", ".join(_e(c) for c in trip.missing_chains))
    if route.estimated:
        notes.append("Trasa po ulicích nebyla k dispozici, vzdálenost je odhad podle vzdušné čáry.")
    notes_html = "".join(f"<p>{n}</p>" for n in notes)

    extra = (f'<div class="extra">Spojení do {len(trip.stops)} '
             f'{"obchodu" if len(trip.stops) == 1 else "obchodů"} stojí o {_e(fmt_kc(plan.extra))} víc '
             f'než obejít všechny nejlevnější (hranice {_e(fmt_kc(trip.surcharge))} za obchod navíc).</div>'
             if plan.extra > 0.005 else "")

    data = json.dumps({
        "start": {"lat": trip.start.lat, "lon": trip.start.lon, "label": trip.start.label},
        "stops": stops_js,
        "line": route.points,
        "estimated": route.estimated,
    }, ensure_ascii=False).replace("</", "<\\/")

    title = f"Nákupní trasa – {recipe['name']}"
    return f"""<!DOCTYPE html>
<html lang="cs"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)}</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"
  integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin="">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"
  integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin=""></script>
<style>
  :root {{ --ink:#1f2328; --mute:#6b7280; --line:#e5e7eb; --bg:#f7f7f5; --accent:#15803d; }}
  * {{ box-sizing:border-box; }}
  html,body {{ margin:0; height:100%; font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; color:var(--ink); }}
  .app {{ display:grid; grid-template-columns:380px 1fr; height:100vh; }}
  aside {{ overflow:auto; background:var(--bg); border-right:1px solid var(--line); padding:20px 18px 28px; }}
  #map {{ height:100%; }}
  h1 {{ font-size:20px; margin:0 0 2px; letter-spacing:-.01em; }}
  .meta {{ color:var(--mute); font-size:13px; margin-bottom:14px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(3,1fr); gap:8px; margin-bottom:14px; }}
  .kpi {{ background:#fff; border:1px solid var(--line); border-radius:10px; padding:9px 10px; }}
  .kpi b {{ display:block; font-size:17px; font-variant-numeric:tabular-nums; }}
  .kpi span {{ color:var(--mute); font-size:12px; }}
  .kpi.total b {{ color:var(--accent); }}
  .extra {{ font-size:13px; color:var(--mute); margin:-4px 0 14px; }}
  .startbox {{ font-size:13px; padding:8px 10px; border-radius:8px; background:#fff; border:1px dashed var(--line); margin-bottom:10px; }}
  .stop {{ background:#fff; border:1px solid var(--line); border-radius:12px; margin-bottom:10px; cursor:pointer; transition:box-shadow .15s; }}
  .stop:hover, .stop.on {{ box-shadow:0 2px 12px rgba(0,0,0,.08); border-color:#d1d5db; }}
  .stop header {{ display:flex; gap:10px; align-items:center; padding:10px 12px 4px; }}
  .num {{ flex:none; width:26px; height:26px; border-radius:50%; color:#fff; font-weight:700; display:grid; place-items:center; font-size:13px; }}
  .shop {{ font-weight:650; }}
  .addr {{ color:var(--mute); font-size:12.5px; }}
  .sub {{ margin-left:auto; font-weight:650; font-variant-numeric:tabular-nums; }}
  .leg {{ color:var(--mute); font-size:12px; padding:0 12px 4px 48px; }}
  .stop ul {{ list-style:none; margin:0; padding:4px 12px 10px 48px; }}
  .stop li {{ padding:6px 0; border-top:1px solid var(--line); }}
  .row {{ display:flex; justify-content:space-between; gap:8px; }}
  .ing {{ font-weight:550; }}
  .price {{ font-variant-numeric:tabular-nums; }}
  .prod, .valid {{ color:var(--mute); font-size:12.5px; }}
  .moved {{ font-size:12px; color:#92400e; }}
  .home {{ font-size:13px; color:var(--mute); padding:4px 2px 12px; }}
  .notes p {{ font-size:12.5px; color:var(--mute); margin:6px 0; }}
  .legend {{ font-size:12px; color:var(--mute); margin-top:12px; }}
  .pin {{ width:30px; height:30px; border-radius:50%; color:#fff; font-weight:700; display:grid; place-items:center;
          border:3px solid #fff; box-shadow:0 1px 6px rgba(0,0,0,.35); font-size:14px; }}
  .pin.home {{ background:#111827; font-size:15px; }}
  @media (max-width:800px) {{ .app {{ grid-template-columns:1fr; grid-template-rows:45vh 1fr; }}
    #map {{ grid-row:1; }} aside {{ grid-row:2; border-right:0; border-top:1px solid var(--line); }} }}
</style></head>
<body><div class="app">
<aside>
  <h1>{_e(recipe['name'])}</h1>
  <div class="meta">{recipe.get('portions', 4)} porce · {_e(MODE_LABEL.get(trip.mode, trip.mode))} · {date.today().strftime('%-d. %-m. %Y')}</div>
  <div class="kpis">
    <div class="kpi total"><b>{_e(fmt_kc(plan.total))}</b><span>nákup</span></div>
    <div class="kpi"><b>{_e(fmt_km(route.distance_m))}</b><span>{"≈ " if route.estimated else ""}trasa</span></div>
    <div class="kpi"><b>{_e(fmt_min(route.duration_s))}</b><span>{_e(MODE_LABEL.get(trip.mode, ""))}</span></div>
  </div>
  {extra}
  <div class="startbox">⌂ Start: {_e(trip.start.label)}</div>
  {"".join(cards) or '<p>V okruhu není žádný obchod s akční nabídkou. Zkus větší okruh (--okruh).</p>'}
  {back}
  <div class="notes">{notes_html}</div>
  <div class="legend">🎫 jen s věrnostní kartou / aplikací · ≈ velikost balení nešla porovnat<br>
  Mapa © přispěvatelé OpenStreetMap · trasa OSRM</div>
</aside>
<div id="map"></div>
</div>
<script>
const D = {data};
const map = L.map('map', {{ zoomControl: true }});
L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
  maxZoom: 19, attribution: '&copy; OpenStreetMap'
}}).addTo(map);
const icon = (cls, txt, bg) => L.divIcon({{ className: '', iconSize: [30, 30], iconAnchor: [15, 15],
  html: `<div class="pin ${{cls}}" style="${{bg ? 'background:' + bg : ''}}">${{txt}}</div>` }});
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}})[c]);
const bounds = [[D.start.lat, D.start.lon]];
L.marker([D.start.lat, D.start.lon], {{ icon: icon('home', '⌂'), zIndexOffset: 1000 }})
  .addTo(map).bindPopup('<b>Start</b><br>' + esc(D.start.label));
if (D.line.length > 1) {{
  L.polyline(D.line, {{ color: '#fff', weight: 9, opacity: .9 }}).addTo(map);
  L.polyline(D.line, {{ color: '#15803d', weight: 5, opacity: .9, dashArray: D.estimated ? '8 8' : null }}).addTo(map);
}}
const markers = {{}};
for (const s of D.stops) {{
  bounds.push([s.lat, s.lon]);
  markers[s.n] = L.marker([s.lat, s.lon], {{ icon: icon('', s.n, s.color) }}).addTo(map)
    .bindPopup(`<b>${{s.n}}. ${{esc(s.name)}}</b><br>${{esc(s.addr)}}<br>${{esc(s.total)}}`);
}}
for (const p of D.line) bounds.push(p);
map.fitBounds(bounds, {{ padding: [40, 40] }});
document.querySelectorAll('.stop').forEach(el => {{
  el.addEventListener('click', () => {{
    document.querySelectorAll('.stop').forEach(x => x.classList.remove('on'));
    el.classList.add('on');
    const m = markers[el.dataset.i];
    map.flyTo(m.getLatLng(), 16, {{ duration: .6 }}); m.openPopup();
  }});
}});
</script></body></html>
"""


def write_map(trip: TripPlan, recipe: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(trip, recipe), encoding="utf-8")
    return path
