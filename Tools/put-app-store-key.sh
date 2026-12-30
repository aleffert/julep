#!/bin/sh
# For the testflight workflow: writes the App Store Connect key from the ASC_KEY_ID,
# ASC_ISSUER_ID and ASC_KEY_P8 secrets to where Tools/app-store-key.sh looks for it -- the
# main checkout's credentials/, which on a runner is the workspace -- so the tasks and
# scripts that read it run unchanged.
#
# It won't replace a key that is already there. On a runner there never is one, and at
# the desk the one there is the real one.

set -eu

for name in ASC_KEY_ID ASC_ISSUER_ID ASC_KEY_P8; do
    eval "value=\${$name:-}"
    if [ -z "$value" ]; then
        echo "$name is unset -- add it under Settings > Secrets and variables > Actions" >&2
        exit 1
    fi
done

dir="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/credentials"
if [ -e "$dir/app-store-key.properties" ] || [ -e "$dir/app-store-key.p8" ]; then
    echo "$dir already holds a key; leaving it alone" >&2
    exit 1
fi

umask 077
mkdir -p "$dir"
printf '%s\n' "$ASC_KEY_P8" > "$dir/app-store-key.p8"
cat > "$dir/app-store-key.properties" <<EOF
JULEP_ASC_KEY_ID=$ASC_KEY_ID
JULEP_ASC_ISSUER_ID=$ASC_ISSUER_ID
JULEP_ASC_KEY_FILE=$dir/app-store-key.p8
EOF
