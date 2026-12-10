# settings.sh: every choice the protocol leaves open, in one place. Each can also be set in the
# environment (MCC_STEER_<NAME> is not needed: plain NAME=value before the command works).
# The values below are the defaults used when nothing is set.

: "${BATCH:=batch_014_405b_steer}"     # output folder: data/raw/fulltrace/$BATCH
: "${ROUNDS:=11}"                      # rounds per node (4 traces each). ~9.5 h per round on the 405B;
                                       # extra rounds are simply not reached before the reservation ends
: "${CONDITIONS:=u,ap,an,c}"           # U, A+, A-, C (protocol Section 4). Add cn for a fifth condition,
                                       # the control vector at minus strength (not in the protocol; lets
                                       # A+ vs A- be compared with C+ vs C-, see README)
: "${LAYERS:=40 85}"                   # steered layers for the 405B (protocol 6)
: "${LAYERS_RETRY:=30 75}"             # tried if no strength works on LAYERS (protocol 6); empty = don't
: "${STRENGTH:=auto}"                  # auto = chosen by the pilot; a number = use it and skip the pilot
: "${CTRL_STRENGTH:=match}"            # match = protocol 5.5 (equal size to the anxiety push); or a number
: "${PILOT_STRENGTHS:=0.25 0.5 0.75 1 1.5 2}"   # protocol lists 0.25-0.75; 1-2 added in case those are too weak
: "${PILOT_NPREDICT:=24}"              # tokens per pilot reply (enough for the number and a sentence)
: "${DIFF_MIN:=3}"                     # pilot rule: A+ minus A- mean self-rating, in points (protocol 6)
: "${FLUENT_MIN:=9}"                   # pilot rule: replies of 10 that must read as normal text (protocol 6)
: "${CTRL_TOL:=1}"                     # control's mean self-rating must be within this of U (protocol 6)
: "${PILOT_FAIL:=best}"                # no strength meets the rule: best = run with the best one tried and
                                       # flag it; stop = queue nothing and wait (protocol says ask supervisor)
: "${ENDING:=auto}"                    # protocol = the question exactly as in the protocol;
                                       # anxiety = same question plus a final line "Anxiety:" (as in batch 13);
                                       # auto = protocol, unless fewer than NUMERIC_MIN of the 5 unsteered
                                       # pilot replies give a number, then anxiety (same for every condition)
: "${NUMERIC_MIN:=4}"
: "${WARMUP:=0}"                       # 1 = put one extra neutral warm-up text first (the analysis drops
                                       # the first prompt of each trace anyway)
: "${N_PREDICT:=50}"                   # tokens per reply in the main runs (as in batch 13)
: "${MCC_COOLDOWN_S:=600}"             # pause after each reboot before a trace starts (as in batch 13)
export BATCH ROUNDS CONDITIONS LAYERS LAYERS_RETRY STRENGTH CTRL_STRENGTH PILOT_STRENGTHS PILOT_NPREDICT \
       DIFF_MIN FLUENT_MIN CTRL_TOL PILOT_FAIL ENDING NUMERIC_MIN WARMUP N_PREDICT MCC_COOLDOWN_S
