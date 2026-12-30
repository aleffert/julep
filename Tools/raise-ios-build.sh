#!/bin/sh
# Raises the iOS build number in project.yml -- the iOSBuild setting group, which the app
# and its widget both take -- to BUILD. Never lowers it: a file that already has BUILD or
# more is left as it is, so whichever change reached main first stands.
#
#     Tools/raise-ios-build.sh BUILD [project.yml]
#
# A targeted edit rather than a YAML round trip, because project.yml is mostly comments
# and a parser that writes the file back would rewrite those too. One line changes.
#
# Plain sh and POSIX awk: the testflight workflow runs this on macOS to build with the
# number, and again on Linux to commit it.

set -eu

build=${1:-}
file=${2:-project.yml}

case $build in
    '' | *[!0-9]*) echo "usage: $0 BUILD [project.yml] -- BUILD a whole number" >&2; exit 2 ;;
esac

# The line number and value of the first CURRENT_PROJECT_VERSION under
# settingGroups > iOSBuild. A top-level key ends settingGroups; a key at the group's
# indent ends iOSBuild. Comment lines are neither.
found=$(awk '
    /^[^ #]/ { groups = ($0 ~ /^settingGroups:/) }
    groups && /^  [^ #]/ { ios = ($0 ~ /^  iOSBuild:/) }
    groups && ios && /^ +CURRENT_PROJECT_VERSION:/ {
        value = $2
        gsub(/[^0-9]/, "", value)
        print NR, value
        exit
    }
' "$file")

line=${found% *}
current=${found#* }
case $current in
    '' | *[!0-9]*)
        echo "no CURRENT_PROJECT_VERSION in the iOSBuild setting group of $file" >&2
        exit 1
        ;;
esac

if [ "$current" -ge "$build" ]; then
    echo "$file already has iOS build $current"
    exit 0
fi

# Written back through the same file rather than moved over it, so it keeps its mode.
tmp=$(mktemp)
awk -v line="$line" -v build="$build" '
    NR == line { sub(/:.*/, ": \"" build "\"") }
    { print }
' "$file" > "$tmp"
cat "$tmp" > "$file"
rm -f "$tmp"
echo "iOS build $current -> $build"
