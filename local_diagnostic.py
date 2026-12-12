"""Probe existing inventory locally; never modify playlists or publish URLs."""
import concurrent.futures
import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
import datetime

def check(row):
    result = {"id": row.get("id"), "name": row.get("name"), "cloud_status": row.get("status"), "status": "unverified"}
    url = row.get("url", "")
    if urlsplit(url).scheme not in ("http", "https"):
        return result
    try:
        p = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "http,https,tcp,tls,crypto", "-rw_timeout", "12000000", "-show_streams", "-of", "json", url], capture_output=True, text=True, timeout=20)
        if p.returncode:
            result["status"] = next((f"http_{code}" for code in (401,403,404,429,451,503) if str(code) in p.stderr), "probe_failed")
            return result
        streams = json.loads(p.stdout).get("streams", [])
        result.update(height=max((s.get("height",0) for s in streams if s.get("codec_type")=="video"),default=0), audio=any(s.get("codec_type")=="audio" for s in streams))
        result["status"] = "ok" if result["height"] and result["audio"] else "missing_audio_or_video"
    except subprocess.TimeoutExpired:
        result["status"] = "timeout"
    except (OSError, ValueError):
        result["status"] = "probe_failed"
    return result

def main():
    if not shutil.which("ffprobe"):
        raise SystemExit("Install ffmpeg first.")
    inventory = json.loads(Path(__file__).with_name("output").joinpath("inventory.json").read_text())
    rows = [r for g in inventory for r in g.get("variants", [])]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = []
        for i, result in enumerate(pool.map(check, rows), 1):
            results.append(result)
            print(f"{i}/{len(rows)} {result['name']}: {result['status']}", flush=True)
    report = {"timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "results": results}
    Path("local-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print("Saved local-report.json (no stream URLs or IP addresses).")

if __name__ == "__main__":
    main()
