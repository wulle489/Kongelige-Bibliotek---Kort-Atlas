"""Portable, versioned data file and self-contained test ZIP. No external dependencies."""
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import gzip
import json
import math
import os
import tempfile

from .catalog import Record, Reference, OBJECT, DETAIL, norm, valid_scale

FILE_NAME="kb_katalog.json.gz"
FORMAT="kb-kort-atlas"
SCHEMA=1
MAX_UNCOMPRESSED=160*1024*1024
RECORD_FIELDS=tuple(f.name for f in fields(Record) if f.name not in {"refs","search"})
REF_FIELDS=tuple(f.name for f in fields(Reference))
CREDITS=[
    {"source":"Det Kgl. Bibliotek, Digitale samlinger – Kort & Atlas","url":"https://digitalesamlinger.kb.dk/"},
    {"source":"Klimadatastyrelsen – Danske Stednavne og øvrige frie geografiske data (CC BY 4.0)","url":"https://datafordeler.dk/vejledning/brugervilkaar/kds-geografiske-data/"},
    {"source":"GeoNames (CC BY)","url":"https://www.geonames.org/"},
    {"source":"Redaktionel geografisk kvalificering; eventuelle lokalt tilføjede stednavnelag","url":""},
]

def payload(cards,info):
    return {"format":FORMAT,"schema":SCHEMA,
            "created_utc":datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "credits":CREDITS,"info":dict(info),"records":[
                {**{k:getattr(r,k) for k in RECORD_FIELDS},
                 "refs":[[getattr(p,k) for k in REF_FIELDS] for p in r.refs]} for r in cards]}

def packed_bytes(cards,info):
    if not cards:
        raise ValueError("Ingen kort med geografiske referencer at eksportere.")
    raw=json.dumps(payload(cards,info),ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")
    if len(raw)>MAX_UNCOMPRESSED:
        raise ValueError("Kataloget er for stort til denne version.")
    return gzip.compress(raw,compresslevel=6,mtime=0)

def atomic_write(path,write):
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix="kb-",suffix=".tmp",dir=str(path.parent))
    os.close(fd)
    try:
        write(Path(tmp))
        os.replace(tmp,path)
    finally:
        try:os.unlink(tmp)
        except FileNotFoundError:pass

def write_catalog(path,cards,info):
    data=packed_bytes(cards,info)
    atomic_write(path,lambda p:p.write_bytes(data))
    return len(data)

def read_catalog_pack(path):
    with gzip.open(path,"rb") as f:
        raw=f.read(MAX_UNCOMPRESSED+1)
    if len(raw)>MAX_UNCOMPRESSED:raise ValueError("Kataloget er for stort.")
    obj=json.loads(raw)
    if not isinstance(obj,dict) or obj.get("format")!=FORMAT or obj.get("schema")!=SCHEMA:
        raise ValueError("Ukendt katalogformat eller version.")
    records=obj.get("records")
    if not isinstance(records,list) or not records:raise ValueError("Kataloget er tomt.")
    cards=[]
    seen=set()
    for r in records:
        if not isinstance(r,dict) or not isinstance(r.get("id"),str) or not OBJECT.fullmatch(r["id"]) or r["id"] in seen:
            raise ValueError("Ugyldigt eller gentaget KB-id.")
        seen.add(r["id"])
        for k in RECORD_FIELDS:
            if k=="scales":continue
            if not isinstance(r.get(k),str):raise ValueError("Ugyldigt metadatafelt: "+k)
        if not isinstance(r.get("scales"),list) or any(valid_scale(v) is None for v in r["scales"]):
            raise ValueError("Ugyldig målestok.")
        refs=[]
        if not isinstance(r.get("refs"),list):raise ValueError("Ugyldige geografiske referencer.")
        for row in r["refs"]:
            if not isinstance(row,list) or len(row)!=len(REF_FIELDS):raise ValueError("Ugyldig geografisk reference.")
            p=Reference(*row)
            if (not isinstance(p.lon,(float,int)) or not isinstance(p.lat,(float,int))
                or not math.isfinite(p.lon) or not math.isfinite(p.lat) or not -180<=p.lon<=180 or not -90<=p.lat<=90
                or p.kind not in DETAIL or not isinstance(p.review,bool)
                or any(not isinstance(getattr(p,k),str) for k in ("kind","place","country","code","explanation","source"))):
                raise ValueError("Ugyldig geografisk reference.")
            refs.append(p)
        if not refs:raise ValueError("Kort mangler geografisk reference.")
        data={k:r[k] for k in RECORD_FIELDS}
        data["scales"]=[valid_scale(v) for v in data["scales"]]
        card=Record(**data,refs=refs)
        card.search=norm(" ".join([card.title,card.date,card.geographic,card.topics,card.id,
                                  card.genre,card.creators]+[p.place for p in refs]))
        cards.append(card)
    info=obj.get("info") if isinstance(obj.get("info"),dict) else {}
    info={**info,"catalogue":max(len(cards),int(info.get("catalogue",len(cards)))),
          "with_scale":int(info.get("with_scale",sum(bool(c.scales) for c in cards))),
          "unknown_ids":int(info.get("unknown_ids",0)),"geo_files":int(info.get("geo_files",0)),
          "has_countries":bool(info.get("has_countries",True)),"created_utc":str(obj.get("created_utc",""))}
    return cards,info

def write_plugin_pack(path,cards,info,plugin_dir=None):
    """Build a clean plugin ZIP with all referenced cards, but no images or credentials."""
    plugin_dir=Path(plugin_dir or Path(__file__).parent)
    data=packed_bytes(cards,info)
    files=("__init__.py","plugin.py","catalog.py","distribution.py","metadata.txt","README.txt","DATA_SOURCES.txt","icon.svg")
    def write(tmp):
        with ZipFile(tmp,"w",ZIP_DEFLATED,compresslevel=6) as z:
            for name in files:
                z.write(plugin_dir/name,"kb_kortpanel/"+name)
            for name in ("LICENSE","LICENSE.txt","COPYING"):
                if (plugin_dir/name).is_file():z.write(plugin_dir/name,"kb_kortpanel/"+name)
            # Already compressed: do not recompress.
            z.writestr("kb_kortpanel/"+FILE_NAME,data,compress_type=0)
        with ZipFile(tmp) as z:
            if z.testzip() is not None:raise ValueError("Den byggede ZIP er ikke gyldig.")
    atomic_write(path,write)
    return Path(path).stat().st_size
