#!/usr/bin/env bash
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ "${1:-}" == "selfplay" ]]; then
    engine1_name="${ENGINE1_NAME:-Version7_1}"
    engine1_cmd="${ENGINE1_CMD:-$project_dir/tools/run_stub.sh}"
    engine1_proto="${ENGINE1_PROTO:-uci}"
    engine2_name="${ENGINE2_NAME:-Version7_2}"
    engine2_cmd="${ENGINE2_CMD:-$project_dir/tools/run_stub.sh}"
    engine2_proto="${ENGINE2_PROTO:-uci}"
    pgn_file="$project_dir/selfplay-$(date +%Y%m%d-%H%M%S).pgn"
    exec uv run -q --project "$project_dir" cutechess-cli \
        -engine name="$engine1_name" cmd="$engine1_cmd" proto="$engine1_proto" \
        -engine name="$engine2_name" cmd="$engine2_cmd" proto="$engine2_proto" \
        -each tc=1+0.1 \
        -games 1 \
        -maxmoves 100 \
        -pgnout "$pgn_file"
fi

exec uv run -q --project "$project_dir" python -u -m engine
