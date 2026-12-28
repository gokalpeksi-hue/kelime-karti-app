"""iPhone'daki a-Shell için: pbpaste | python3 fb.py"""
import re
import sys
from urllib.parse import parse_qs, urlsplit

import yt_dlp

metin = " ".join(sys.argv[1:]) or sys.stdin.read()
m = re.search(r"https?://(?:[\w-]+\.)*(?:facebook\.com|fb\.watch|fb\.com)/[^\s\"'<>]*", metin)
if not m:
    sys.exit("Panoda Facebook linki yok. Önce videonun linkini kopyala.")
url = m[0]
secenek = {"format": "b", "outtmpl": "%(id)s.%(ext)s", "noplaylist": True,
           "allowed_extractors": ["facebook.*"], "quiet": True, "no_warnings": True, "progress": True}
try:
    with yt_dlp.YoutubeDL(secenek) as ydl:
        if "/share/" in url or "facebook.com/" not in url:  # kısa linki asıl adrese çevir
            url = ydl.urlopen(url).url
            if urlsplit(url).path.startswith("/login"):
                url = parse_qs(urlsplit(url).query).get("next", [url])[0]
        bilgi = ydl.extract_info(url)
        videolar = [d["filepath"] for v in (bilgi.get("entries") or [bilgi])
                    for d in v.get("requested_downloads") or []]
except Exception as e:
    sys.exit(f"\nİndirilemedi. Video gizli, silinmiş ya da giriş istiyor olabilir.\n{str(e)[:200]}")
print("\nİndi:", *(re.split(r"[\\/]", v)[-1] for v in videolar))
