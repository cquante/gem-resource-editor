#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Christian Quante
#
# Sets up the GEM RSC Editor for the current user (KDE and other XDG desktops), without
# root rights and without copying files: everything refers to the folder this script is in.
# "./install.sh --help" lists the options.
#
# It creates:
#   ~/.local/bin/gem-resource-editor                        launcher
#   ~/.local/share/applications/gem-resource-editor.desktop start menu (Development), double click on .rsc
#   ~/.local/share/mime/packages/gem-resource-editor.xml    MIME type for *.rsc, only if none is known
#   ~/.local/share/icons/hicolor/scalable/apps/gem-resource-editor.svg   program icon (link)
# and in ~/.config/mimeapps.list the editor as the default program for .rsc, unless
# another one is already entered there.

set -euo pipefail

APP_ID=gem-resource-editor
APP_NAME='GEM RSC Editor'
APP_NAME_DE='GEM-RSC-Editor'
OWN_MIME=application/x-gem-rsc

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
EDITOR=$ROOT_DIR/src/editor.py
DATA_HOME=${XDG_DATA_HOME:-$HOME/.local/share}
CONFIG_HOME=${XDG_CONFIG_HOME:-$HOME/.config}
BIN_DIR=$HOME/.local/bin
LAUNCHER=$BIN_DIR/$APP_ID
DESKTOP_FILE=$DATA_HOME/applications/$APP_ID.desktop
MIME_PACKAGE=$DATA_HOME/mime/packages/$APP_ID.xml
ICON_SOURCE=$ROOT_DIR/src/$APP_ID.svg
ICON_LINK=$DATA_HOME/icons/hicolor/scalable/apps/$APP_ID.svg
MIMEAPPS=$CONFIG_HOME/mimeapps.list
STATE_DIR=$DATA_HOME/$APP_ID
PREVIOUS=$STATE_DIR/previous-default          # replaced default program, for --uninstall

say()  { printf '%s\n' "$*"; }
usage() {
    cat <<EOF
Richtet den $APP_NAME_DE für den angemeldeten Benutzer ein, ohne Root-Rechte.

  ./install.sh                 einrichten (mehrfach aufrufbar)
  ./install.sh --set-default   dabei als Standardprogramm für .rsc eintragen, auch
                               wenn schon ein anderes Programm dafür zuständig ist
  ./install.sh --uninstall     alles wieder entfernen
EOF
}
have() { command -v "$1" >/dev/null 2>&1; }

refresh() {
    # refresh the databases; missing tools are not an error
    if have update-mime-database && [ -d "$DATA_HOME/mime/packages" ]; then
        update-mime-database "$DATA_HOME/mime" >/dev/null 2>&1 || true
    fi
    if have update-desktop-database; then
        update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
    fi
    if have gtk-update-icon-cache && [ -f "$DATA_HOME/icons/hicolor/index.theme" ]; then
        gtk-update-icon-cache -q "$DATA_HOME/icons/hicolor" >/dev/null 2>&1 || true
    fi
    for k in kbuildsycoca6 kbuildsycoca5; do
        if have "$k"; then
            "$k" >/dev/null 2>&1 || true
            break
        fi
    done
}

notify_icons() {
    # Running KDE programs remember that they did not find an icon and do not look for it
    # again. Without this signal (like KIconLoader::emitChange) the icon may be missing
    # from the start menu until the next login.
    if have dbus-send && [ -n "${DBUS_SESSION_BUS_ADDRESS:-}" ]; then
        dbus-send --session --type=signal /KIconLoader \
            org.kde.KIconLoader.iconChanged int32:0 >/dev/null 2>&1 || true
    fi
}

rsc_mime_type() {
    # MIME type the system knows for *.rsc (empty if there is none or only a generic one)
    local probe mime
    probe=$(mktemp -d)/probe.rsc
    printf '\000\000\000\044RSC-Probe' > "$probe"   # not empty, or it would be application/x-zerosize
    mime=$(xdg-mime query filetype "$probe" 2>/dev/null || true)
    rm -rf "$(dirname "$probe")"
    case "$mime" in
        ''|application/octet-stream|application/x-zerosize|text/plain|inode/*) echo '' ;;
        *) echo "$mime" ;;
    esac
}

current_default() {
    xdg-mime query default "$1" 2>/dev/null || true
}

remove_default() {
    # remove our entry from mimeapps.list, other programs stay
    [ -f "$MIMEAPPS" ] || return 0
    sed -i -E \
        -e "s#^([^=]+)=$APP_ID\.desktop;?\$#\1=#" \
        -e "s#(=|;)$APP_ID\.desktop;#\1#g" \
        -e "s#;$APP_ID\.desktop\$##" \
        -e '/^[^=[]+=$/d' \
        "$MIMEAPPS"
}

uninstall() {
    say "Entferne $APP_NAME_DE …"
    remove_default
    if [ -f "$PREVIOUS" ]; then                  # restore the previous default program
        local mime old
        read -r mime old < "$PREVIOUS" || true
        if [ -n "${old:-}" ]; then
            xdg-mime default "$old" "$mime" 2>/dev/null || true
            say "  Standard für .rsc wieder: $old"
        fi
        rm -rf "$STATE_DIR"
    fi
    rm -f "$DESKTOP_FILE" "$LAUNCHER"
    if [ -L "$ICON_LINK" ]; then                 # remove only our own link
        rm -f "$ICON_LINK"
    fi
    if [ -f "$MIME_PACKAGE" ]; then
        rm -f "$MIME_PACKAGE"
    fi
    refresh
    notify_icons
    say "Fertig. Das Programmverzeichnis $ROOT_DIR bleibt unverändert."
}

install() {
    local set_default=$1

    # requirements
    if ! have python3; then
        say "Fehler: python3 fehlt. Unter Debian/Ubuntu/Kubuntu: sudo apt install python3"
        exit 1
    fi
    local python
    python=$(command -v python3)
    if ! "$python" -c 'import PyQt6.QtWidgets' >/dev/null 2>&1; then
        say "Fehler: PyQt6 fehlt für $python."
        say "  Debian/Ubuntu/Kubuntu: sudo apt install python3-pyqt6"
        say "  Fedora:                sudo dnf install python3-pyqt6"
        say "  openSUSE:              sudo zypper install python3-PyQt6"
        say "  Arch:                  sudo pacman -S python-pyqt6"
        exit 1
    fi
    if [ ! -f "$EDITOR" ]; then
        say "Fehler: $EDITOR nicht gefunden"
        exit 1
    fi
    if ! have xdg-mime; then
        say "Fehler: xdg-mime fehlt (Paket xdg-utils)."
        exit 1
    fi

    say "Richte $APP_NAME_DE ein aus $ROOT_DIR"

    # launcher
    mkdir -p "$BIN_DIR"
    cat > "$LAUNCHER" <<EOF
#!/bin/sh
# Starts the $APP_NAME (created by $ROOT_DIR/install.sh)
exec "$python" "$EDITOR" "\$@"
EOF
    chmod +x "$LAUNCHER"
    say "  Startbefehl:    $LAUNCHER"

    # MIME type for *.rsc: use an existing one, otherwise create our own
    local mime
    mime=$(rsc_mime_type)
    if [ -z "$mime" ] || [ "$mime" = "$OWN_MIME" ]; then
        local how='neu angelegt'
        [ "$mime" = "$OWN_MIME" ] && how='eigener, aktualisiert'
        mkdir -p "$(dirname "$MIME_PACKAGE")"
        cat > "$MIME_PACKAGE" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="$OWN_MIME">
    <comment>GEM resource file</comment>
    <comment xml:lang="de">GEM-Resource-Datei</comment>
    <glob pattern="*.rsc"/>
  </mime-type>
</mime-info>
EOF
        mime=$OWN_MIME
        say "  MIME-Typ:       $mime ($how)"
    else
        say "  MIME-Typ:       $mime (schon vorhanden)"
    fi

    # program icon as a link into the program folder
    local icon=image-x-generic
    if [ -f "$ICON_SOURCE" ]; then
        mkdir -p "$(dirname "$ICON_LINK")"
        ln -sfn "$ICON_SOURCE" "$ICON_LINK"
        icon=$APP_ID
        say "  Icon:           $ICON_LINK"
    fi

    # desktop file; its name matches app.setDesktopFileName() in src/editor.py
    mkdir -p "$(dirname "$DESKTOP_FILE")"
    cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=$APP_NAME
Name[de]=$APP_NAME_DE
GenericName=Resource editor
GenericName[de]=Resource-Editor
Comment=Edit GEM resource files (Atari, EmuTOS): trees, dialogs, menus, icons, mouse cursors
Comment[de]=GEM-Resource-Dateien (Atari, EmuTOS) bearbeiten: Bäume, Dialoge, Menüs, Icons, Mauszeiger
Exec="$LAUNCHER" %F
Path=$ROOT_DIR
Icon=$icon
Terminal=false
Categories=Development;
MimeType=$mime;
StartupNotify=true
EOF
    say "  Startmenü:      $DESKTOP_FILE"

    refresh

    # default program for .rsc
    local old
    old=$(current_default "$mime")
    if [ -z "$old" ] || [ "$old" = "$APP_ID.desktop" ] || [ "$set_default" = yes ]; then
        xdg-mime default "$APP_ID.desktop" "$mime" 2>/dev/null || true
        if [ -n "$old" ] && [ "$old" != "$APP_ID.desktop" ]; then
            mkdir -p "$STATE_DIR"
            printf '%s %s\n' "$mime" "$old" > "$PREVIOUS"
            say "  Standard für .rsc: $APP_ID.desktop (vorher: $old, wird bei --uninstall wiederhergestellt)"
        else
            say "  Standard für .rsc: $APP_ID.desktop"
        fi
    else
        say "  Standard für .rsc bleibt $old; mit --set-default wird der Editor eingetragen."
    fi
    refresh
    notify_icons

    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *) say "Hinweis: $BIN_DIR steht nicht im PATH; im Startmenü und per Doppelklick geht es trotzdem." ;;
    esac
    say "Fertig."
}

case "${1:-}" in
    '')            install no ;;
    --set-default) install yes ;;
    --uninstall)   uninstall ;;
    -h|--help)     usage ;;
    *)             say "Unbekannte Option: $1 (siehe --help)"; exit 2 ;;
esac
