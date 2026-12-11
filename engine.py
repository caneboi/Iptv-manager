import concurrent.futures
import xml.etree.ElementTree as ET
import datetime
import gzip
import io
import unicodedata
import json
import re
import subprocess
import urllib.request
from pathlib import Path
from fractions import Fraction

def parse(body, source):
    pending = None
    for line in body.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF:"):
            parts = re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)', line, maxsplit=1)
            if len(parts) != 2:
                pending = None
                continue
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', parts[0]))
            pending = dict(name=parts[1].strip(), id=attrs.get("tvg-id",""),
                           logo=attrs.get("tvg-logo",""), greek=source.get("greek",False),
                           category=source.get("category","Greek national"),
                           source=source["name"])
        elif line.startswith(("https://","http://")) and pending:
            yield dict(pending, url=line)
            pending = None

def probe(row, timeout):
    try:
        p = subprocess.run(["ffprobe","-v","error","-rw_timeout",str(timeout*1000000),
                            "-select_streams","v","-show_streams","-of","json",row["url"]],
                           capture_output=True,text=True,timeout=timeout)
        streams = json.loads(p.stdout)["streams"]
        v = max(streams,key=lambda s:s.get("height",0))
        fps = float(Fraction(v.get("avg_frame_rate","0/1"))) if v.get("avg_frame_rate") not in (None,"0/0") else 0
        return dict(row,status="ok",height=v.get("height",0),width=v.get("width",0),
                    fps=fps,codec=v.get("codec_name",""),bitrate=int(v.get("bit_rate") or 0))
    except (ValueError, KeyError, OSError, subprocess.TimeoutExpired, ZeroDivisionError):
        return dict(row,status="unverified",height=0,fps=0,bitrate=0)

def group(rows, cfg):
    groups = {}
    for row in rows:
        key = row["id"].split("@")[0].casefold() or row["name"].casefold()
        groups.setdefault(key,[]).append(row)
    result = []
    for key, variants in sorted(groups.items()):
        variants.sort(key=lambda x:(x["status"]=="ok",x["height"],x["fps"],x["bitrate"]),reverse=True)
        greek = any(v["greek"] for v in variants)
        eligible = [v for v in variants if v["status"]=="ok" and
                    (v["height"]>=cfg["minimum_height"] or (greek and cfg["keep_greek_below_minimum"]))]
        result.append(dict(id=key,greek=greek,primary=eligible[0] if eligible else None,variants=variants))
    return result

def playlist(rows, epg_url=""):
    lines = [f'#EXTM3U x-tvg-url="{epg_url}"' if epg_url else "#EXTM3U"]
    def clean(s):
        return str(s).replace('"',"").replace("\n","").replace("\r","")
    for row in rows:
        lines.extend([f'#EXTINF:-1 tvg-id="{clean(row.get("epg_id", row["id"]))}" tvg-logo="{clean(row["logo"])}" group-title="{clean(row["category"])}",{clean(row["name"])}',row["url"]])
    return "\n".join(lines)+"\n"

def match_epg(rows, url, greek_only=True):
    if not url:
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent":"IPTV-Manager/1.0"})
        with urllib.request.urlopen(req, timeout=30) as response:
            data = response.read(30_000_001)
        if len(data) > 30_000_000:
            raise ValueError("Guide too large")
        if data.startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as guide:
                data = guide.read(30_000_001)
            if len(data) > 30_000_000:
                raise ValueError("Expanded guide too large")
        root = ET.fromstring(data)
        now = datetime.datetime.now(datetime.timezone.utc)
        active = set()
        for p in root.findall("programme"):
            try:
                stop = datetime.datetime.strptime(p.get("stop",""), "%Y%m%d%H%M%S %z")
                if stop > now:
                    active.add(p.get("channel"))
            except ValueError:
                continue
        def norm(s):
            s = unicodedata.normalize("NFKD", s.casefold())
            s = "".join(c for c in s if not unicodedata.combining(c))
            s = re.sub(r"\b(?:hd|sd|fhd|uhd|tv|channel)\b", "", s)
            return re.sub(r"[^\w]", "", s)
        aliases = {}
        for ch in root.findall("channel"):
            cid = ch.get("id","")
            if cid not in active:
                continue
            for name in [cid] + [n.text or "" for n in ch.findall("display-name")]:
                aliases.setdefault(norm(name),set()).add(cid)
        print("EPG active guide channels:", [(ch.get("id"), [n.text for n in ch.findall("display-name")]) for ch in root.findall("channel") if ch.get("id") in active])
        matched = 0
        for row in rows:
            if greek_only and not row["greek"]:
                continue
            base = row["id"].split("@")[0]
            name = re.sub(r"\s*\(\d{3,4}p\)", "", row["name"])
            name = re.sub(r"\[[^\]]*\]", "", name).strip()
            known = {
                "alphatv.gr": ["Alpha", "ΑΛΦΑ", "Alpha TV"],
                "ant1.gr": ["ANT1", "ΑΝΤ1", "Antenna"],
                "starchannel.gr": ["Star", "STAR CHANNEL"],
                "megatv.gr": ["Mega", "MEGA CHANNEL"],
                "skai.gr": ["SKAI", "ΣΚΑΪ"],
                "openbeyond.gr": ["OPEN", "OPEN BEYOND"],
                "opentv.gr": ["OPEN", "OPEN BEYOND"],
                "ert1.gr": ["ERT1", "ΕΡΤ1", "ΕΡΤ 1"],
                "ert2.gr": ["ERT2", "ΕΡΤ2", "ΕΡΤ 2", "ΕΡΤ2 ΣΠΟΡ"],
                "ert3.gr": ["ERT3", "ΕΡΤ3", "ΕΡΤ 3"],
                "ertnews.gr": ["ERT NEWS", "ΕΡΤ NEWS"],
                "ertworld.gr": ["ERT WORLD", "ΕΡΤ WORLD"],
                "vouli.gr": ["ΒΟΥΛΗ", "Vouli", "Βουλή Τηλεόραση"],
                "hellenicparliamenttv.gr": ["ΒΟΥΛΗ TV"],

                "skaitv.gr": ["SKAI"],
                "maktv.gr": ["ΜΑΚΕΔΟΝΙΑ TV", "MAK TV", "Makedonia TV"],
            }
            keys = [base, base.removesuffix(".gr"), name] + known.get(base.casefold(), [])
            candidates = set().union(*(aliases.get(norm(k),set()) for k in keys))
            # HD and SD simulcasts share the same verified broadcaster code.
            if len(candidates) == 2:
                sd = next((x for x in candidates if x.startswith("digea-sd-")), "")
                hd = next((x for x in candidates if x.startswith("digea-hd-")), "")
                if sd and hd and sd.removeprefix("digea-sd-") == hd.removeprefix("digea-hd-"):
                    candidates = {hd if row["height"] >= 720 else sd}
            if len(candidates) == 1:
                row["epg_id"] = next(iter(candidates))
                print(f"EPG match: {base} -> {row['epg_id']}")
                matched += 1
        print(f"EPG: {matched} matched channels, {len(active)} channels with upcoming programmes")
        return url if matched else ""
    except (OSError, EOFError, ValueError, ET.ParseError) as e:
        print("EPG unavailable:", e)
        return ""

def evaluate_epg_sources(rows, sources):
    """Probe candidate guides without publishing or changing production IDs."""
    for source in sources:
        if not source.get("url", "").startswith("https://"):
            continue
        copies = [dict(r) for r in rows]
        for row in copies:
            row.pop("epg_id", None)
        match_epg(copies, source["url"], greek_only=source.get("greek_only", True))
        matches = [r["id"] for r in copies if r.get("epg_id")]
        print(f"EPG candidate {source.get('name', 'unnamed')}: {len(matches)} matches; redistribution approved={source.get('redistribution_approved', False)}")
        print("EPG candidate matched IDs:", matches)

def main():
    cfg=json.loads(Path("config.json").read_text())
    prefs=json.loads(Path("preferences.json").read_text())
    metadata={}
    try:
        with urllib.request.urlopen("https://iptv-org.github.io/api/channels.json",timeout=30) as response:
            metadata={x["id"].casefold():x for x in json.load(response)}
    except (OSError,ValueError,KeyError) as e:
        print("Metadata unavailable:",e)
    rows=[]
    for source in cfg["sources"]:
        with urllib.request.urlopen(source["url"],timeout=30) as response:
            body=response.read(10_000_000).decode("utf-8-sig")
        entries=list(parse(body,source))
        rows.extend(entries[:source.get("limit",len(entries))])
    # Broadcaster/CDN candidates: publish only after the normal stream probe.
    for cid, name, url in [
        ("ERT1.gr", "ERT1", "https://ertflix.s.llnwi.net/ertlive/ert1/default/index.m3u8"),
        ("ERT2.gr", "ERT2 Sport", "https://ertflix.s.llnwi.net/ertlive/ert2/default/index.m3u8"),
        ("ERT3.gr", "ERT3", "https://ertflix.s.llnwi.net/ertlive/ert3/default/index.m3u8"),
        ("MegaTV.gr", "MEGA", "https://vod.megatv.com/live/megachannel/playlist.m3u8"),
        ("ANT1.gr", "ANT1", "https://mcdn.antennaplus.gr/live/media0/Ant1/HLS/Ant1.m3u8"),
        ("MakTV.gr", "Makedonia TV", "https://live.makedoniatv.gr/makedonia/live/playlist.m3u8"),
        ("SkaiTV.gr", "Skai TV", "https://stream.skai.gr/hls/skai.m3u8"),
        ("OpenTV.gr", "Open TV", "https://stream.open.tv/open/live/playlist.m3u8"),
    ]:
        rows.append(dict(id=cid,name=name,url=url,logo="",greek=True,category="Greek national",source="Broadcaster endpoint candidate"))
    unique={}
    for row in rows:
        key=(row["id"] or row["name"],row["url"])
        if key not in unique or row["greek"]:
            unique[key]=row
    with concurrent.futures.ThreadPoolExecutor(max_workers=cfg["workers"]) as pool:
        checked=list(pool.map(lambda row:probe(row,cfg["probe_timeout_seconds"]),unique.values()))
    for row in checked:
        m=metadata.get(row["id"].split("@")[0].casefold(),{})
        row["country"]=m.get("country") or ""
        row["languages"]=m.get("languages") or []
        if row["greek"] and m.get("broadcast_area") and any(a.startswith(("s/","c/")) for a in m["broadcast_area"]):
            row["category"]="Greek regional"
    inventory=group(checked,cfg)
    for g in inventory:
        if g["id"] in prefs.get("excluded_ids",[]):
            g["primary"]=None
            g["excluded"]=True
    primary=[g["primary"] for g in inventory if g["primary"]]
    primary.sort(key=lambda r:(not r["greek"],r["category"],r["name"].casefold()))
    for r in primary:
        r["name"]=re.sub(r"\s*\(\d{3,4}p\)","",r["name"])+f' ({r["height"]}p)'
    if not primary:
        raise RuntimeError("No verified channels; refusing to publish empty playlists")
    out=Path("output")
    out.mkdir(exist_ok=True)
    epg_url = match_epg(primary, prefs.get("epg_url",""))
    evaluate_epg_sources(primary, prefs.get("epg_candidates", [{"name":"Open-EPG Greece","url":"https://www.open-epg.com/files/greece.xml.gz","greek_only":True},{"name":"EPG.pw UK","url":"https://epg.pw/xmltv/epg_GB.xml.gz","greek_only":False},{"name":"EPG.pw US","url":"https://epg.pw/xmltv/epg_US.xml.gz","greek_only":False}]))
    (out/"inventory.json").write_text(json.dumps(inventory,ensure_ascii=False,indent=2))
    for name, entries in [("main",primary),("fhd",[r for r in primary if r["height"]>=1080]),("uhd",[r for r in primary if r["height"]>=2160])]:
        (out/(name+".m3u")).write_text(playlist(entries,epg_url),encoding="utf-8")
    print(f"Checked {len(checked)} streams; selected {len(primary)} channels")

if __name__=="__main__":
    main()
