#!/bin/sh
# Fetch the pinned libraries into firmware/deps (git-ignored) and check their SHA-256.
# Usage: sh fetch_deps.sh [directory that already holds the archives]
set -eu
SRC="${1:-}"
[ -z "$SRC" ] || SRC=$(cd "$SRC" && pwd)
cd "$(dirname "$0")"
mkdir -p deps
get() {  # name url sha256
  a="deps/$1.tar.gz"
  if [ -n "$SRC" ] && [ -f "$SRC/$1.tar.gz" ]; then cp "$SRC/$1.tar.gz" "$a"; fi
  [ -f "$a" ] || curl -sSfL --retry 3 -o "$a" "$2"
  echo "$3  $a" | sha256sum -c -
  rm -rf "deps/$1"
  mkdir -p "deps/$1"
  tar -xzf "$a" -C "deps/$1" --strip-components=1
}
get tinyusb https://codeload.github.com/hathach/tinyusb/tar.gz/refs/tags/0.21.0 \
  b7cdf35c5ccefb0f61640aff94a732ab4ebcb21498201e4a161545891b23ba01
get cmsis_c0 https://codeload.github.com/STMicroelectronics/cmsis-device-c0/tar.gz/refs/tags/v1.4.1 \
  10881cd6fbace135ac8feaf3d1c5dac695687a6c5b24c2906841c2102950714a
get cmsis_core https://codeload.github.com/STMicroelectronics/cmsis-core/tar.gz/refs/tags/v5.9.0 \
  6cbeb8e53d029f18bae2fbf4be3c33abdce8e8e1a27a2cab69a8550478614fc7
