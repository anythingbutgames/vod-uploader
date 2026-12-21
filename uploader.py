"""Twitch VOD -> YouTube uploader.

Runs on GitHub Actions. Each run:
  1. Lists the channel's past broadcasts on Twitch.
  2. Picks the oldest finished VOD that is newer than `start_date` and not uploaded yet.
  3. Downloads it, uploads it to YouTube, and records it in uploaded.json.

Settings live in settings.yml. Secrets come from environment variables:
  GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN

Usage:
  python uploader.py check             # prints whether there is work to do (for the workflow)
  python uploader.py run               # uploads one VOD
  python uploader.py test <twitch url> # uploads that one VOD as Private, not recorded
"""

import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
import yt_dlp

HERE = Path(__file__).resolve().parent
STATE_FILE = HERE / "uploaded.json"
SETTINGS_FILE = HERE / "settings.yml"
DOWNLOAD_DIR = Path(os.environ.get("VOD_DOWNLOAD_DIR", "/tmp/vods"))
MAX_TRIES = 3  # give up on a VOD after this many failed runs


# ---------------------------------------------------------------- settings / state

def load_settings():
    s = yaml.safe_load(SETTINGS_FILE.read_text(encoding="utf-8")) or {}
    s.setdefault("privacy", "public")
    s.setdefault("timezone", "America/New_York")
    s.setdefault("date_format", "%B %-d, %Y")
    s.setdefault("title_template", "{title}")
    s.setdefault("description_template", "{title}\n\nStreamed live on Twitch: {twitch_url}")
    s.setdefault("tags", [])
    s.setdefault("category_id", "26")
    s.setdefault("max_height", 1080)
    s.setdefault("made_for_kids", False)
    s.setdefault("start_date", "")
    if not s.get("twitch_channel"):
        sys.exit("settings.yml: twitch_channel is missing")
    if str(s["privacy"]) not in ("public", "unlisted", "private"):
        sys.exit("settings.yml: privacy must be public, unlisted or private")
    return s


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"uploaded": {}, "failures": {}}


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def parse_start_date(settings):
    raw = str(settings.get("start_date") or "").strip()
    if not raw:
        return None
    tz = ZoneInfo(settings["timezone"])
    try:
        d = dt.date.fromisoformat(raw)
    except ValueError:
        sys.exit(f"settings.yml: start_date '{raw}' should look like 2027-01-31")
    return dt.datetime(d.year, d.month, d.day, tzinfo=tz).timestamp()


# ---------------------------------------------------------------- twitch

def ydl(extra=None):
    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    opts.update(extra or {})
    return yt_dlp.YoutubeDL(opts)


def channel_is_live(channel):
    try:
        with ydl() as y:
            info = y.extract_info(f"https://www.twitch.tv/{channel}", download=False)
        return bool(info and info.get("is_live"))
    except yt_dlp.utils.DownloadError:
        return False  # yt-dlp errors when the channel is offline


def list_vod_ids(channel):
    url = f"https://www.twitch.tv/{channel}/videos?filter=archives&sort=time"
    with ydl({"extract_flat": True}) as y:
        info = y.extract_info(url, download=False)
    ids = []
    for e in info.get("entries") or []:
        if e and e.get("id"):
            ids.append(e["id"] if e["id"].startswith("v") else "v" + e["id"])
    return ids  # newest first


def vod_info(vod_id):
    with ydl() as y:
        return y.extract_info(f"https://www.twitch.tv/videos/{vod_id.lstrip('v')}", download=False)


def find_next_vod(settings, state):
    """Return the info dict of the next VOD to upload, or None."""
    start_ts = parse_start_date(settings)
    if start_ts is None:
        print("start_date is empty in settings.yml, so automatic uploads are off.")
        return None
    channel = settings["twitch_channel"]
    live = channel_is_live(channel)
    ids = list_vod_ids(channel)
    print(f"Found {len(ids)} past broadcasts on Twitch. Channel live right now: {live}")

    candidates = []
    for i, vid in enumerate(ids):
        if vid in state["uploaded"]:
            continue
        if state["failures"].get(vid, 0) >= MAX_TRIES:
            print(f"Skipping {vid}: failed {MAX_TRIES} times already.")
            continue
        if live and i == 0:
            print(f"Skipping {vid}: it's the stream happening right now.")
            continue
        info = vod_info(vid)
        ts = info.get("timestamp") or 0
        if ts < start_ts:
            break  # list is newest first, so everything after this is older too
        if info.get("is_live"):
            print(f"Skipping {vid}: Twitch is still processing it.")
            continue
        candidates.append(info)
    if not candidates:
        print("Nothing new to upload.")
        return None
    candidates.sort(key=lambda x: x.get("timestamp") or 0)  # oldest first
    nxt = candidates[0]
    print(f"Next up: {nxt['id']} '{nxt.get('title')}' ({len(candidates)} waiting)")
    return nxt


def download(info, settings):
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    h = int(settings["max_height"])
    opts = {
        "quiet": False,
        "noprogress": True,
        "format": f"best[height<={h}]/best",
        "outtmpl": str(DOWNLOAD_DIR / "%(id)s.%(ext)s"),
        # Keep Twitch's original .ts file: no remux, so no second copy on disk.
        "hls_use_mpegts": True,
        "fixup": "never",
        "concurrent_fragment_downloads": 8,
        "retries": 10,
        "fragment_retries": 20,
    }
    with yt_dlp.YoutubeDL(opts) as y:
        res = y.extract_info(info["webpage_url"], download=True)
        path = Path(y.prepare_filename(res))
    if not path.exists():
        matches = list(DOWNLOAD_DIR.glob(f"{info['id']}.*"))
        if not matches:
            raise RuntimeError("Download finished but the file is missing")
        path = matches[0]
    print(f"Downloaded {path.name}: {path.stat().st_size / 1e9:.2f} GB")
    return path


# ---------------------------------------------------------------- youtube

def youtube_client():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    missing = [k for k in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN") if not os.environ.get(k)]
    if missing:
        sys.exit("Missing GitHub secrets: " + ", ".join(missing))
    creds = Credentials(
        token=None,
        refresh_token=os.environ["GOOGLE_REFRESH_TOKEN"].strip(),
        client_id=os.environ["GOOGLE_CLIENT_ID"].strip(),
        client_secret=os.environ["GOOGLE_CLIENT_SECRET"].strip(),
        token_uri="https://oauth2.googleapis.com/token",
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def clean(text, limit):
    text = (text or "").replace("<", "").replace(">", "")
    encoded = text.encode("utf-8")
    if len(encoded) > limit:
        text = encoded[:limit].decode("utf-8", "ignore").rstrip()
    return text


def tidy_title(title):
    """Drop chat commands like !socials and leftover separators: 'Art | !discord !dono' -> 'Art'."""
    t = re.sub(r"(?<!\S)![A-Za-z0-9_]+", "", title)
    t = re.sub(r"\s{2,}", " ", t)
    # remove separators left empty, e.g. 'Art |  | date' or trailing ' |'
    for _ in range(3):
        t = re.sub(r"\s*([|•·\-–—/])\s*(?=[|•·\-–—/]|$)", "", t).strip()
        t = re.sub(r"^\s*[|•·\-–—/]\s*", "", t)
    return t.strip() or title.strip()


def build_metadata(info, settings, privacy):
    tz = ZoneInfo(settings["timezone"])
    when = dt.datetime.fromtimestamp(info.get("timestamp") or time.time(), tz)
    secs = int(info.get("duration") or 0)
    values = {
        "title": clean(tidy_title(info.get("title") or "Stream") if settings.get("remove_chat_commands", True) else (info.get("title") or "Stream"), 400),
        "date": when.strftime(settings["date_format"]),
        "channel": settings["twitch_channel"],
        "twitch_url": info.get("webpage_url") or "",
        "length": f"{secs // 3600}h {secs % 3600 // 60}m",
    }
    chapters = info.get("chapters") or []
    if len(chapters) > 1:
        lines = []
        for c in chapters:
            t = int(c.get("start_time") or 0)
            lines.append(f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d} {c.get('title') or ''}".strip())
        values["chapters"] = "\n".join(lines)
    else:
        values["chapters"] = ""
    title = clean(str(settings["title_template"]).format(**values), 400).strip()
    if len(title) > 100:  # YouTube's limit: shorten the stream title, keep the rest (like the date)
        room = max(10, len(values["title"]) - (len(title) - 100) - 1)
        title = clean(str(settings["title_template"]).format(**{**values, "title": values["title"][:room].rstrip() + "…"}), 400).strip()[:100]
    description = clean(str(settings["description_template"]).format(**values), 4900).strip()
    tags = [clean(str(t), 100) for t in settings["tags"] or []]
    return {
        "snippet": {
            "title": title or "Stream",
            "description": description,
            "tags": tags,
            "categoryId": str(settings["category_id"]),
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(settings["made_for_kids"]),
        },
    }


def upload(path, body, settings):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    yt = youtube_client()
    mime = "video/mp2t" if path.suffix == ".ts" else "video/mp4"
    media = MediaFileUpload(str(path), mimetype=mime, chunksize=64 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    print(f"Uploading to YouTube as {body['status']['privacyStatus']}: {body['snippet']['title']}")
    response, tries, last_pct = None, 0, -10
    while response is None:
        try:
            status, response = req.next_chunk()
            tries = 0
            if status and status.progress() * 100 >= last_pct + 10:
                last_pct = int(status.progress() * 100)
                print(f"  {last_pct}%")
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and tries < 8:
                tries += 1
                time.sleep(2 ** tries)
                continue
            raise
        except (ConnectionError, TimeoutError, OSError):
            if tries < 8:
                tries += 1
                time.sleep(2 ** tries)
                continue
            raise
    video_id = response["id"]
    print(f"Uploaded: https://youtu.be/{video_id}")
    if response.get("status", {}).get("uploadStatus") == "rejected":
        print("YouTube rejected the upload:", response["status"].get("rejectionReason"))
    return video_id


# ---------------------------------------------------------------- commands

def write_output(key, value):
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def cmd_check():
    settings, state = load_settings(), load_state()
    nxt = find_next_vod(settings, state)
    write_output("work", "yes" if nxt else "no")


def cmd_run():
    settings, state = load_settings(), load_state()
    info = find_next_vod(settings, state)
    if not info:
        return
    vid = info["id"]
    try:
        path = download(info, settings)
        body = build_metadata(info, settings, str(settings["privacy"]))
        yt_id = upload(path, body, settings)
    except Exception:
        state["failures"][vid] = state["failures"].get(vid, 0) + 1
        save_state(state)
        raise
    state["uploaded"][vid] = {
        "youtube": f"https://youtu.be/{yt_id}",
        "title": info.get("title"),
        "uploaded_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    state["failures"].pop(vid, None)
    save_state(state)
    path.unlink(missing_ok=True)


def cmd_test(url):
    settings = load_settings()
    m = re.search(r"videos/(\d+)", url or "")
    if not m:
        sys.exit("Give a Twitch video link like https://www.twitch.tv/videos/1234567890")
    info = vod_info("v" + m.group(1))
    path = download(info, settings)
    body = build_metadata(info, settings, "private")
    upload(path, body, settings)
    print("Test upload done. It's Private and was NOT added to uploaded.json.")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "check":
        cmd_check()
    elif cmd == "run":
        cmd_run()
    elif cmd == "test":
        cmd_test(sys.argv[2] if len(sys.argv) > 2 else "")
    else:
        sys.exit(__doc__)
