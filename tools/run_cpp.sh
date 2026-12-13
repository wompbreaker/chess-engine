#!/usr/bin/env bash
# Run one C++ engine version as a UCI engine, e.g. for a GUI or cutechess:
#   tools/run_cpp.sh v8.1
#   tools/run_cpp.sh v5 bench 4
# Binaries are looked up in $CE_ENGINE_DIR, defaulting to cpp/build/release/bin.
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
engine_dir="${CE_ENGINE_DIR:-$project_dir/cpp/build/release/bin}"

version="${1:-v8.1}"
shift || true
binary="$engine_dir/chess-engine-$version"
if [[ ! -x "$binary" ]]; then
    echo "no engine at $binary; build with 'make cpp-build'" >&2
    exit 1
fi
exec "$binary" "$@"
