#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Gera o AppImage do Lily Cleaner (Python e PyQt6 embutidos).
#
# Variáveis opcionais:
#   APPIMAGETOOL   caminho do appimagetool (padrão: appimagetool)
#   PYTHON_BIN     interpretador usado para montar o pacote (padrão: python3)
#   VERSION        versão no nome do arquivo (padrão: 1.0.0)
# ---------------------------------------------------------------------------
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_NAME="Lily-Cleaner"
APP_ID="io.github.anarkiadev.lily_cleaner"
VERSION="${VERSION:-1.0.0}"
ARCH="${ARCH:-$(uname -m)}"
BUILD_DIR="$PROJECT_DIR/build"
APPDIR="$BUILD_DIR/AppDir"
DIST_DIR="$PROJECT_DIR/dist"
PYTHON_BIN="${PYTHON_BIN:-python3}"
APPIMAGETOOL="${APPIMAGETOOL:-appimagetool}"
VENV_DIR="$BUILD_DIR/venv"

log() { printf '[build] %s\n' "$*"; }
die() { printf '[build] ERRO: %s\n' "$*" >&2; exit 1; }

command -v "$PYTHON_BIN" >/dev/null 2>&1 || die "Python não encontrado: $PYTHON_BIN"
command -v "$APPIMAGETOOL" >/dev/null 2>&1 || die "appimagetool não encontrado: $APPIMAGETOOL"

# 1. Ambiente isolado com PyInstaller e PyQt6.
log "Preparando ambiente de build..."
mkdir -p "$BUILD_DIR"
if [[ ! -x "$VENV_DIR/bin/pyinstaller" ]]; then
    "$PYTHON_BIN" -m venv "$VENV_DIR"
    "$VENV_DIR/bin/python" -m pip install --upgrade pip
    "$VENV_DIR/bin/python" -m pip install pyinstaller PyQt6
fi

# 2. Empacota o app em usr/bin/lily-cleaner.
log "Empacotando com PyInstaller..."
rm -rf "$APPDIR" "$BUILD_DIR/pyinstaller-dist" "$BUILD_DIR/pyinstaller-build"
"$VENV_DIR/bin/pyinstaller" \
    --noconfirm --clean --windowed --onedir \
    --name "$APP_NAME" \
    --distpath "$BUILD_DIR/pyinstaller-dist" \
    --workpath "$BUILD_DIR/pyinstaller-build" \
    --specpath "$BUILD_DIR" \
    --paths "$PROJECT_DIR" \
    --exclude-module tkinter \
    --add-data "$PROJECT_DIR/icones/lily_cleaner.svg:icones" \
    --add-data "$PROJECT_DIR/icones/lily_cleaner.png:icones" \
    "$PROJECT_DIR/main.py"

mkdir -p "$APPDIR/usr/bin/lily-cleaner"
cp -a "$BUILD_DIR/pyinstaller-dist/$APP_NAME/." "$APPDIR/usr/bin/lily-cleaner/"

# 3. AppRun, .desktop e ícone.
log "Criando AppRun, .desktop e ícone..."
cat > "$APPDIR/AppRun" <<APPRUN
#!/usr/bin/env bash
APPDIR="\$(cd -- "\$(dirname -- "\$(readlink -f -- "\$0")")" && pwd)"
exec "\$APPDIR/usr/bin/lily-cleaner/$APP_NAME" "\$@"
APPRUN
chmod +x "$APPDIR/AppRun"

mkdir -p "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/scalable/apps"
cat > "$APPDIR/$APP_ID.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Lily Cleaner
Comment=Limpa o sistema sem medo de quebrar nada
Exec=$APP_NAME
Icon=lily_cleaner
Terminal=false
Categories=System;Utility;
DESKTOP
cp "$APPDIR/$APP_ID.desktop" "$APPDIR/usr/share/applications/"
cp "$PROJECT_DIR/icones/lily_cleaner.svg" "$APPDIR/lily_cleaner.svg"
cp "$PROJECT_DIR/icones/lily_cleaner.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/"
ln -sfn lily_cleaner.svg "$APPDIR/.DirIcon"

# 4. AppImage final.
log "Gerando AppImage..."
mkdir -p "$DIST_DIR"
SAIDA="$DIST_DIR/$APP_NAME-$VERSION-$ARCH.AppImage"
ARCH="$ARCH" VERSION="$VERSION" "$APPIMAGETOOL" "$APPDIR" "$SAIDA"
chmod +x "$SAIDA"
log "AppImage criado: $SAIDA"
