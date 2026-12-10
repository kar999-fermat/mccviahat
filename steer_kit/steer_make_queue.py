#!/usr/bin/env python3
"""steer_make_queue.py: queue the main collection (protocol Phase 3) for steer_auto_queue.sh.

Each round runs the four conditions once, in an order drawn at random for that round:
    U  (unsteered)   A+ (anxiety vector, +strength)   A- (anxiety vector, -strength)   C (control vector)
Run labels: <node>_<round>u, _<round>ap, _<round>an, _<round>c (protocol Section 7); optional _<round>cn.
The seed and the drawn order are saved to <output root>/queue_plan_<node>.csv.

Queue line: <prompt json> <label> <run label> <output root> <condition> <vector or -> <strength> <first layer> <last layer>
"""
import argparse, csv, random, re, socket, subprocess, time
from pathlib import Path

LABELS = {"u": ("U", "unsteered"), "ap": ("A+", "anxiety_plus"), "an": ("A-", "anxiety_minus"), "c": ("C", "control"),
          "cn": ("C-", "control_minus")}   # cn is optional (not in the protocol): control vector at -strength


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rounds", type=int, required=True)
    ap.add_argument("--batch", required=True)
    ap.add_argument("--json", required=True, help="main prompt file, relative to the repo")
    ap.add_argument("--anx", required=True, help="anxiety vector, path inside the container")
    ap.add_argument("--anx-neg", required=True, help="reversed anxiety vector (used when NEG_MODE=swapped)")
    ap.add_argument("--ctrl", required=True, help="control vector, path inside the container")
    ap.add_argument("--ctrl-neg", default="", help="reversed control vector (for cn when NEG_MODE=swapped)")
    ap.add_argument("--strength", type=float, required=True)
    ap.add_argument("--ctrl-strength", type=float, required=True)
    ap.add_argument("--layers", type=int, nargs=2, required=True)
    ap.add_argument("--neg-mode", choices=["negative", "swapped"], default="negative")
    ap.add_argument("--conditions", default="u,ap,an,c")
    ap.add_argument("--start-round", type=int, default=1)
    ap.add_argument("--node", default="", help="node number for the run labels (default: from the host name)")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--repo", default=str(Path.home() / "mccviahat"))
    ap.add_argument("--queue", default=str(Path.home() / "mcc_queue.txt"))
    ap.add_argument("--install", action="store_true", help="add the @reboot cron entry for steer_auto_queue.sh")
    a = ap.parse_args()

    host = socket.getfqdn() or socket.gethostname()
    m = re.search(r"clnode(\d+)", host)
    node = a.node or (m.group(1) if m else socket.gethostname().split(".")[0])
    seed = a.seed if a.seed is not None else random.SystemRandom().randrange(1, 10**9)
    rng = random.Random(seed)
    outroot = f"data/raw/fulltrace/{a.batch}"
    l0, l1 = a.layers
    s = a.strength
    steer = {"u": ("-", 0.0), "ap": (a.anx, s),
             "an": (a.anx, -s) if a.neg_mode == "negative" else (a.anx_neg, s),
             "c": (a.ctrl, a.ctrl_strength),
             "cn": (a.ctrl, -a.ctrl_strength) if a.neg_mode == "negative" else (a.ctrl_neg, a.ctrl_strength)}
    conds = [c.strip() for c in a.conditions.split(",") if c.strip()]
    lines, rows, pos = [], [], 0
    for k in range(a.start_round, a.start_round + a.rounds):
        order = conds[:]; rng.shuffle(order)
        for i, c in enumerate(order, 1):
            pos += 1
            cond, label = LABELS[c]; vec, st = steer[c]; run = f"{node}_{k}{c}"
            lines.append(f"{a.json} {label} {run} {outroot} {cond} {vec} {st:g} {l0} {l1}")
            rows.append(dict(position=pos, round=k, order_in_round=i, condition=cond, label=label, run_label=run,
                             prompt_json=a.json, vector=vec, strength=f"{st:g}", layer_range=f"{l0}-{l1}" if vec != "-" else ""))
    Path(a.queue).write_text("\n".join(lines) + "\n")
    plan_dir = Path(a.repo) / outroot; plan_dir.mkdir(parents=True, exist_ok=True)
    with open(plan_dir / f"queue_plan_{node}.csv", "w", newline="") as f:
        f.write(f"# node={node} seed={seed} created={time.strftime('%Y-%m-%d %H:%M:%S %Z')}\n")
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(f"Node {node}, seed {seed}: {len(lines)} traces queued in {a.queue}")
    for r in rows:
        print(f"  round {r['round']:>2} #{r['order_in_round']}  {r['run_label']:<10} {r['condition']:<2} {r['vector']} {r['strength']}")
    if a.install:
        script = Path(__file__).resolve().parent / "steer_auto_queue.sh"
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout.splitlines()
        keep = [x for x in cur if "auto_queue.sh" not in x]          # never two queues at once
        subprocess.run(["crontab", "-"], input="\n".join(keep + [f"@reboot {script}"]) + "\n", text=True, check=True)
        print(f"cron: @reboot {script}")


if __name__ == "__main__":
    main()
