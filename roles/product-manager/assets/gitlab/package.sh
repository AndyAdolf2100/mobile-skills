#!/usr/bin/env bash
# Only the three reviewed files of the synthetic mobile exercise are published.
set -euo pipefail
cmp .gitlab.yml .gitlab-ci.yml
mkdir -p build
for file in public/index.html public/assets/before.svg public/assets/after.svg; do
  test -s "$file" && test ! -L "$file" || exit 1
  if grep -Eqi '(/Users/|file://|localhost|127\.0\.0\.1|href="https?:|src="https?:)' "$file"; then
    exit 1
  fi
  cp "$file" build/
done
(cd build && if command -v sha256sum >/dev/null; then
  sha256sum index.html before.svg after.svg > SHA256SUMS
else
  shasum -a 256 index.html before.svg after.svg > SHA256SUMS
fi)
