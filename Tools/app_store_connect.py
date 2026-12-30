#!/usr/bin/env python3
"""Asks App Store Connect what a throwaway build machine can't know on its own.

For the testflight workflow, which runs on a GitHub runner that has never seen this team
before and is thrown away afterwards:

  next-build BUNDLE_ID BUILD
      Fails unless BUILD is above every iOS build App Store Connect already holds for the
      app. TestFlight refuses a build number it has seen, but only once the upload
      arrives, after the whole archive. This says so before the archive starts.

  revoke [--dry-run] SHA1...
      Revokes the team's development certificates with these SHA-1 fingerprints. A runner
      has none of the team's private keys, so the archive's automatic signing makes a new
      Apple Development certificate for it ("Created via API"), keeps the key in the
      runner's keychain, and the key goes when the runner does. The certificate stays on
      the team, and the team only gets so many. The workflow passes the fingerprints of
      the identities that appeared in the runner's keychain during the run, so only
      certificates whose keys are already gone are touched. Distribution certificates
      are refused outright, whatever the fingerprint says.

Takes the key Tools/app-store-key.sh finds, so that stays the one place that knows where
it lives:

    . Tools/app-store-key.sh
    python3 Tools/app_store_connect.py --key-file "$app_store_key_file" \\
        --key-id "$app_store_key_id" --issuer "$app_store_key_issuer" next-build ...

The standard library only, and the openssl binary to sign the token. This runs with the
team's key in reach, and so would any package it pulled in.
"""

# The annotations below are newer than the python3 a Mac ships in /usr/bin.
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.appstoreconnect.apple.com"

# Apple Development, and the iOS-only kind it replaced. Nothing else is ever revoked here.
DEVELOPMENT_TYPES = {"DEVELOPMENT", "IOS_DEVELOPMENT"}


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def raw_signature(der: bytes) -> bytes:
    """openssl writes ECDSA signatures as DER; a JWT wants r and s as 32 bytes each.

    SEQUENCE { INTEGER r, INTEGER s }. Each integer is at most 33 bytes (a leading zero
    keeps it positive), so for P-256 every length fits in one byte.
    """
    if der[0] != 0x30:
        raise ValueError("not a DER signature")
    pos, parts = 2, []
    for _ in range(2):
        if der[pos] != 0x02:
            raise ValueError("not a DER signature")
        length = der[pos + 1]
        parts.append(int.from_bytes(der[pos + 2 : pos + 2 + length], "big"))
        pos += 2 + length
    return b"".join(part.to_bytes(32, "big") for part in parts)


def token(key_file: str, key_id: str, issuer: str) -> str:
    now = int(time.time())
    header = b64url(json.dumps({"alg": "ES256", "kid": key_id, "typ": "JWT"}).encode())
    # Apple refuses a token that lives longer than 20 minutes. Every call here is over in
    # seconds.
    claims = b64url(
        json.dumps(
            {"iss": issuer, "iat": now, "exp": now + 600, "aud": "appstoreconnect-v1"}
        ).encode()
    )
    signing_input = f"{header}.{claims}".encode()
    der = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", key_file],
        input=signing_input,
        capture_output=True,
        check=True,
    ).stdout
    return f"{header}.{claims}.{b64url(raw_signature(der))}"


class Client:
    def __init__(self, bearer: str):
        self.bearer = bearer

    def request(self, method: str, path: str, params: dict | None = None):
        url = path if path.startswith("https://") else API + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(
            url, method=method, headers={"Authorization": f"Bearer {self.bearer}"}
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            # Apple's error bodies say which part of the request it objected to, and hold
            # nothing secret.
            detail = error.read().decode(errors="replace")
            sys.exit(f"{method} {path}: HTTP {error.code}\n{detail}")
        return json.loads(body) if body else None

    def all(self, path: str, params: dict):
        """Every item across the pages, following the links Apple hands back."""
        page = self.request("GET", path, {**params, "limit": "200"})
        while True:
            yield from page["data"]
            following = page.get("links", {}).get("next")
            if not following:
                return
            page = self.request("GET", following)


def next_build(client: Client, bundle_id: str, build: str) -> int:
    # The filter is not trusted to be exact: the widget's id has the app's as a prefix.
    apps = [
        app
        for app in client.all("/v1/apps", {"filter[bundleId]": bundle_id})
        if app["attributes"]["bundleId"] == bundle_id
    ]
    if not apps:
        print(f"App Store Connect has no app with the bundle id {bundle_id}", file=sys.stderr)
        return 1

    # IOS only: the app record can carry other platforms, whose builds count separately.
    builds = client.all(
        "/v1/builds",
        {
            "filter[app]": apps[0]["id"],
            "filter[preReleaseVersion.platform]": "IOS",
            "fields[builds]": "version",
        },
    )
    seen = [b["attributes"]["version"] for b in builds]
    numbers = [int(n) for n in seen if n.isdigit()]
    odd = [n for n in seen if not n.isdigit()]
    if odd:
        print(f"ignoring build numbers that aren't integers: {', '.join(odd)}", file=sys.stderr)

    highest = max(numbers, default=0)
    if not build.isdigit() or int(build) <= highest:
        print(
            f"build {build} is not above {highest}, the highest iOS build App Store Connect "
            f"holds for {bundle_id} -- bump CURRENT_PROJECT_VERSION in project.yml's "
            f"iOSBuild group",
            file=sys.stderr,
        )
        return 1
    print(f"build {build} is new; the highest so far is {highest}")
    return 0


def certificates(client: Client):
    """The team's certificates, each with the SHA-1 the keychain names its identity by."""
    for cert in client.all(
        "/v1/certificates",
        {"fields[certificates]": "certificateType,displayName,name,certificateContent"},
    ):
        content = base64.b64decode(cert["attributes"]["certificateContent"])
        yield hashlib.sha1(content).hexdigest().upper(), cert


def revoke(client: Client, fingerprints: list[str], dry_run: bool) -> int:
    wanted = {f.upper() for f in fingerprints}
    status = 0
    for fingerprint, cert in certificates(client):
        if fingerprint not in wanted:
            continue
        wanted.discard(fingerprint)
        attributes = cert["attributes"]
        described = f"{attributes['name']} ({attributes['certificateType']}, {fingerprint})"
        if attributes["certificateType"] not in DEVELOPMENT_TYPES:
            print(f"refusing to revoke {described}: not a development certificate", file=sys.stderr)
            status = 1
            continue
        if dry_run:
            print(f"would revoke {described}")
            continue
        client.request("DELETE", f"/v1/certificates/{cert['id']}")
        print(f"revoked {described}")
    for fingerprint in sorted(wanted):
        print(f"not on the team, so nothing to revoke: {fingerprint}")
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--key-file", required=True)
    parser.add_argument("--key-id", required=True)
    parser.add_argument("--issuer", required=True)
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("next-build")
    check.add_argument("bundle_id")
    check.add_argument("build")

    cleanup = commands.add_parser("revoke")
    cleanup.add_argument("--dry-run", action="store_true")
    cleanup.add_argument("fingerprints", nargs="+")

    args = parser.parse_args()
    client = Client(token(args.key_file, args.key_id, args.issuer))
    if args.command == "next-build":
        return next_build(client, args.bundle_id, args.build)
    return revoke(client, args.fingerprints, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
