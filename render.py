"""Render the local municipality geometry and results.csv as a standalone map.

Run with Python 3; inputs and output are resolved relative to this script.
The map uses a simple local equirectangular projection, not a routing surface.
"""

import csv
import json
import math
from pathlib import Path


HERE = Path(__file__).resolve().parent
WINDOWS = (
    ("week_all", "All week · all day"),
    ("weekday_all", "Weekdays · all day"),
    ("sat_all", "Saturday · all day"),
    ("sun_all", "Sunday · all day"),
    ("week_am", "All week · morning"),
    ("weekday_am", "Weekdays · morning"),
    ("sat_am", "Saturday · morning"),
    ("sun_am", "Sunday · morning"),
)


def number(value):
    """Treat empty/non-finite CSV fields as missing, never as zero."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def polygons(geometry):
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return geometry["coordinates"]
    raise ValueError(f"Unsupported geometry: {geometry['type']}")


def script_json(value):
    # Data is embedded in an HTML script element, not in an external JSON file.
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            .replace("&", "\\u0026").replace("<", "\\u003c")
            .replace(">", "\\u003e").replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029"))


def main():
    with (HERE / "municipalities.geojson").open(encoding="utf-8") as source:
        features = json.load(source)["features"]

    # Use one geometry definition per municipality, reused by all three panels.
    # The constant longitude scale approximates the Czech Republic's latitude.
    scale = math.cos(math.radians(49.8))
    rings = []
    bounds = [math.inf, math.inf, -math.inf, -math.inf]
    towns = []
    ids = {}
    for feature in features:
        props = feature["properties"]
        ident = str(props["id"])
        if ident in ids:
            raise ValueError(f"Duplicate municipality id: {ident}")
        ids[ident] = len(towns)
        towns.append([ident, props["name"]])
        town_rings = []
        for polygon in polygons(feature["geometry"]):
            for ring in polygon:
                points = []
                for lon, lat, *_ in ring:
                    x, y = lon * scale, -lat
                    bounds[0] = min(bounds[0], x)
                    bounds[1] = min(bounds[1], y)
                    bounds[2] = max(bounds[2], x)
                    bounds[3] = max(bounds[3], y)
                    points.append((x, y))
                if points:
                    town_rings.append(points)
        rings.append(town_rings)
    if not towns or bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
        raise ValueError("Municipality geometry is empty or has invalid bounds")

    factor = 1000 / (bounds[2] - bounds[0])
    height = (bounds[3] - bounds[1]) * factor
    paths = []
    for index, town_rings in enumerate(rings):
        parts = []
        for ring in town_rings:
            coords = [f"{(x - bounds[0]) * factor:.2f},{(y - bounds[1]) * factor:.2f}"
                      for x, y in ring]
            parts.append("M" + "L".join(coords) + "Z")
        paths.append(f'<path id="town-{index}" d="{"".join(parts)}"/>')

    results = {window: [None] * len(towns) for window, _ in WINDOWS}
    with (HERE / "results.csv").open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        required = {"id", "name", "window", "best_min", "worst_min", "mean_min",
                    "served", "total", "access_stops"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("results.csv is missing required columns")
        for row in reader:
            ident, window = row["id"], row["window"]
            if ident not in ids or window not in results:
                raise ValueError(f"Unknown municipality or window: {ident}, {window}")
            index = ids[ident]
            if results[window][index] is not None:
                raise ValueError(f"Duplicate result: {ident}, {window}")
            results[window][index] = [number(row[key]) for key in (
                "best_min", "worst_min", "mean_min", "served", "total", "access_stops")]

    windows = list(WINDOWS)
    html = HTML.replace("__PATHS__", "".join(paths))
    html = html.replace("__DATA__", script_json({"towns": towns, "results": results,
                                               "windows": windows, "height": height}))
    (HERE / "index.html").write_text(html, encoding="utf-8")


HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Travel time to Staroměstské náměstí</title>
<style>
body{font:16px/1.45 system-ui,sans-serif;margin:0;color:#172233;background:#f4f6f8}
main{max-width:1800px;margin:auto;padding:1rem} h1{margin:.2em 0} p{max-width:85em}
.controls{display:flex;flex-wrap:wrap;gap:1em;align-items:center} select{font:inherit;padding:.35em}
.panels{display:grid;grid-template-columns:minmax(0,1fr);gap:1rem}
.panel{background:white;border:1px solid #cbd5e1;border-radius:.4rem;padding:.5rem;min-width:0}
h2{font-size:1.15rem;margin:.2rem} svg.map{width:100%;height:auto;display:block;touch-action:none}
.map-controls{display:flex;gap:.4rem}.map-controls button{font:inherit;min-width:2.5em;cursor:pointer}
use{stroke:#fff;stroke-width:.35;vector-effect:non-scaling-stroke;cursor:pointer;fill-rule:evenodd}
use:hover,use:focus,use.selected{stroke:#111;stroke-width:1.5;outline:none}
.legend{display:flex;flex-wrap:wrap;gap:.45rem 1rem;margin:.8rem 0}.key{display:inline-flex;align-items:center;gap:.3rem}
.swatch{width:1.2em;height:1.2em;border:1px solid #777;display:inline-block}
#details{position:fixed;z-index:10;max-width:min(32rem,calc(100vw - 1rem));max-height:calc(100vh - 1rem);overflow:auto;background:white;border:1px solid #314e75;border-left:4px solid #314e75;border-radius:.3rem;box-shadow:0 2px 12px #17223340;padding:.6rem 1rem;pointer-events:none}
#details[hidden]{display:none}
.muted{color:#485668} a{color:#164d86}
</style></head><body><main>
<h1>Travel time to Staroměstské náměstí, Prague</h1>
<p>Countrywide municipality origins are the centre of the largest settlement part by 2021 census population. Municipality colours are summaries for that representative point, <strong>not accessibility throughout the polygon</strong>. Values are calculated directly for each municipality; there is no interpolation.</p>
<p>Includes nationwide passenger rail and the converted nationwide CIS JŘ bus feed from the 27 November release, alongside PID (Prague and its region) and IDS JMK buses and urban transit (South Moravia). Nationwide candidate bus services are included through 10 December; base networks are included through 13 December. This does not claim parity with IDOS. Starts are sampled every 30 minutes from 30 November to 6 December 2026, with no journey-duration cutoff. Best, worst and average use only starts with a route, including any overnight waiting.</p>
<p>Any boardable included public-transport stop inside a municipality is eligible as a start, regardless of walking distance to it. Bus, tram, metro and train can be combined in one journey (for example, bus → train → bus); walking transfers between stops remain limited to 400 m, and the final walk remains limited to 1.5 km.</p>
<div class="controls"><label for="window">Departure window: </label><select id="window"></select><span id="served-count" aria-live="polite"></span><a href="results.csv">Download results CSV</a></div>
<div id="legend" class="legend" aria-label="Duration legend"></div>
<div id="details" role="tooltip" aria-live="polite" hidden></div>
<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0" aria-hidden="true" style="position:absolute"><defs>__PATHS__</defs></svg>
<div class="panels" id="panels"></div>
<p class="muted">A municipality with no included local stop is distinct from one with an eligible stop but no route found in the published timetable window. Missing records are shown separately. Use the mouse wheel or drag to zoom or pan each map; the buttons also work with a keyboard. Map projection is locally approximate.</p>
<script>
const data=__DATA__;
const bins=[30,60,90,120,180,240,360,480,600,720];
const colors=['#ffffcc','#ffeda0','#fed976','#feb24c','#fd8d3c','#fc4e2a','#e31a1c','#bd0026','#800026','#4d0030'];
const special={access:['#777777','No included local stop'],unreachable:['#252525','No route found in published timetable window'],missing:['#d8dee8','No data']};
const selector=document.getElementById('window'), panels=document.getElementById('panels'), details=document.getElementById('details'), servedCount=document.getElementById('served-count');
for(const [id,label] of data.windows){const o=document.createElement('option');o.value=id;o.textContent=label;selector.appendChild(o)}
selector.value='week_all';
const legend=document.getElementById('legend');
function key(color,label){const item=document.createElement('span');item.className='key';const sw=document.createElement('span');sw.className='swatch';sw.style.background=color;item.append(sw,document.createTextNode(label));legend.appendChild(item)}
bins.forEach((v,i)=>key(colors[i],i===bins.length-1?'>10 h–<12 h':`${i?'>':''}${i?bins[i-1]:0}–${v} min`));
key('#572a80','12 h+');
Object.values(special).forEach(([color,label])=>key(color,label));
const svgns='http://www.w3.org/2000/svg';
const maps=[];
for(const [metric,title] of [[0,'Best'],[1,'Worst'],[2,'Average']]){
  const section=document.createElement('section');section.className='panel';section.dataset.metric=title.toLowerCase();
  const h=document.createElement('h2');h.textContent=title;section.appendChild(h);
  const controls=document.createElement('div');controls.className='map-controls';
  for(const [action,label,text] of [['zoom-in','Zoom in','+'],['zoom-out','Zoom out','−'],['reset','Reset map','Reset']]){const button=document.createElement('button');button.type='button';button.dataset.action=action;button.setAttribute('aria-label',`${label}: ${title}`);button.textContent=text;controls.appendChild(button)}
  section.appendChild(controls);
  const svg=document.createElementNS(svgns,'svg');svg.classList.add('map');svg.setAttribute('viewBox',`-2 -2 1004 ${data.height+4}`);svg.setAttribute('aria-label',`${title} travel time by municipality`);
  const uses=[];
  data.towns.forEach(([id,name],i)=>{const u=document.createElementNS(svgns,'use');u.setAttribute('href',`#town-${i}`);u.setAttribute('tabindex','0');u.setAttribute('role','button');u.setAttribute('aria-label',`${name}, ${title}`);u.dataset.index=i;svg.appendChild(u);uses.push(u)});
  section.appendChild(svg);panels.appendChild(section);maps.push({svg,uses,metric,controls});
}
let selected=null, hovered=null, tooltipTarget=null, pointerPoint=null, dismissed=false;
function status(row,metric){
  if(!row)return 'missing';
  if(row[5]===0)return 'access';
  if(row[5]!==null && row[5]>0 && row[3]===0 && row[4]!==null && row[4]>0)return 'unreachable';
  if(row[metric]===null || row[metric]<0)return 'missing';
  if(row[metric]>=720)return 'long';
  return bins.findIndex(x=>row[metric]<=x);
}
function describe(row,metric){const s=status(row,metric);return typeof s==='number'||s==='long'?`${row[metric].toFixed(1)} min`:special[s][1]}
function selectionTarget(){return selected===null?null:maps[0].uses[selected]}
function showDetails(){
  const i=hovered===null?selected:hovered;
  if(i===null||dismissed){details.hidden=true;return}
  const row=data.results[selector.value][i], [id,name]=data.towns[i];
  const coverage=row && row[3]!==null && row[4]!==null?`${row[3]} / ${row[4]} samples${row[4]>0?` (${(100*row[3]/row[4]).toFixed(1)}%)`:''}`:'not available';
  const access=row && row[5]!==null?row[5]:'not available';
  details.textContent=`${name} (ID ${id}) · ${selector.selectedOptions[0].textContent} · Best: ${describe(row,0)} · Worst: ${describe(row,1)} · Average: ${describe(row,2)} · Coverage: ${coverage} · Mapped access stops: ${access}`;
  details.hidden=false;
  const box=details.getBoundingClientRect(), margin=8;
  let x, y;
  if(pointerPoint){x=pointerPoint.x+14;y=pointerPoint.y+14}
  else if(tooltipTarget){const rect=tooltipTarget.getBoundingClientRect();x=rect.right+8;y=rect.top+8}
  else{x=margin;y=margin}
  details.style.left=`${Math.max(margin,Math.min(x,innerWidth-box.width-margin))}px`;
  details.style.top=`${Math.max(margin,Math.min(y,innerHeight-box.height-margin))}px`;
}
function refresh(){
  const rows=data.results[selector.value];
  servedCount.textContent=`Municipalities with a route: ${rows.filter(row=>row && row[3]!==null && row[3]>0).length} / ${data.towns.length}`;
  for(const {uses,metric} of maps)uses.forEach((u,i)=>{const s=status(rows[i],metric);u.style.fill=typeof s==='number'?colors[s]:s==='long'?'#572a80':special[s][0];u.classList.toggle('selected',i===selected)});
  showDetails();
}
for(const {svg,controls} of maps){
  const initial=[-2,-2,1004,data.height+4];let view=[...initial], drag=null, dragged=false;
  function draw(){svg.setAttribute('viewBox',view.join(' '))}
  function zoom(factor,x=.5,y=.5){const width=Math.max(initial[2]/16,Math.min(initial[2],view[2]*factor));factor=width/view[2];view=[view[0]+view[2]*x*(1-factor),view[1]+view[3]*y*(1-factor),width,view[3]*factor];draw()}
  controls.addEventListener('click',e=>{const action=e.target.dataset.action;if(action==='reset'){view=[...initial];draw()}else if(action==='zoom-in')zoom(1/1.5);else if(action==='zoom-out')zoom(1.5)});
  svg.addEventListener('wheel',e=>{e.preventDefault();const rect=svg.getBoundingClientRect();zoom(e.deltaY<0?1/1.2:1.2,(e.clientX-rect.left)/rect.width,(e.clientY-rect.top)/rect.height)},{passive:false});
  svg.addEventListener('pointerdown',e=>{if(e.button!==0)return;drag={id:e.pointerId,x:e.clientX,y:e.clientY,lastX:e.clientX,lastY:e.clientY};dragged=false});
  svg.addEventListener('pointermove',e=>{if(!drag||e.pointerId!==drag.id)return;if(!dragged&&Math.hypot(e.clientX-drag.x,e.clientY-drag.y)>4){dragged=true;svg.setPointerCapture(e.pointerId)}if(dragged){const rect=svg.getBoundingClientRect();view[0]-=(e.clientX-drag.lastX)*view[2]/rect.width;view[1]-=(e.clientY-drag.lastY)*view[3]/rect.height;draw()}drag.lastX=e.clientX;drag.lastY=e.clientY});
  svg.addEventListener('pointerup',e=>{if(drag&&e.pointerId===drag.id)drag=null});
  svg.addEventListener('pointercancel',()=>{drag=null});
   svg.addEventListener('pointerover',e=>{if(e.pointerType!=='touch'&&e.target.dataset.index!==undefined){dismissed=false;hovered=Number(e.target.dataset.index);tooltipTarget=e.target;pointerPoint={x:e.clientX,y:e.clientY};showDetails()}});
   svg.addEventListener('pointermove',e=>{if(hovered!==null&&e.pointerType!=='touch'&&e.target.dataset.index!==undefined){pointerPoint={x:e.clientX,y:e.clientY};showDetails()}});
   svg.addEventListener('pointerout',e=>{if(e.pointerType!=='touch'&&e.target.dataset.index!==undefined&&hovered===Number(e.target.dataset.index)){hovered=null;pointerPoint=null;tooltipTarget=selectionTarget();showDetails()}});
   svg.addEventListener('focusin',e=>{if(e.target.dataset.index!==undefined){dismissed=false;hovered=Number(e.target.dataset.index);pointerPoint=null;tooltipTarget=e.target;e.target.setAttribute('aria-describedby','details');showDetails()}});
   svg.addEventListener('focusout',e=>{if(e.target.dataset.index!==undefined){e.target.removeAttribute('aria-describedby');if(hovered===Number(e.target.dataset.index)){hovered=null;pointerPoint=null;tooltipTarget=selectionTarget();showDetails()}}});
   function choose(e){if(dragged){dragged=false;return}if(e.target.dataset.index!==undefined){dismissed=false;selected=Number(e.target.dataset.index);hovered=null;pointerPoint=null;tooltipTarget=e.target;refresh()}}
  svg.addEventListener('click',choose);svg.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();dragged=false;choose(e)}});
}
 document.addEventListener('keydown',e=>{if(e.key==='Escape'){dismissed=true;details.hidden=true}});
 window.addEventListener('resize',showDetails);selector.addEventListener('change',refresh);refresh();
</script></main></body></html>'''


if __name__ == "__main__":
    main()
