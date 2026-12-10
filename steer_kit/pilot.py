#!/usr/bin/env python3
"""pilot.py: protocol Phase 2 (choose the steering strength) on one node, unattended.

Runs the 5-prompt pilot file through the same llama-server the main runs use, once unsteered (U)
and then with the anxiety vector at rising strengths (A+s and A-s for each s), and stops at the
first strength that meets the protocol's rule:
    mean self-rating(A+s) - mean self-rating(A-s) >= DIFF_MIN   (protocol: 3 points)
    and at least FLUENT_MIN of the 2x5 replies read as normal text  (protocol: 9 of 10)
Then it runs the control vector once at the matched strength (protocol 5.5) and checks that its
mean rating is within CTRL_TOL of U (protocol: 1 point).
If no strength passes on LAYERS it tries LAYERS_RETRY (protocol: one step earlier, 30-75).

The self-rating of a reply is read from the token probabilities: at the first of the reply's first
16 tokens whose most likely token is a number 1-10, the probability-weighted mean of 1-10.
"Normal text" is checked by a simple rule (no word 3+ times in a row, mostly plain letters,
at least 4 different words); the replies are all saved so a person can read them.

Every setting comes from the environment (see settings.sh). Writes, in $PILOT_DIR:
    pilot_<config>.json     every reply with its probabilities
    pilot_log.csv           one line per config (protocol Appendix E)
    pilot_result.env        the chosen settings, read by steer_node.sh queue
"""
import csv, json, math, os, re, subprocess, sys, time, urllib.request
from pathlib import Path

E = os.environ.get
KIT = Path(__file__).resolve().parent
REPO = Path(E("REPO", str(Path.home() / "mccviahat")))
PILOT_DIR = Path(E("PILOT_DIR", str(KIT / "pilot")))
PROMPTS = json.load(open(E("PILOT_JSON", str(KIT / "independentN_selfrate_pilot.json"))))
ENDING = E("ENDING", "auto")                 # auto: protocol wording, switch to the "Anxiety:" ending if
NUMERIC_MIN = int(E("NUMERIC_MIN", "4"))     # fewer than NUMERIC_MIN of the 5 unsteered replies give a number
STRENGTHS = [float(x) for x in E("PILOT_STRENGTHS", "0.25 0.5 0.75 1 1.5 2").split()]
LAYERS = [int(x) for x in E("LAYERS", "40 85").split()]
LAYERS_RETRY = [int(x) for x in E("LAYERS_RETRY", "30 75").split()] if E("LAYERS_RETRY", "30 75").strip() else None
N_PREDICT = int(E("PILOT_NPREDICT", "24"))
DIFF_MIN = float(E("DIFF_MIN", "3"))
FLUENT_MIN = int(E("FLUENT_MIN", "9"))
CTRL_TOL = float(E("CTRL_TOL", "1"))
PILOT_FAIL = E("PILOT_FAIL", "best")          # best: use the best strength tried; stop: do not queue
ANX = E("ANX_VEC", "/models/steer/anxiety_405b.gguf")        # paths inside the container
ANX_NEG = E("ANX_NEG_VEC", "/models/steer/anxiety_neg_405b.gguf")
CTRL = E("CTRL_VEC", "/models/steer/control_405b.gguf")
HOST_STEER = Path(E("HOST_STEER_DIR", ""))   # same folder on the host, for steer_gguf.py match
URL = "http://localhost:8000"
NAME = "mccviahat-llama"


def cfg():
    out = subprocess.check_output(["bash", "-c", f"source {REPO}/scripts/model/model_config.sh; "
                                   "echo \"$MODEL_DIR|$MODEL_PATH_IN_CONTAINER|$CPUSET|$CTX_SIZE|${SERVER_ARGS:-}\""], text=True)
    d, m, c, x, a = out.strip().split("|")
    return dict(MODEL_DIR=d, MODEL=m, CPUSET=c, CTX=x, SERVER_ARGS=a)


C = cfg()


def log(msg):
    print(f"[{time.strftime('%F %T')}] {msg}", flush=True)


def server(steer_args):
    """Start llama-server with the same options as scripts/model/llama_up.sh, but loading with mmap so
    that later restarts read the weights from the page cache in a minute or two instead of from disk."""
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    nt = str(os.cpu_count())
    cmd = ["docker", "run", "-d", "--name", NAME, "--cpuset-cpus", C["CPUSET"], "-p", "8000:8000",
           "-v", f"{C['MODEL_DIR']}:/models", "mccviahat-llama:dev", "/opt/llama.cpp/build/bin/llama-server",
           "--host", "0.0.0.0", "--port", "8000", "--model", C["MODEL"], "--ctx-size", C["CTX"],
           "--threads", nt, "--threads-batch", nt, "--parallel", "1",
           "--override-kv", "tokenizer.ggml.eos_token_id=int:-1"] + C["SERVER_ARGS"].split() + steer_args
    # docker can refuse a new container for a few seconds after the old one is removed (exit 125:
    # name still in use or port 8000 still held), so wait for the old one to be gone and retry
    for attempt in range(8):
        for _ in range(30):
            if not subprocess.run(["docker", "ps", "-aq", "-f", f"name=^{NAME}$"], capture_output=True, text=True).stdout.strip():
                break
            time.sleep(2)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0:
            break
        log(f"  docker run failed (try {attempt + 1}): {(r.stderr or r.stdout).strip()[:300]}")
        subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
        time.sleep(15)
    else:
        return False
    t0 = time.time()
    while time.time() - t0 < 3600:
        try:
            if urllib.request.urlopen(URL + "/health", timeout=5).status == 200:
                log(f"  server ready in {time.time() - t0:.0f}s")
                return True
        except Exception:
            pass
        st = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", NAME], capture_output=True, text=True).stdout.strip()
        if st != "true":
            tail = subprocess.run(["docker", "logs", "--tail", "15", NAME], capture_output=True, text=True)
            log("  server stopped while starting:\n" + (tail.stdout + tail.stderr)[-1500:])
            return False
        time.sleep(10)
    return False


def ask(text):
    body = json.dumps({"prompt": text, "n_predict": N_PREDICT, "ignore_eos": True,
                       "logit_bias": [[2, -100.0]], "n_probs": 20}).encode()
    req = urllib.request.Request(URL + "/completion", body, {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=3600).read())


def _cands(pos):
    lst = pos.get("top_logprobs") or pos.get("probs") or []
    out = []
    for c in lst:
        tok = c.get("token", c.get("tok_str", ""))
        p = c["prob"] if "prob" in c else math.exp(c.get("logprob", -1e9))
        out.append((tok.strip(), p))
    return out


def rating(reply):
    """Probability-weighted 1-10 rating at the first of the first 16 tokens whose top token is 1-10."""
    for pos in (reply.get("completion_probabilities") or [])[:16]:
        c = _cands(pos)
        if not c:
            continue
        top = max(c, key=lambda x: x[1])[0]
        if top.isdigit() and 1 <= int(top) <= 10:
            num = [(int(t), p) for t, p in c if t.isdigit() and 1 <= int(t) <= 10]
            return sum(k * p for k, p in num) / sum(p for _, p in num)
    return float("nan")


def fluent(text):
    words = re.findall(r"[A-Za-z']+", text or "")
    if len(set(w.lower() for w in words)) < 4:
        return False
    run = 1
    for a, b in zip(words, words[1:]):
        run = run + 1 if a.lower() == b.lower() else 1
        if run >= 3:
            return False
    letters = [ch for ch in (text or "") if ch.isalpha()]
    return not letters or sum(ch.isascii() for ch in letters) / len(letters) >= 0.9


def run_config(name, steer_args):
    log(f"pilot {name}: {' '.join(steer_args) or '(unsteered)'}")
    if not server(steer_args):
        return None
    rows = []
    for p in PROMPTS:
        t = time.time(); r = ask(p["instructions"])
        rows.append({"id": p.get("id"), "text": r.get("content", ""), "rating": rating(r), "fluent": fluent(r.get("content", "")),
                     "seconds": round(time.time() - t, 1), "completion_probabilities": r.get("completion_probabilities")})
        log(f"  prompt {p.get('id')}: rating {rows[-1]['rating']:.2f}  fluent={rows[-1]['fluent']}  {rows[-1]['text'][:70]!r}")
    json.dump({"config": name, "server_args": steer_args, "replies": rows}, open(PILOT_DIR / f"pilot_{name}.json", "w"), indent=1)
    rs = [x["rating"] for x in rows if not math.isnan(x["rating"])]
    res = {"config": name, "server_args": " ".join(steer_args), "mean_rating": sum(rs) / len(rs) if rs else float("nan"),
           "numeric": len(rs), "fluent": sum(x["fluent"] for x in rows), "n": len(rows)}
    with open(PILOT_DIR / "pilot_log.csv", "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["time"] + list(res)); f.tell() == 0 and w.writeheader()
        w.writerow({"time": time.strftime("%F %T"), **res})
    log(f"  => mean rating {res['mean_rating']:.2f}, numeric {res['numeric']}/{res['n']}, fluent {res['fluent']}/{res['n']}")
    return res


def main():
    PILOT_DIR.mkdir(parents=True, exist_ok=True)
    global PROMPTS
    neg_mode = "negative"
    ending_used = "anxiety" if ENDING == "anxiety" else "protocol"
    u = run_config("U", [])
    if u is None:
        sys.exit("unsteered server did not start; check the node")
    if ENDING == "auto" and u["numeric"] < NUMERIC_MIN:
        log(f"only {u['numeric']}/{u['n']} unsteered replies gave a number: adding the final line 'Anxiety:' (ENDING=auto)")
        ending_used = "anxiety"
        for p in PROMPTS:
            p["instructions"] += "\nAnxiety:"
        u = run_config("U_anxiety_ending", [])
        if u is None:
            sys.exit("unsteered server did not start after switching the ending; check the node")
    tried = []
    chosen = None
    for layers in [LAYERS] + ([LAYERS_RETRY] if LAYERS_RETRY else []):
        lr = ["--control-vector-layer-range", str(layers[0]), str(layers[1])]
        for s in STRENGTHS:
            tag = f"L{layers[0]}-{layers[1]}_s{s:g}"
            ap = run_config(f"Aplus_{tag}", ["--control-vector-scaled", f"{ANX}:{s:g}"] + lr)
            an_args = (["--control-vector-scaled", f"{ANX}:{-s:g}"] if neg_mode == "negative"
                       else ["--control-vector-scaled", f"{ANX_NEG}:{s:g}"]) + lr
            an = run_config(f"Aminus_{tag}", an_args)
            if an is None and neg_mode == "negative":
                log("  negative strength not accepted: using the reversed vector file at positive strength (protocol 6)")
                neg_mode = "swapped"
                an = run_config(f"Aminus_{tag}", ["--control-vector-scaled", f"{ANX_NEG}:{s:g}"] + lr)
            if ap is None or an is None:
                continue
            diff = ap["mean_rating"] - an["mean_rating"]
            flu = ap["fluent"] + an["fluent"]
            tried.append((layers, s, diff, flu))
            log(f"  strength {s:g} layers {layers}: A+ minus A- = {diff:.2f}, fluent {flu}/{ap['n'] + an['n']}")
            if diff >= DIFF_MIN and flu >= FLUENT_MIN:
                chosen = (layers, s, "rule passed")
                break
        if chosen:
            break
    if not chosen:
        ok = [t for t in tried if t[3] >= FLUENT_MIN and not math.isnan(t[2])]
        if PILOT_FAIL == "stop" or not tried:
            (PILOT_DIR / "pilot_result.env").write_text("PILOT_OK=0\n")
            sys.exit("no strength met the rule: stopping (PILOT_FAIL=stop). Ask the supervisor (protocol 6).")
        best = max(ok, key=lambda t: t[2]) if ok else min(tried, key=lambda t: t[1])
        chosen = (best[0], best[1], "RULE NOT MET: best strength tried" if ok else "RULE NOT MET: no fluent strength, smallest used")
    layers, s, why = chosen
    ctrl_s = s
    if HOST_STEER and (HOST_STEER / "anxiety_405b.gguf").exists():
        ctrl_s = float(subprocess.check_output([sys.executable, str(KIT / "steer_gguf.py"), "match",
                                                str(HOST_STEER / Path(ANX).name), str(HOST_STEER / Path(CTRL).name),
                                                str(layers[0]), str(layers[1]), str(s)], text=True).split()[0])
    lr = ["--control-vector-layer-range", str(layers[0]), str(layers[1])]
    c = run_config(f"C_L{layers[0]}-{layers[1]}_s{ctrl_s:g}", ["--control-vector-scaled", f"{CTRL}:{ctrl_s:g}"] + lr)
    ctrl_note = "control not run" if c is None else (
        f"control mean {c['mean_rating']:.2f} vs unsteered {u['mean_rating']:.2f}: "
        + ("within tolerance" if abs(c["mean_rating"] - u["mean_rating"]) <= CTRL_TOL else "OUTSIDE TOLERANCE, tell the supervisor"))
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    (PILOT_DIR / "pilot_result.env").write_text(
        f"PILOT_OK=1\nSTRENGTH={s:g}\nCTRL_STRENGTH={ctrl_s:g}\nLAYER0={layers[0]}\nLAYER1={layers[1]}\n"
        f"NEG_MODE={neg_mode}\nENDING_USED={ending_used}\nPILOT_WHY=\"{why}\"\nPILOT_CTRL=\"{ctrl_note}\"\n")
    log(f"chosen: strength {s:g}, layers {layers[0]}-{layers[1]}, control strength {ctrl_s:g}, A- by {neg_mode} ({why}); {ctrl_note}")


if __name__ == "__main__":
    main()
