#!/usr/bin/env bash
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ "${1:-}" == "selfplay" ]]; then
    pgn_file="$project_dir/selfplay-$(date +%Y%m%d-%H%M%S).pgn"
    exec uv run -q --project "$project_dir" cutechess-cli \
        -engine name=Python1 cmd="$project_dir/tools/run_stub.sh" proto=uci \
        -engine name=Python2 cmd="$project_dir/tools/run_stub.sh" proto=uci \
        -each tc=10+0.1 \
        -games 10 \
        -maxmoves 100 \
        -pgnout "$pgn_file"
fi

exec uv run -q --project "$project_dir" python -u -m engine
