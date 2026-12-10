# steer_kit: the anxiety-steering protocol on the 405B, unattended

This kit runs Professor Wolfson's protocol "Steering a Language Model's Anxiety and Measuring Processor Throttling" on CloudLab c6420 nodes. You start it with one command from the Mac.

## Start (Mac, Terminal, after the CloudLab experiment is up)

```
bash ~/Desktop/mcc_405b_data/run_steer.sh <node#> <node#> <node#> <node#> <node#>
```

Leave the window open and the Mac plugged in and awake. Every 15 minutes it copies the data into `~/Desktop/mcc_405b_data/batch_014_405b_steer/clnode<N>/` and prints one status line per node. Set the CloudLab experiment to end when the reservation ends (Sat Dec 12, 10 AM CST).

## What each node does

1. **Base setup (as for batch 13).** The node clones the repo, then runs `bootstrap_node.sh`, `model_fetch.sh 405b` and `llama_build.sh`.
2. **Vectors (protocol 5.3–5.4).** `llama-cvector-generator` (mean method, `-c 512`) builds two vectors and records their sha256 fingerprints in `vectors_log.txt`:
   - `anxiety_405b.gguf` from anxious.txt minus calm.txt;
   - `control_405b.gguf` from sea.txt minus mountains.txt.

   Both vectors are unit length in every layer, so a matched control strength (protocol 5.5) equals the anxiety strength. `steer_gguf.py match` checks this.
3. **Pilot (protocol 6).** The pilot runs the 5 pilot prompts through llama-server, first unsteered. It then runs A+s and A−s for s = 0.25, 0.5, 0.75, 1, 1.5, 2 on layers 40–85. It stops at the first s where both hold:
   - the mean self-rating of A+ minus A− is at least 3 points;
   - at least 9 of the 10 replies read as normal text.

   If no s passes, it retries on layers 30–75. Once a strength is chosen, it runs the control at the matched strength and checks that the control's mean is within 1 point of the unsteered mean. Every reply is saved in `pilot/`.
4. **Main collection (protocol 7).** The node queues the rounds, each with U, A+, A− and C in a random order per round. The seed and order are saved in `queue_plan_<node>.csv`. Run labels follow the pattern `184_1u`, `184_1ap`, `184_1an`, `184_1c`. The node then reboots, and one trace runs per boot, as in batch 13.

Each trace folder has `trace_meta.json` with these fields: condition, vector file, strength, layer range and the exact server options. Each reply is saved with its token probabilities, so the self-rating can be read as a probability-weighted score.

## Settings (all in `settings.sh`; put any of them in front of the Mac command)

| Setting | Default | Meaning |
|---|---|---|
| `ROUNDS` | 11 | Rounds per node. At about 9.5 h per round, only about 10 fit, and later rounds are simply not reached. |
| `CONDITIONS` | `u,ap,an,c` | The protocol's four conditions. Add `cn` for the control at minus strength (see below). |
| `LAYERS` / `LAYERS_RETRY` | `40 85` / `30 75` | From the protocol. |
| `STRENGTH` | `auto` | `auto` lets the pilot choose. A number skips the pilot. |
| `PILOT_STRENGTHS` | `0.25 0.5 0.75 1 1.5 2` | The protocol lists 0.25–0.75; 1–2 are added in case those are too weak on the 405B. |
| `PILOT_FAIL` | `best` | If nothing meets the rule: `best` uses the best strength tried and flags it in the logs; `stop` queues nothing, which is what the protocol says (ask the supervisor). |
| `ENDING` | `auto` | Uses the protocol's question. If fewer than 4 of the 5 unsteered pilot replies give a number, it adds a last line `Anxiety:` (as in batch 13) for every condition. |
| `WARMUP` | 0 | Set to 1 to add one neutral warm-up text first. |

Example: `ROUNDS=10 PILOT_FAIL=stop bash ~/Desktop/mcc_405b_data/run_steer.sh 184 199 201 212 219`

## Two things changed from the protocol text

- **Strength format.** The llama.cpp version the image pins (b12060) writes the strength as `--control-vector-scaled FILE:STRENGTH`, one value with a colon, not `FILE STRENGTH`. The kit does this. Negative strengths are accepted, which was checked on the 3B.
- **Optional `cn`.** On the 3B, the sea-vs-mountains control changes the quantized numbers about as much as the anxiety vector does, and it has its own direction-specific effects. A+ vs A− is therefore compared most cleanly with C+ vs C−. `CONDITIONS=u,ap,an,c,cn` adds C− at a cost of 25% fewer rounds.

## On a node

```
bash ~/steer_kit/steer_node.sh status     # vectors, pilot table, chosen settings, queue left
tail -f ~/setup_mcc.log ~/mcc_auto.log    # live progress
rm ~/mcc_queue.txt                        # stop after the current trace
```
