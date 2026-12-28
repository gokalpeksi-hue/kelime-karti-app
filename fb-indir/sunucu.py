#!/usr/bin/env python3
"""Facebook video indirici: linki alır, videoyu indirip Fotoğraflar'a kaydeder."""
import argparse
import ipaddress
import json
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import uuid
import webbrowser
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

import yt_dlp

BURASI = Path(__file__).resolve().parent
TARAYICI = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
IZINLI_MOTORLAR = [r"facebook.*"]
TURLER = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
          ".webm": "video/webm", ".mkv": "video/x-matroska"}

ayar = argparse.Namespace(klasor=None, cerez=None, anahtar=None)
isler = {}
sira = threading.Semaphore(2)  # aynı anda en fazla iki indirme


class Hata(Exception):
    """Kullanıcıya olduğu gibi gösterilebilen hata."""


# ---------- Link ----------

def facebook_mu(url):
    p = urlsplit(url)
    host = (p.hostname or "").lower()
    return p.scheme in ("http", "https") and any(
        host == a or host.endswith("." + a) for a in ("facebook.com", "fb.watch", "fb.com"))


def linki_bul(metin):
    """Paylaş menüsünden gelen metnin içindeki Facebook linkini ayıklar."""
    for aday in re.findall(r"https?://[^\s<>\"']+", metin or ""):
        if facebook_mu(aday):
            return aday
    aday = (metin or "").strip()
    if aday and not re.search(r"\s|://", aday) and facebook_mu("https://" + aday):
        return "https://" + aday
    raise Hata("Bu bir Facebook linki değil.")


class _Yonlendirme(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # yönlendirmeleri kendimiz, yalnızca Facebook içinde izliyoruz


def kisa_linki_coz(url):
    """fb.watch ve facebook.com/share linklerini asıl video adresine çevirir."""
    import certifi
    acici = urllib.request.build_opener(
        _Yonlendirme, urllib.request.HTTPSHandler(
            context=ssl.create_default_context(cafile=certifi.where())))
    for _ in range(6):
        p = urlsplit(url)
        if p.path.startswith("/login"):
            sonraki = parse_qs(p.query).get("next", [""])[0]
            if not facebook_mu(sonraki):
                raise Hata("Bu video giriş istiyor.")
            url = sonraki
            p = urlsplit(url)
        kisa = p.hostname.endswith(("fb.watch", "fb.com")) or p.path.startswith("/share/")
        if not kisa:
            return url
        try:
            acici.open(urllib.request.Request(url, headers={"User-Agent": TARAYICI}), timeout=20).close()
            return url
        except urllib.error.HTTPError as e:
            hedef = e.headers.get("Location")
            if e.code not in (301, 302, 303, 307, 308) or not hedef:
                raise Hata("Link açılamadı; video silinmiş ya da gizli olabilir.")
            url = urljoin(url, hedef)
            if not facebook_mu(url):
                raise Hata("Link Facebook dışına yönlendiriyor.")
        except urllib.error.URLError:
            raise Hata("Facebook'a ulaşılamadı. İnternet bağlantını kontrol et.")
    raise Hata("Link çözülemedi.")


# ---------- İndirme ----------

def ffmpeg_yolu():
    yol = shutil.which("ffmpeg")
    if yol:
        return yol
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def hatayi_cevir(e):
    m = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
    k = m.lower()
    if any(s in k for s in ("login", "log in", "cookies", "registered users", "private")):
        return "Bu video giriş istiyor ya da gizli. Çerez seçeneği için BENIOKU dosyasına bak."
    if "unsupported url" in k or "no suitable extractor" in k or "no video formats" in k:
        return "Bu linkte indirilebilir bir video bulunamadı."
    if any(s in k for s in ("timed out", "resolve", "connection", "network")):
        return "Facebook'a ulaşılamadı. İnternet bağlantını kontrol et."
    return "İndirilemedi: " + m.replace("ERROR: ", "")[:200]


def indir(url, ilerleme):
    """Videoyu geçici klasöre indirir; (dosya, yeni_mi) listesi döndürür."""
    yeni = set()
    parcalar = {}

    def kanca(d):
        bilgi = d.get("info_dict") or {}
        if d["status"] == "downloading":
            yeni.add(bilgi.get("id"))
            toplam = d.get("total_bytes") or d.get("total_bytes_estimate")
            if toplam:
                parcalar[d.get("filename")] = d.get("downloaded_bytes", 0) / toplam
                adet = len(bilgi.get("requested_formats") or []) or 1
                ilerleme(min(99, int(100 * sum(parcalar.values()) / max(adet, len(parcalar)))))
        elif d["status"] == "finished":
            yeni.add(bilgi.get("id"))

    ff = ffmpeg_yolu()
    secenek = {
        "outtmpl": str(ayar.klasor / "%(title).80B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        # Fotoğraflar uygulaması H.264/AAC MP4 ister; o yüzden önce bu biçim seçilir.
        "format": "bv*+ba/b" if ff else "b",
        "format_sort": ["vcodec:h264", "res", "acodec:aac"],
        "merge_output_format": "mp4",
        "noplaylist": True,
        "allowed_extractors": IZINLI_MOTORLAR,
        "progress_hooks": [kanca],
        "quiet": True, "no_warnings": True, "noprogress": True,
        "updatetime": False,
    }
    if ff:
        secenek["ffmpeg_location"] = ff
    if ayar.cerez:
        secenek["cookiesfrombrowser"] = (ayar.cerez,)
    with yt_dlp.YoutubeDL(secenek) as ydl:
        bilgi = ydl.extract_info(url, download=True)
    sonuc = []
    for v in (bilgi.get("entries") or [bilgi]):
        for d in (v or {}).get("requested_downloads") or []:
            sonuc.append((Path(d["filepath"]), v.get("id") in yeni))
    if not sonuc:
        raise Hata("Bu linkte indirilebilir bir video bulunamadı.")
    return sonuc


def fotograflara_ekle(dosya):
    """macOS'ta Fotoğraflar uygulamasına, diğerlerinde Resimler klasörüne ekler."""
    if sys.platform == "darwin":
        betik = ('on run argv\n'
                 'set f to POSIX file (item 1 of argv) as alias\n'
                 'tell application "Photos" to import {f} skip check duplicates no\n'
                 'end run')
        try:
            s = subprocess.run(["osascript", "-e", betik, str(dosya)],
                               capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            raise Hata("Fotoğraflar yanıt vermedi.")
        if s.returncode:
            raise Hata("Fotoğraflar'a eklenemedi. Sistem Ayarları › Gizlilik › Otomasyon iznini kontrol et.")
        return
    hedef = Path.home() / "Pictures" / "Facebook Videoları"
    try:
        hedef.mkdir(parents=True, exist_ok=True)
        if not (hedef / dosya.name).exists():
            shutil.copy2(dosya, hedef / dosya.name)
    except OSError as e:
        raise Hata(f"Resimler klasörüne kopyalanamadı: {e.strerror}")


def isi_yurut(is_, url):
    with sira:
        try:
            is_["durum"] = "indiriliyor"
            dosyalar = indir(kisa_linki_coz(url), lambda y: is_.update(yuzde=y))
            is_["dosyalar"] = [d.name for d, _ in dosyalar]
            yeniler = [d for d, yeni in dosyalar if yeni]
            is_["durum"] = "fotograf"
            try:
                for d in yeniler:
                    fotograflara_ekle(d)
                is_["not"] = "Fotoğraflar'a kaydedildi." if yeniler else "Bu videoyu az önce indirdin."
            except Hata as e:
                is_.update(eklenemedi=True, **{"not": f"Video indi ama eklenemedi. {e}"})
            is_.update(durum="bitti", yuzde=100)
        except Hata as e:
            is_.update(durum="hata", **{"not": str(e)})
        except Exception as e:
            is_.update(durum="hata", **{"not": hatayi_cevir(e)})


def inen_dosya(ad):
    """Yalnızca bu oturumda inen videolara erişim verir."""
    if not any(ad in i["dosyalar"] for i in list(isler.values())) or not (ayar.klasor / ad).is_file():
        raise Hata("Video artık burada değil; linki yeniden yapıştır.")
    return ayar.klasor / ad


# ---------- Sunucu ----------

class Istek(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def yanit(self, kod, govde, tur="application/json; charset=utf-8", ek=()):
        if not isinstance(govde, bytes):
            govde = json.dumps(govde, ensure_ascii=False).encode()
        self.send_response(kod)
        self.send_header("Content-Type", tur)
        self.send_header("Content-Length", str(len(govde)))
        self.send_header("Cache-Control", "no-store")
        for k, v in ek:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(govde)

    def izinli(self):
        # Yalnızca IP ya da localhost adı kabul edilir (DNS rebinding'e karşı).
        host = urlsplit("//" + self.headers.get("Host", "")).hostname or ""
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if host != "localhost":
                return False
        if ipaddress.ip_address(self.client_address[0]).is_loopback:
            return True
        c = SimpleCookie(self.headers.get("Cookie", "")).get("anahtar")
        return bool(ayar.anahtar and c and secrets.compare_digest(c.value.encode(), ayar.anahtar.encode()))

    def do_GET(self):
        p = urlsplit(self.path)
        k = parse_qs(p.query).get("k", [""])[0]
        if p.path == "/" and ayar.anahtar and secrets.compare_digest(k.encode(), ayar.anahtar.encode()):
            # Anahtar adreste kalır; ana ekrana eklenen simge de onunla açılır.
            return self.yanit(200, (BURASI / "index.html").read_bytes(), "text/html; charset=utf-8", [
                ("Set-Cookie", f"anahtar={ayar.anahtar}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000")])
        if not self.izinli():
            return self.yanit(403, "Bu adresi bilgisayardaki pencerede yazan linkle aç.".encode(),
                              "text/plain; charset=utf-8")
        if p.path == "/":
            return self.yanit(200, (BURASI / "index.html").read_bytes(), "text/html; charset=utf-8")
        if p.path.startswith("/api/is/"):
            is_ = isler.get(p.path[8:])
            return self.yanit(200, is_) if is_ else self.yanit(404, {"hata": "İş bulunamadı."})
        if p.path.startswith("/video/"):
            try:
                return self.dosya(inen_dosya(unquote(p.path[7:])), "indir" in parse_qs(p.query, True))
            except Hata as e:
                return self.yanit(404, {"hata": str(e)})
        self.yanit(404, {"hata": "Bulunamadı."})

    do_HEAD = do_GET

    def do_POST(self):
        boy = int(self.headers.get("Content-Length") or 0)
        if boy > 10000:
            self.close_connection = True
            return self.yanit(413, {"hata": "İstek çok büyük."})
        ham = self.rfile.read(boy)
        # JSON şartı, başka sitelerin form göndererek indirme başlatmasını engeller.
        if not self.izinli() or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.yanit(403, {"hata": "İzin yok."})
        try:
            veri = json.loads(ham)
            if self.path == "/api/indir":
                url = linki_bul(str(veri.get("link", "")))
                no = uuid.uuid4().hex
                isler[no] = {"durum": "sirada", "yuzde": 0, "dosyalar": [], "not": ""}
                threading.Thread(target=isi_yurut, args=(isler[no], url), daemon=True).start()
                return self.yanit(200, {"is": no})
            if self.path == "/api/fotograf":
                fotograflara_ekle(inen_dosya(str(veri.get("ad", ""))))
                return self.yanit(200, {"tamam": True})
        except Hata as e:
            return self.yanit(400, {"hata": str(e)})
        except (ValueError, AttributeError):
            return self.yanit(400, {"hata": "Geçersiz istek."})
        self.yanit(404, {"hata": "Bulunamadı."})

    def dosya(self, yol, ek_olarak):
        """Videoyu gönderir. Safari oynatmak için Range desteği ister."""
        boy = yol.stat().st_size
        bas, son, kod = 0, boy - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m[1] or m[2]):
            if m[1]:
                bas, son = int(m[1]), min(int(m[2] or son), son)
            else:
                bas = max(0, boy - int(m[2]))
            if bas > son:
                return self.yanit(416, b"", ek=[("Content-Range", f"bytes */{boy}")])
            kod = 206
        self.send_response(kod)
        self.send_header("Content-Type", TURLER[yol.suffix.lower()])
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(son - bas + 1))
        if kod == 206:
            self.send_header("Content-Range", f"bytes {bas}-{son}/{boy}")
        if ek_olarak:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(yol.name))
        self.end_headers()
        if self.command == "HEAD":
            return
        kalan = son - bas + 1
        try:
            with open(yol, "rb") as f:
                f.seek(bas)
                while kalan > 0:
                    b = f.read(min(1 << 18, kalan))
                    if not b:
                        break
                    self.wfile.write(b)
                    kalan -= len(b)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True


def yerel_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # paket göndermez, yalnızca ağ arayüzünü seçtirir
            return s.getsockname()[0]
        except OSError:
            return None


def telefon_anahtari():
    """Telefondaki kısayol bozulmasın diye anahtar saklanır."""
    f = BURASI / ".telefon-anahtari"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(12))
        f.chmod(0o600)
    return f.read_text().strip()


def main():
    a = argparse.ArgumentParser(description="Facebook video indirici")
    a.add_argument("--port", type=int, default=8765)
    a.add_argument("--telefon", action="store_true", help="aynı Wi-Fi'daki telefondan da kullan")
    a.add_argument("--cerez", metavar="TARAYICI", help="giriş isteyen videolar için: chrome, firefox, safari, edge")
    a.add_argument("--acma", action="store_true", help="tarayıcıyı kendiliğinden açma")
    s = a.parse_args()
    ayar.cerez = s.cerez
    gecici = tempfile.TemporaryDirectory(prefix="fb-indir-")  # uygulama kapanınca silinir
    ayar.klasor = Path(gecici.name).resolve()
    if s.telefon:
        ayar.anahtar = telefon_anahtari()
    try:
        sunucu = ThreadingHTTPServer(("0.0.0.0" if s.telefon else "127.0.0.1", s.port), Istek)
    except OSError:
        sys.exit(f"{s.port} numaralı kapı kullanımda. Uygulama zaten açık olabilir: http://localhost:{s.port}")
    adres = f"http://localhost:{s.port}"
    print(f"\n  Uygulama:  {adres}")
    if s.telefon:
        ip = yerel_ip()
        print(f"  Telefon:   http://{ip}:{s.port}/?k={ayar.anahtar}" if ip else "  Telefon:   ağ bulunamadı")
    print("\n  Kapatmak için Ctrl+C\n", flush=True)
    if not s.acma:
        webbrowser.open(adres)
    try:
        sunucu.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
