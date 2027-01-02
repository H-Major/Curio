#!/usr/bin/env bash
# curl -fsSL https://link.curio.net.cn/install.sh | bash
# Keep this compatible with the Bash 3.2 shipped with macOS.

fail() {
    printf 'Curio: %s\n' "$*" >&2
    exit 1
}

cleanup() {
    if [[ -n $pending_link && ! -e $target ]]; then
        rm -f -- "$pending_link"
        if [[ -n $pending_desktop ]]; then
            rm -f -- "$pending_desktop"
        fi
    fi
    if [[ -n $mount_point ]] && ! hdiutil detach "$mount_point" -quiet; then
        printf 'Please eject %s before removing %s.\n' "$mount_point" "$stage" >&2
        return
    fi
    rm -rf -- "$stage"
}

download() {
    local file="Curio-$version-$1"
    printf 'Downloading %s ...\n' "$file"
    curl -q -fL --proto '=https' --connect-timeout 20 --retry 2 --progress-bar \
        -o "$stage/$file" "https://github.com/H-Major/Curio/releases/download/v$version/$file"
}

require_new_install() {
    if [[ -e $1 || -L $1 ]]; then
        fail "$1 already exists. To update Curio, use Settings → Check for updates."
    fi
}

install_linux() {
    local arch base desktop applications executable
    case "$(uname -m)" in
        x86_64|amd64) arch=x86_64 ;;
        aarch64|arm64)
            arch=arm64
            if [[ $version =~ ^0\.([0-4]\.[0-9]+|5\.([0-9]|1[0-3]))$ ]]; then
                fail "Linux ARM64 is not available in v$version yet."
            fi ;;
        *) fail 'Linux requires x86_64 or ARM64.' ;;
    esac

    applications="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    desktop="$applications/curio.desktop"
    target="$HOME/.local/opt/curio"
    require_new_install "$target"
    require_new_install "$desktop"
    require_new_install "$HOME/.local/bin/curio"
    require_new_install /opt/curio/Curio
    mkdir -p "$HOME/.local/opt" "$HOME/.local/bin" "$applications"
    stage=$(mktemp -d "$HOME/.local/opt/.curio.XXXXXXXX")
    trap cleanup EXIT
    base="Curio-$version-linux-$arch"
    download "linux-$arch.tar.gz"
    tar -xzf "$stage/$base.tar.gz" -C "$stage" --no-same-owner
    [[ -x $stage/$base/Curio && -f $stage/$base/curio-package.json ]] || fail 'Incomplete Linux package.'

    # Desktop Entry Exec uses double quoting, backslash escaping and % field codes.
    executable=$(printf '%s' "$target/Curio" | sed 's/[\\"$`]/\\\\&/g;s/%/%%/g')
    cat > "$stage/curio.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Curio
Exec="$executable"
Icon=$target/assets/curio.png
Terminal=false
Categories=Utility;
EOF
    # Publish the program last. Reserve both launchers without replacing existing files.
    ln -sT "$target/Curio" "$HOME/.local/bin/curio"
    pending_link="$HOME/.local/bin/curio"
    (set -C; : > "$desktop")
    pending_desktop=$desktop
    cat "$stage/curio.desktop" > "$desktop"
    mv -T "$stage/$base" "$target"
    printf 'Curio %s installed. Open Curio from the application menu or run "%s/Curio".\n' "$version" "$target"
}

install_macos() {
    local applications=/Applications os_version app
    if [[ $(uname -m) != arm64 && $(sysctl -n hw.optional.arm64 2>/dev/null) != 1 ]]; then
        fail 'Curio requires a Mac with Apple silicon.'
    fi
    os_version=$(sw_vers -productVersion)
    [[ ${os_version%%.*} -ge 14 ]] || fail 'Curio requires macOS 14 or later.'
    require_new_install /Applications/Curio.app
    require_new_install "$HOME/Applications/Curio.app"
    if [[ ! -w $applications ]]; then
        applications="$HOME/Applications"
        mkdir -p "$applications"
    fi
    target="$applications/Curio.app"
    stage=$(mktemp -d "$applications/.curio.XXXXXXXX")
    trap cleanup EXIT
    download macos-arm64.dmg
    hdiutil attach -readonly -nobrowse -quiet -mountpoint "$stage/volume" "$stage/Curio-$version-macos-arm64.dmg"
    mount_point="$stage/volume"
    app="$mount_point/Curio.app"
    [[ -d $app && ! -L $app ]] || fail 'Missing Curio.app in disk image.'
    ditto "$app" "$stage/Curio.app"
    codesign --verify --deep --strict -R 'identifier "org.curiotree.desktop"' "$stage/Curio.app"
    spctl --assess --type execute "$stage/Curio.app"
    require_new_install "$target"
    mv -n "$stage/Curio.app" "$applications/"
    [[ ! -d $stage/Curio.app ]] || fail "$target already exists."
    printf 'Curio %s installed. Open %s in Finder.\n' "$version" "$target"
}

main() {
    set -euo pipefail
    [[ $EUID != 0 ]] || fail 'Run as your desktop user without sudo.'
    [[ $HOME == /* && $HOME != *$'\n'* ]] || fail 'Invalid home directory.'
    mount_point=''
    pending_link=''
    pending_desktop=''
    # The relay publishes the same validated stable release to the download table.
    local page version
    local release_pattern='<title data-curio-release="([0-9]+\.[0-9]+\.[0-9]+)">'
    page=$(curl -q -fsSL --proto '=https' --max-time 30 https://link.curio.net.cn/index.html)
    [[ $page =~ $release_pattern ]] || fail 'Cannot determine the current release.'
    version=${BASH_REMATCH[1]}
    case "$(uname -s)" in
        Linux) install_linux ;;
        Darwin) install_macos ;;
        *) fail 'This installer supports Linux and macOS.' ;;
    esac
}

# Start only after the complete function definitions have arrived through the pipe.
main
