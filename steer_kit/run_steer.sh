#!/bin/bash
# run_steer.sh: start the anxiety-steering protocol on CloudLab nodes from this Mac, then copy the
# data back every 15 minutes.
#
# Usage (on the Mac, in Terminal):
#   bash ~/Desktop/mcc_405b_data/run_steer.sh <node#> [<node#> ...]
# Example:
#   bash ~/Desktop/mcc_405b_data/run_steer.sh 184 199 201 212 219
# Any setting from steer_kit/settings.sh can go in front, e.g.
#   ROUNDS=10 PILOT_STRENGTHS="0.5 1 1.5" bash ~/Desktop/mcc_405b_data/run_steer.sh 184 199 201 212 219
#
# On each node (in a detached tmux session, so the Mac can disconnect):
#   clone the repo, bootstrap_node.sh, model_fetch.sh 405b, llama_build.sh   (as for batch 13)
#   steer_kit/steer_node.sh all: make the anxiety and control vectors, run the pilot to choose the
#   strength, queue the randomized U / A+ / A- / C rounds, reboot. After that one trace runs per boot.
# Copies <batch>/ (traces + steer_setup_<node>/ with vectors, pilot replies and settings),
#   mcc_auto.log and setup_mcc.log into ~/Desktop/mcc_405b_data/<batch>/clnode<N>/.
# Keep the Mac plugged in, awake and this window open. Ctrl+C stops copying only (runs continue).
# Set the CloudLab experiment to end when the reservation ends.

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
# the kit folder: next to this script (Mac layout) or this script's own folder (repo layout)
KIT="$HERE/steer_kit"; [ -d "$KIT" ] || KIT="$HERE"
if [ $# -lt 1 ]; then sed -n 2,20p "$0"; exit 1; fi
USERNAME="${CL_USER:-ayush375}"
NODES="$*"
if [ -z "${HF_TOKEN:-}" ]; then   # reuse the token already saved in run_405b.sh
  HF_TOKEN="$(sed -n "s/^export HF_TOKEN='\(.*\)'/\1/p" "$HERE/run_405b.sh" 2>/dev/null)"
fi
[ -n "$HF_TOKEN" ] || { echo "Set HF_TOKEN first (export HF_TOKEN=hf_...)"; exit 1; }
BATCH="${BATCH:-batch_014_405b_steer}"
DEST="${MCC_DEST:-$HERE/$BATCH}"
REPO_URL="${MCC_REPO_URL:-https://github.com/kar999-fermat/mccviahat.git}"
BRANCH="${MCC_BRANCH:-faster-405b}"
SSHOPT="-o StrictHostKeyChecking=accept-new -o ConnectTimeout=20 -o ServerAliveInterval=30"
# settings given on the Mac are passed to the nodes
PASS="BATCH=$BATCH"
for v in ROUNDS CONDITIONS LAYERS LAYERS_RETRY STRENGTH CTRL_STRENGTH PILOT_STRENGTHS PILOT_NPREDICT DIFF_MIN \
         FLUENT_MIN CTRL_TOL PILOT_FAIL ENDING NUMERIC_MIN WARMUP N_PREDICT MCC_COOLDOWN_S; do
  [ -n "${!v:-}" ] && PASS="$PASS $v='${!v}'"
done

read -r -d '' NODE_SCRIPT <<NODE
#!/bin/bash
# a node whose base setup already finished skips straight to the steering setup
grep -q "BASE SETUP OK" ~/setup_mcc.log 2>/dev/null && touch ~/.mcc_base_ok
exec > ~/setup_mcc.log 2>&1
set -x
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
if [ ! -f ~/.mcc_base_ok ]; then
  cd ~
  [ -d mccviahat ] || git clone $REPO_URL mccviahat
  cd ~/mccviahat && git switch $BRANCH || { echo "SETUP FAILED: git"; exit 1; }
  bash scripts/node/bootstrap_node.sh || { echo "SETUP FAILED: bootstrap"; exit 1; }
  # Hugging Face sometimes refuses a download (403); finished parts are kept, so just try again
  GOT=0
  for try in 1 2 3 4 5; do
    sg docker -c "export HF_TOKEN=$HF_TOKEN; cd ~/mccviahat && bash scripts/model/model_fetch.sh 405b" && { GOT=1; break; }
    echo "model download try \$try failed; retrying in 60 s"; sleep 60
  done
  [ \$GOT = 1 ] || { echo "SETUP FAILED: model download (5 tries)"; exit 1; }
  sg docker -c "cd ~/mccviahat && bash scripts/model/llama_build.sh" || { echo "SETUP FAILED: model/build"; exit 1; }
  touch ~/.mcc_base_ok
fi
echo "BASE SETUP OK \$(date); starting the steering setup (vectors, pilot, queue)"
sg docker -c "export NODE=\$NODE $PASS; bash ~/steer_kit/steer_node.sh all"
NODE

echo "=== Starting on: $NODES ($(date))"
for n in $NODES; do
  H="clnode$n.clemson.cloudlab.us"
  ssh-keygen -R "$H" >/dev/null 2>&1
  if ! { ssh $SSHOPT "$USERNAME@$H" "mkdir -p ~/steer_kit" && scp $SSHOPT -rq "$KIT/." "$USERNAME@$H:~/steer_kit/"; }; then echo "  clnode$n: COULD NOT CONNECT"; continue; fi
  if printf '%s\n' "$NODE_SCRIPT" | ssh $SSHOPT "$USERNAME@$H" 'cat > ~/setup_mcc.sh && chmod +x ~/setup_mcc.sh && tmux kill-session -t setup 2>/dev/null; tmux new -d -s setup "NODE='"$n"' bash ~/setup_mcc.sh"'; then
    echo "  clnode$n: started (download + build, then vectors, then pilot; then it reboots and the traces begin)"
  else
    echo "  clnode$n: COULD NOT START"
  fi
done

echo "=== Copy loop: every 15 min into $DEST  (Ctrl+C stops copying; the runs continue)"
mkdir -p "$DEST"
KEEPAWAKE=""; command -v caffeinate >/dev/null && KEEPAWAKE="caffeinate -i"
$KEEPAWAKE bash -c '
while true; do
  echo "--- $(date)"
  for n in '"$NODES"'; do
    d='"$DEST"'/clnode$n; mkdir -p "$d"
    R='"$USERNAME"'@clnode$n.clemson.cloudlab.us
    for src in "mccviahat/data/raw/fulltrace/'"$BATCH"'/" mcc_auto.log setup_mcc.log; do
      rsync -a --timeout=120 -e "ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20" "$R:$src" "$d/" 2>/dev/null
    done
    traces=$(ls -d "$d"/${n}_* 2>/dev/null | wc -l | tr -d " ")
    last=$(tail -1 "$d/mcc_auto.log" 2>/dev/null || tail -1 "$d/steer_setup_$n/steer_node.log" 2>/dev/null || tail -1 "$d/setup_mcc.log" 2>/dev/null)
    echo "  clnode$n: $traces traces | ${last:0:100}"
  done
  sleep 900
done'
