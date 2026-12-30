#!/bin/sh
# The core on this computer, with sanitizers.
set -eu
cd "$(dirname "$0")/.."
mkdir -p build
${CC:-cc} -std=gnu11 -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -fno-sanitize-recover=all -Icore \
  tests/core_test.c core/*.c -o build/core_test
build/core_test
