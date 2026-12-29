#!/usr/bin/env bash
# Publish one immutable preview in a new directory. Never replace a site.
set -euo pipefail
stage=${1:?}
target=${2:?}
[[ "$target" =~ ^/[a-zA-Z0-9/_-]+/pm-preview-[a-z0-9-]+$ ]]
[[ "$stage" == "${target%/*}/.${target##*/}."???????? ]]
[[ -d "$stage" && ! -L "$stage" && ! -e "$target" && ! -L "$target" ]]
(
  cd "$stage"
  sha256sum -c SHA256SUMS
  rm SHA256SUMS
  mkdir assets
  mv before.svg after.svg assets/
  chmod 755 . assets
  chmod 644 index.html assets/*.svg
)
mv -Tn "$stage" "$target"
test ! -e "$stage"
