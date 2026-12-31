#!/usr/bin/env bash
# Installiert Reel Creator für den aktuellen Benutzer (Ubuntu 22.04 oder neuer).
# Aufruf im Projektordner:  ./install.sh          (mit Claude-Unterstützung: ./install.sh --ai)
set -euo pipefail

cd "$(dirname "$0")"
EXTRA=""
[ "${1:-}" = "--ai" ] && EXTRA="[ai]"

missing=()
command -v python3 >/dev/null || missing+=(python3)
python3 -c "import venv, ensurepip" 2>/dev/null || missing+=(python3-venv)
command -v ffmpeg >/dev/null || missing+=(ffmpeg)
if [ ${#missing[@]} -gt 0 ]; then
  echo "Es fehlen Pakete: ${missing[*]}"
  echo "Bitte zuerst ausführen:  sudo apt install ${missing[*]}"
  exit 1
fi

APP="${XDG_DATA_HOME:-$HOME/.local/share}/reel-creator"
BIN="$HOME/.local/bin"
python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install --quiet --upgrade pip
"$APP/venv/bin/pip" install --quiet ".$EXTRA"
mkdir -p "$BIN"
ln -sf "$APP/venv/bin/reel-creator" "$BIN/reel-creator"

# Menüeintrag und Symbol
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
mkdir -p "$APPS" "$ICONS"
sed "s|^Exec=.*|Exec=$BIN/reel-creator gui|" packaging/reel-creator.desktop > "$APPS/reel-creator.desktop"
cp packaging/reel-creator.svg "$ICONS/reel-creator.svg"
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" >/dev/null 2>&1 || true

echo
echo "Installiert. Start über das Anwendungsmenü („Reel Creator“) oder im Terminal:"
echo "  reel-creator gui"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Hinweis: $BIN liegt nicht im PATH – neu anmelden oder den vollen Pfad nutzen." ;; esac
command -v kdenlive >/dev/null || echo "Optional für die Nachbearbeitung:  sudo apt install kdenlive"
"$BIN/reel-creator" doctor
