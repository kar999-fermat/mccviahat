#!/usr/bin/env bash
# steer_auto_queue.sh: run one queued steering trace per boot, then reboot for the next one.
# Same as scripts/run/auto_queue.sh, but each queue line also carries the condition and the
# steering settings, which go to run_prompts_fulltrace.py (and from there to llama-server).
# Progress: tail -f ~/mcc_auto.log      Stop early: rm ~/mcc_queue.txt
QUEUE="${MCC_QUEUE:-$HOME/mcc_queue.txt}"
LOG="$HOME/mcc_auto.log"
STAMP="$HOME/.mcc_reboot_requested"
COOLDOWN_S="${MCC_COOLDOWN_S:-600}"
REPO="${REPO:-$HOME/mccviahat}"
exec >>"$LOG" 2>&1
cd "$REPO" || exit 1
BOOT_TIME="$(uptime -s 2>/dev/null)"
echo "=== $(date '+%F %T') boot (node up since ${BOOT_TIME:-unknown})"
if [ -f "$STAMP" ]; then
  REQ="$(cat "$STAMP")"
  [ -n "$BOOT_TIME" ] && echo "    reboot requested at $REQ -> node up at $BOOT_TIME ($(( $(date -d "$BOOT_TIME" +%s) - $(date -d "$REQ" +%s) ))s)"
  rm -f "$STAMP"
fi
LINE="$(grep -v '^[[:space:]]*$' "$QUEUE" 2>/dev/null | head -n1)"
if [ -z "$LINE" ]; then echo "Queue empty: all done."; exit 0; fi
grep -v '^[[:space:]]*$' "$QUEUE" | tail -n +2 > "$QUEUE.tmp" && mv "$QUEUE.tmp" "$QUEUE"
read -r JSON LABEL RUN OUTROOT COND VEC STRENGTH L0 L1 <<< "$LINE"
STEER=()
[ "${VEC:--}" != "-" ] && STEER=(--cvec "$VEC" --cvec_strength "$STRENGTH" --cvec_layers "$L0" "$L1")
echo "    next: $RUN ($COND, $LABEL${STEER:+, $VEC x $STRENGTH, layers $L0-$L1}) -> $OUTROOT"
echo "    cooling down ${COOLDOWN_S}s before starting..."
sleep "$COOLDOWN_S"
for _ in $(seq 1 30); do docker info >/dev/null 2>&1 && break; sleep 10; done
echo ">>> $(date '+%F %T') starting $RUN"
python3 scripts/run/run_prompts_fulltrace.py --json "$JSON" --label "$LABEL" --run_label "$RUN" \
  --output-root "$OUTROOT" --condition "$COND" ${STEER[@]+"${STEER[@]}"}
python3 scripts/run/check_trace.py "$OUTROOT/$RUN"
echo ">>> $(date '+%F %T') finished $RUN"
if grep -q '[^[:space:]]' "$QUEUE" 2>/dev/null; then
  echo "    $(grep -c '[^[:space:]]' "$QUEUE") trace(s) left; rebooting."
  date '+%F %T' > "$STAMP"
  sudo reboot
else
  echo "Queue empty: all done."
fi
