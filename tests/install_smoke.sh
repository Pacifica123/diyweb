#!/bin/sh
# Exercise the packaged browser without package managers, Docker or a real user profile.
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
HOME="$tmp/DIYWEB test"
export HOME
export XDG_DATA_HOME="$HOME/share" XDG_CONFIG_HOME="$HOME/cfg" XDG_CACHE_HOME="$HOME/cache"
mkdir -p "$HOME"
cd "$HOME"
sh "$src/install.sh" --no-deps --no-search --no-launch --log-dir="$HOME/diagnostics"
app="$HOME/.local/bin/diyweb"
test -x "$app"
test -s "$HOME/diagnostics/diyweb.jsonl"
"$app" --logs off
cp "$HOME/diagnostics/diyweb.jsonl" "$HOME/log-copy"
test -x "$HOME/.local/bin/diyweb-search"
test -s "$XDG_DATA_HOME/applications/diyweb.desktop"
test "$("$app" --check pixel.doubleclick.net)" = BLOCK
ui="$XDG_CONFIG_HOME/diyweb/profiles/personal/ui"
test -f "$ui/presets/Classic.toml"
printf '\n# local layout\n' >> "$ui/layout.toml"
cp "$ui/layout.toml" "$HOME/expected"
printf 'pixel.doubleclick.net\n' > "$XDG_CONFIG_HOME/diyweb/profiles/personal/allow.txt"
sh "$src/install.sh" --no-deps --no-search --no-launch
test "$("$app" --check pixel.doubleclick.net)" = ALLOW
cmp "$HOME/diagnostics/diyweb.jsonl" "$HOME/log-copy"
cmp "$ui/layout.toml" "$HOME/expected"
echo "PASS · установка, ярлык, запуск вне проекта, сохранность правил"
