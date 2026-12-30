#!/usr/bin/env bash
# Fetches the pinned TeX engine into .cache/tectonic and checks it against the published digest.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
URL='https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/tectonic-0.17.0-x86_64-unknown-linux-musl.tar.gz'
SHA=8533d07f9ccbd7a65824b9e0459041bca34af1eb33daba48f59215593753a3b7
mkdir -p .cache/tectonic
curl -sSfL --retry 5 --retry-all-errors --retry-delay 3 -o .cache/tectonic/t.tgz "$URL"
echo "$SHA  .cache/tectonic/t.tgz" | sha256sum -c --quiet
tar xzf .cache/tectonic/t.tgz -C .cache/tectonic
