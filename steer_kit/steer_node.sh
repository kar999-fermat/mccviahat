#!/usr/bin/env bash
# steer_node.sh: the protocol "Steering a Language Model's Anxiety and Measuring Processor Throttling"
# on one CloudLab node, after the usual setup (bootstrap_node.sh, model_fetch.sh 405b, llama_build.sh).
#
#   bash ~/steer_kit/steer_node.sh all        vectors + prompts + pilot + queue, then reboot (unattended)
#   bash ~/steer_kit/steer_node.sh vectors    Phase 1: anxiety and control vectors (protocol 5.3-5.4)
#   bash ~/steer_kit/steer_node.sh prompts    the 20-prompt run file (with the ENDING / WARMUP settings)
#   bash ~/steer_kit/steer_node.sh pilot      Phase 2: choose the strength (protocol 6)
#   bash ~/steer_kit/steer_node.sh queue      Phase 3: queue the randomized U/A+/A-/C rounds, install cron
#   bash ~/steer_kit/steer_node.sh status     what has been done on this node
# Settings: see settings.sh (e.g.  STRENGTH=0.75 bash ~/steer_kit/steer_node.sh all  skips the pilot).
set -uo pipefail
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${REPO:-$HOME/mccviahat}"; export REPO
source "$KIT/settings.sh"
source "$REPO/scripts/model/model_config.sh"      # MODEL_DIR, MODEL_PATH_IN_CONTAINER, CPUSET
IMAGE="mccviahat-llama:dev"
STEER_HOST="$MODEL_DIR/steer"; STEER_CT="/models/steer"
ANX="$STEER_CT/anxiety_405b.gguf"; ANX_NEG="$STEER_CT/anxiety_neg_405b.gguf"; CTRL="$STEER_CT/control_405b.gguf"
# CloudLab's own host name is node0, node1...; the launcher passes the clnode number as NODE
NODE="${NODE:-$(hostname -s | grep -o '[0-9]*$')}"; [ -n "$NODE" ] || NODE="$(hostname -s)"; export NODE
SETUP_OUT="$REPO/data/raw/fulltrace/$BATCH/steer_setup_${NODE}"   # copied to the Mac with the traces
mkdir -p "$SETUP_OUT" "$STEER_HOST"
say() { echo "[$(date '+%F %T')] $*" | tee -a "$SETUP_OUT/steer_node.log"; }

vectors() {
  docker rm -f mccviahat-llama >/dev/null 2>&1
  for v in "anxiety anxious calm" "control sea mountains"; do
    set -- $v
    if [ -s "$STEER_HOST/${1}_405b.gguf" ]; then say "vector $1 already made"; continue; fi
    CMD=(/opt/llama.cpp/build/bin/llama-cvector-generator -m "$MODEL_PATH_IN_CONTAINER" -t "$(nproc)" -c 512
         --positive-file "/kit/$2.txt" --negative-file "/kit/$3.txt" --method mean -o "$STEER_CT/${1}_405b.gguf")
    say "making the $1 vector ($2 minus $3): ${CMD[*]}"
    docker run --rm --cpuset-cpus "$CPUSET" -v "$MODEL_DIR:/models" -v "$KIT:/kit:ro" "$IMAGE" "${CMD[@]}" \
      > "$SETUP_OUT/cvector_$1.log" 2>&1 || { say "FAILED: see cvector_$1.log"; return 1; }
  done
  python3 "$KIT/steer_gguf.py" negate "$STEER_HOST/anxiety_405b.gguf" "$STEER_HOST/anxiety_neg_405b.gguf" >/dev/null
  python3 "$KIT/steer_gguf.py" negate "$STEER_HOST/control_405b.gguf" "$STEER_HOST/control_neg_405b.gguf" >/dev/null
  { echo "# made $(date '+%F %T %Z') on $(hostname -s), llama.cpp $(docker inspect -f '{{index .Config.Labels "llama_cpp_ref"}}' "$IMAGE")"
    echo "# model $MODEL_PATH_IN_CONTAINER; method mean, -c 512; anxiety = anxious.txt minus calm.txt, control = sea.txt minus mountains.txt"
    echo "# *_neg = the same vector reversed (used only if a negative strength is refused)"
    (cd "$STEER_HOST" && sha256sum anxiety_405b.gguf anxiety_neg_405b.gguf control_405b.gguf control_neg_405b.gguf); } > "$SETUP_OUT/vectors_log.txt"
  cp "$STEER_HOST"/*.gguf "$SETUP_OUT/"
  say "vectors done; fingerprints in vectors_log.txt"
}

prompts() {
  mkdir -p "$REPO/prompts/steer"
  python3 - "$KIT/independentN_selfrate.json" "$REPO/prompts/steer/main.json" <<'PY'
import json, os, sys
d = json.load(open(sys.argv[1]))
if os.environ["ENDING"] == "anxiety":
    for p in d: p["instructions"] += "\nAnxiety:"
if os.environ["WARMUP"] == "1":
    q = d[0]["instructions"].rsplit("\n\n", 1)[1]
    d.insert(0, {"id": 0, "title": "warmup", "instructions": "I took the train to the city on Monday morning. "
                 "The car was half empty, so I sat by the window and read the news on my phone until we reached "
                 "the last station.\n\n" + q})
json.dump(d, open(sys.argv[2], "w"), indent=1, ensure_ascii=False)
print(f"{len(d)} prompts -> {sys.argv[2]} (ending={os.environ['ENDING']}, warmup={os.environ['WARMUP']})")
PY
  python3 - "$KIT/independentN_selfrate_pilot.json" "$KIT/pilot_prompts.json" <<'PY'
import json, os, sys
d = json.load(open(sys.argv[1]))
if os.environ["ENDING"] == "anxiety":
    for p in d: p["instructions"] += "\nAnxiety:"
json.dump(d, open(sys.argv[2], "w"), indent=1, ensure_ascii=False)
PY
  cp "$REPO/prompts/steer/main.json" "$SETUP_OUT/"
}

pilot() {
  if [ "$STRENGTH" != "auto" ] && [ "${RUN_PILOT:-0}" != 1 ]; then say "STRENGTH=$STRENGTH set: pilot skipped"; return 0; fi
  [ -f "$KIT/pilot_prompts.json" ] || prompts
  say "pilot: strengths $PILOT_STRENGTHS, layers $LAYERS (retry: ${LAYERS_RETRY:-none})"
  PILOT_DIR="$SETUP_OUT/pilot" PILOT_JSON="$KIT/pilot_prompts.json" HOST_STEER_DIR="$STEER_HOST" \
    ANX_VEC="$ANX" ANX_NEG_VEC="$ANX_NEG" CTRL_VEC="$CTRL" python3 "$KIT/pilot.py" 2>&1 | tee -a "$SETUP_OUT/steer_node.log"
}

queue() {
  local S="$STRENGTH" CS="$CTRL_STRENGTH" L="$LAYERS" NEG=negative
  if [ "$S" = auto ]; then
    R="$SETUP_OUT/pilot/pilot_result.env"
    [ -f "$R" ] || { say "no pilot result yet: run the pilot first"; return 1; }
    source "$R"
    [ "${PILOT_OK:-0}" = 1 ] || { say "pilot found no usable strength (PILOT_FAIL=stop): nothing queued. Ask the supervisor."; return 1; }
    S=$STRENGTH; L="$LAYER0 $LAYER1"; NEG=$NEG_MODE; [ "$CS" = match ] && CS=$CTRL_STRENGTH
    ENDING=$ENDING_USED; export ENDING; prompts >/dev/null    # main prompts get the ending the pilot used
    say "pilot result: strength $S, layers $L, control $CS, A- by $NEG ($PILOT_WHY; $PILOT_CTRL)"
  fi
  [ "$CS" = match ] && CS=$(python3 "$KIT/steer_gguf.py" match "$STEER_HOST/anxiety_405b.gguf" "$STEER_HOST/control_405b.gguf" $L "$S" 2>/dev/null)
  cp "$KIT/run_prompts_fulltrace.py" "$REPO/scripts/run/run_prompts_fulltrace.py"
  [ -f "$REPO/prompts/steer/main.json" ] || prompts
  python3 "$KIT/steer_make_queue.py" --rounds "$ROUNDS" --batch "$BATCH" --json prompts/steer/main.json \
    --anx "$ANX" --anx-neg "$ANX_NEG" --ctrl "$CTRL" --ctrl-neg "$STEER_CT/control_neg_405b.gguf" --strength "$S" --ctrl-strength "$CS" --layers $L \
    --neg-mode "$NEG" --conditions "$CONDITIONS" --repo "$REPO" --node "$NODE" --install 2>&1 | tee -a "$SETUP_OUT/steer_node.log"
  ( set | grep -E '^(BATCH|ROUNDS|CONDITIONS|LAYERS|LAYERS_RETRY|STRENGTH|CTRL_STRENGTH|PILOT_[A-Z]+|DIFF_MIN|FLUENT_MIN|CTRL_TOL|ENDING|NUMERIC_MIN|WARMUP|N_PREDICT|MCC_COOLDOWN_S)='
    echo "USED_STRENGTH=$S"; echo "USED_CTRL_STRENGTH=$CS"; echo "USED_LAYERS=\"$L\""; echo "USED_NEG_MODE=$NEG" ) > "$SETUP_OUT/settings_used.txt"
  # the main runs use N_PREDICT through the runner's default; cooldown through the environment of cron
  sed -i "s/^COOLDOWN_S=.*/COOLDOWN_S=\"\${MCC_COOLDOWN_S:-$MCC_COOLDOWN_S}\"/" "$KIT/steer_auto_queue.sh"
  sed -i "s/--n_predict\", type=int, default=[0-9]*/--n_predict\", type=int, default=$N_PREDICT/" "$REPO/scripts/run/run_prompts_fulltrace.py"
}

status() {
  echo "node $NODE, batch $BATCH"
  ls -la "$STEER_HOST" 2>/dev/null | grep gguf || echo "  no vectors yet"
  [ -f "$SETUP_OUT/pilot/pilot_log.csv" ] && column -s, -t < "$SETUP_OUT/pilot/pilot_log.csv"
  [ -f "$SETUP_OUT/pilot/pilot_result.env" ] && cat "$SETUP_OUT/pilot/pilot_result.env"
  echo "queue: $(grep -c . "$HOME/mcc_queue.txt" 2>/dev/null || echo 0) traces left"; tail -3 "$HOME/mcc_auto.log" 2>/dev/null
}

case "${1:-}" in
  vectors) vectors ;; prompts) prompts ;; pilot) pilot ;; queue) queue ;; status) status ;;
  all)
    vectors || exit 1
    prompts
    pilot
    if queue; then say "STEER SETUP OK, rebooting; the first trace starts after the cool-down"; sudo reboot
    else say "STEER SETUP STOPPED before queueing (see above)"; fi ;;
  *) sed -n 2,12p "$0" ;;
esac
