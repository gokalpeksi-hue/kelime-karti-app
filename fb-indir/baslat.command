#!/bin/bash
# macOS / Linux: çift tıkla ya da ./baslat.command
cd "$(dirname "$0")" || exit 1
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
  echo "Python 3.10 veya üstü gerekli: https://www.python.org/downloads/"
  read -r -p "Kapatmak için Enter'a bas."
  exit 1
fi
[ -x .venv/bin/python ] || python3 -m venv .venv || exit 1
echo "Bileşenler güncelleniyor…"
.venv/bin/python -m pip install -q -U --disable-pip-version-check -r requirements.txt || echo "Güncellenemedi, mevcut sürümle devam ediliyor."
exec .venv/bin/python sunucu.py --telefon "$@"
