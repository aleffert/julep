# Finds Julep's App Store Connect API key, for the tasks that talk to Apple: sourced, not
# run, by those tasks in mise.toml, from the checkout's top level.
# Sets app_store_key_file, app_store_key_id and app_store_key_issuer, or stops the task
# with what it expected to find.
#
# A key rather than the account signed in to Xcode, because that account's token is in the
# login keychain, and the keychain refuses to hand it over while the screen is locked
# ("User interaction is not allowed"). The display sleeps, the screen locks, and an upload
# started from anywhere but a session in front of the Mac failed as "exportArchive Failed
# to Use Accounts". There is deliberately no fallback to that account: it would work at the
# desk and fail everywhere else, which is the failure this replaces.
#
# The key lives in the *main* checkout's credentials/, found through git's common directory.
# credentials/ is gitignored, and an ignored file exists only in the checkout it was put in --
# so a worktree, which is where releases are usually cut, would otherwise never have one.
# One copy also means one place to replace it when it is revoked.

app_store_key_main=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")
app_store_key_props="$app_store_key_main/credentials/app-store-key.properties"

app_store_key_missing() {
    cat >&2 <<EOF
error: $1

This task signs in to App Store Connect with an API key. Put the key's .p8 at
$app_store_key_main/credentials/app-store-key.p8 and, beside it, app-store-key.properties:

    JULEP_ASC_KEY_ID=<key ID>
    JULEP_ASC_ISSUER_ID=<issuer ID>
    JULEP_ASC_KEY_FILE=$app_store_key_main/credentials/app-store-key.p8

Both mode 600. It belongs in the main checkout even when this runs from a worktree.
EOF
    exit 1
}

# The last assignment wins, as it would if the file were sourced -- but it is read rather
# than sourced, so a stray line in it cannot run anything.
app_store_key_prop() {
    sed -n "s/^$1=//p" "$app_store_key_props" | tail -n 1 | sed 's/^[[:space:]]*//; s/[[:space:]]*$//'
}

[ -f "$app_store_key_props" ] || app_store_key_missing "$app_store_key_props doesn't exist"
app_store_key_id=$(app_store_key_prop JULEP_ASC_KEY_ID)
app_store_key_issuer=$(app_store_key_prop JULEP_ASC_ISSUER_ID)
app_store_key_file=$(app_store_key_prop JULEP_ASC_KEY_FILE)
[ -n "$app_store_key_id" ] || app_store_key_missing "JULEP_ASC_KEY_ID isn't set in $app_store_key_props"
[ -n "$app_store_key_issuer" ] || app_store_key_missing "JULEP_ASC_ISSUER_ID isn't set in $app_store_key_props"
[ -n "$app_store_key_file" ] || app_store_key_missing "JULEP_ASC_KEY_FILE isn't set in $app_store_key_props"
[ -f "$app_store_key_file" ] || app_store_key_missing "JULEP_ASC_KEY_FILE names $app_store_key_file, which doesn't exist"
