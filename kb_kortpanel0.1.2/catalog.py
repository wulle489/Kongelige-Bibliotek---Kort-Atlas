"""Pure Python catalogue reader and ranking, independent of Qt/QGIS."""
from dataclasses import dataclass, field
import json
import math
import re
import unicodedata
from pathlib import Path
from collections import defaultdict

BASE_FILES = ("kb_udgivelsesindeks.geojson", "kb_landereferencer.geojson")
REVIEW_FILES = ("kb_forslag_steder.geojson", "kb_forslag_omraader.geojson", "kb_forslag_lande.geojson")
OBJECT = re.compile(r"object[0-9]+\Z")
RATIO = re.compile(r"(?<!\d)1\s*[:/]\s*(\d{1,3}(?:[.\u00a0\u202f ,]\d{3})+|\d+)(?!\d)")

def norm(value):
    return " ".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())

def text(value):
    if isinstance(value, list):
        return " | ".join(str(x) for x in value if x is not None)
    return str(value or "")

FREE_RIGHTS = "Materialet er fri af ophavsret"

def rights_text(value):
    # The KB MODS extraction can include a separate boolean flag besides
    # the actual human-readable copyright statement. Keep all statements.
    values = value if isinstance(value, list) else str(value or "").split(" | ")
    return " | ".join(str(x).strip() for x in values
                      if x is not None and str(x).strip() and norm(x) not in {"true","false"})

def free_rights(value):
    return value.strip() == FREE_RIGHTS

def publication_year(value):
    # First four-character year; '?' in an uncertain year is a zero.
    match = re.search(r"(?<![0-9?])([0-9][0-9?]{3})(?![0-9])", str(value or ""))
    return int(match.group(1).replace("?", "0")) if match else None

def danish_key(value):
    # Danish alphabetical ordering after z: æ, ø, å. Accent-insensitive otherwise.
    s = norm(value)
    return "".join({"æ":"{a","ø":"{b","å":"{c"}.get(c,
        "".join(a for a in unicodedata.normalize("NFKD",c) if not unicodedata.combining(a))) for c in s)

def in_expanded_view(x,y,width,height,searching=False):
    # 50% added on *each side* by default. Search has 10× width and height in total.
    margin = 4.5 if searching else 0.5
    return -margin*width <= x <= (1+margin)*width and -margin*height <= y <= (1+margin)*height

def sort_results(rows, order="relevance", descending=False):
    if order=="relevance":
        return rows
    def value(row):
        r=row[0]
        if order=="date":return publication_year(r.date)
        if order=="title":return danish_key(r.title) or None
        if order=="scale":return min(r.scales) if r.scales else None
        return None
    # Stable ties and unknown values always last, even in descending order.
    known=[(value(row),row) for row in rows if value(row) is not None]
    unknown=[row for row in rows if value(row) is None]
    known.sort(key=lambda pair:pair[0], reverse=descending)
    return [row for _,row in known]+unknown

def valid_scale(value):
    if isinstance(value, bool):
        return None
    try:
        v = float(value)
        return int(v) if math.isfinite(v) and 1 <= v <= 1_000_000_000 and v.is_integer() else None
    except (ValueError, TypeError, OverflowError):
        return None

def denominators(row):
    # All explicit ratios in scale field, then canonical value from the extractor,
    # then explicit title ratios only. No guessed numerical scale.
    def ratios(values):
        return {v for s in values for m in RATIO.finditer(str(s))
                if (v := valid_scale(re.sub(r"\D", "", m.group(1)))) is not None}
    values = row.get("scale_text") or []
    if not isinstance(values, list):
        values = [values]
    result = ratios(values)
    if not result:
        v = valid_scale(row.get("scale_denominator"))
        if v:
            result = {v}
    if not result:
        result = ratios([row.get("title", "")] + (row.get("alternative_titles") or []))
    return sorted(result)

def ratio_string(n):
    return "1:" + f"{round(n):,}".replace(",", ".")

# Ranges describe useful *canvas* scale, not a reconstruction of nominal scale.
DETAIL = {
    "sted": (1, 1_000_000, "Sted"),
    "lokalt": (1, 250_000, "Lokalt kort"),
    "omraade": (5_000, 6_000_000, "Område"),
    "region": (50_000, 20_000_000, "Større område"),
    "land": (500_000, 150_000_000, "Land"),
    "kontinent": (2_000_000, float("inf"), "Kontinent / ocean"),
}
@dataclass(frozen=True)
class Reference:
    lon: float
    lat: float
    kind: str
    place: str
    country: str
    review: bool
    code: str
    explanation: str
    source: str = ""

@dataclass
class Record:
    id: str
    title: str
    date: str
    geographic: str
    topics: str
    thumbnail: str
    url: str
    scales: list
    scale_text: str
    genre: str
    refs: list = field(default_factory=list)
    search: str = ""
    creators: str = ""
    rights: str = ""
    image: str = ""

def reference_kind(p, filename):
    tag = p.get("review_niveau") or p.get("reference_niveau") or ""
    fc = str(p.get("feature_code") or "").upper()
    if tag == "land" or "landereferencer" in filename or "forslag_lande" in filename or fc.startswith("PCL"):
        return "land"
    if fc in {"CONT", "OCN"}:
        return "kontinent"
    if tag == "kvarter" or str(p.get("source_kind") or "") == "kbh_kvarter":
        return "lokalt"
    if tag in {"omraade", "administrativt_omraade"} or "forslag_omraader" in filename or p.get("status") == "entydig_omraade":
        if fc in {"SEA", "ADM1", "RGN"}:
            return "region"
        return "omraade"
    return "sted"

def fallback_kind(ref, rec):
    if ref.kind != "sted":
        return ref.kind
    # Genre/title/subject may refine a *local* reference. They cannot refine a land or region.
    s = norm(" ".join((rec.title, rec.topics, rec.genre)))
    if re.search(r"\b(matrikelkort|matrikelplan|car[r]?é.planer|kvarter|bygningsplan|grundplan|grundrids|grundtrÿß|sognekort|landsbykort)\b", s):
        return "lokalt"
    return ref.kind

def read_catalog(catalog_file, base_dir, review_dir=None):
    raw = json.loads(Path(catalog_file).read_text(encoding="utf-8-sig"))
    if not isinstance(raw, list):
        raise ValueError("Kataloget skal være listen kb_kort.json fra fuldskalaforsøget.")
    cards = {}
    for r in raw:
        kid = r.get("kb_id")
        if not isinstance(kid, str) or not OBJECT.fullmatch(kid):
            continue
        cards[kid] = Record(kid,text(r.get("title")) or kid,text(r.get("dates")),text(r.get("geographic")),
                            text(r.get("topics")),text(r.get("thumbnail_uri")),text(r.get("catalog_url")),
                            denominators(r),text(r.get("scale_text")),text(r.get("genre")),
                            creators=text(r.get("creators")), rights=rights_text(r.get("rights")),
                            image=text(r.get("image_uri")))
    file_list = []
    for path in (Path(base_dir),):
        for name in BASE_FILES:
            f=path/name
            if f.is_file(): file_list.append((f, False))
        if not (path/BASE_FILES[0]).is_file():
            raise ValueError("Find ikke kb_udgivelsesindeks.geojson i den valgte matchmappe.")
    if review_dir:
        for name in REVIEW_FILES:
            f = Path(review_dir)/name
            if not f.is_file():
                raise ValueError(f"Den valgte forslagmappe mangler {name}.")
            file_list.append((f, True))
    seen = defaultdict(set)
    ignored=0
    for f, proposal in file_list:
        geo=json.loads(f.read_text(encoding="utf-8-sig"))
        if geo.get("type")!="FeatureCollection":
            raise ValueError(f"{f.name} er ikke en GeoJSON FeatureCollection.")
        for ft in geo["features"]:
            p=ft.get("properties") or {}
            kid=p.get("kb_id")
            if kid not in cards:
                ignored+=1
                continue
            g=ft.get("geometry") or {}
            coords=[g.get("coordinates")] if g.get("type")=="Point" else g.get("coordinates") if g.get("type")=="MultiPoint" else []
            kind=reference_kind(p,f.name)
            for xy in coords or []:
                try:
                    lon,lat=float(xy[0]),float(xy[1])
                except (ValueError,TypeError,IndexError):
                    continue
                if not (-180 <= lon <= 180 and -90 <= lat <= 90):continue
                key=(round(lon,7),round(lat,7),kind)
                if key in seen[kid]:
                    continue
                seen[kid].add(key)
                cards[kid].refs.append(Reference(lon,lat,kind,text(p.get("gazetteer_name")),
                   text(p.get("landekode")),proposal,text(p.get("feature_code")),text(p.get("review_bemaerkning") or p.get("reference_bemaerkning")),text(p.get("source_layer") or p.get("source_kind"))))
    for r in cards.values():
        r.search = norm(" ".join([r.title, r.date, r.geographic,r.topics,r.id,r.genre,r.creators] + [ref.place for ref in r.refs]))
    return [r for r in cards.values() if r.refs], {"catalogue":len(cards),"with_scale":sum(bool(r.scales) for r in cards.values()),"unknown_ids":ignored,
                                                  "geo_files":len(file_list),"has_countries":(Path(base_dir)/BASE_FILES[1]).is_file()}

def select(cards, inside, scale, query="", mode="auto", proposals=True, center_distance=None):
    """inside(ref) is a canvas CRS extent test supplied by the UI.
    Results are unique per KB ID, ranked by explicit scale, then fallback precision.
    """
    s=max(1.,float(scale))
    terms=norm(query).split()
    results=[]
    for r in cards:
        if terms and not all(term in r.search for term in terms):
            continue
        active=[ref for ref in r.refs if proposals or not ref.review]
        if mode!="all":
            refined={ref.country for ref in active if ref.kind not in {"land","kontinent"} and ref.country}
            active=[ref for ref in active if not (ref.kind=="land" and ref.country in refined)]
        local=[ref for ref in active if inside(ref)]
        if not local:continue
        if mode!="all":
            # coarse navigation points cannot be assumed to locate detailed maps
            local=[ref for ref in local if ref.kind not in {"land","kontinent"} or s >= DETAIL[ref.kind][0]]
        if not local:continue
        hits=[d for d in r.scales if s/10 <= d <= s*10]
        if mode!="all":
            if r.scales and not hits:continue
            if not r.scales:
                if mode=="known":continue
                local=[ref for ref in local if DETAIL[fallback_kind(ref,r)][0]<=s<=DETAIL[fallback_kind(ref,r)][1]]
                if not local:continue
        rank={"lokalt":0,"sted":1,"omraade":2,"region":3,"land":4,"kontinent":5}
        closest=min((abs(math.log10(d/s)) for d in hits),default=3.)
        preferred=min(local,key=lambda ref:(rank[fallback_kind(ref,r)],ref.review,center_distance(ref) if center_distance else 0))
        result_key=(0 if hits else 1 if not r.scales else 2,closest,rank[fallback_kind(preferred,r)],preferred.review,
                    center_distance(preferred) if center_distance else 0,norm(r.title),r.id)
        results.append((result_key,r,preferred))
    results.sort(key=lambda t:t[0])
    return [(r,ref) for _,r,ref in results]
