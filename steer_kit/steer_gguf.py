#!/usr/bin/env python3
"""steer_gguf.py: small tools for llama.cpp control-vector files (pure Python, no numpy needed).

  python3 steer_gguf.py norms   VEC.gguf                    per-layer length of the direction
  python3 steer_gguf.py negate  IN.gguf OUT.gguf            same file with every direction reversed
  python3 steer_gguf.py match   ANX.gguf CTRL.gguf L0 L1 S  control strength that changes the model as much
                                                            as the anxiety vector at strength S (protocol 5.5)
"""
import math, struct, sys
from array import array

GGUF_TYPES = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}


def read_gguf(path):
    b = open(path, "rb").read()
    o = 0
    def take(fmt):
        nonlocal o
        v = struct.unpack_from("<" + fmt, b, o); o += struct.calcsize("<" + fmt); return v[0]
    def string():
        nonlocal o
        n = take("Q"); s = b[o:o + n].decode("utf-8", "replace"); o += n; return s
    def value(t):
        if t == 8: return string()
        if t == 9:
            et = take("I"); n = take("Q"); return [value(et) for _ in range(n)]
        return take(GGUF_TYPES[t])
    if b[:4] != b"GGUF": raise SystemExit(f"{path}: not a GGUF file")
    o = 4; take("I"); nt = take("Q"); nkv = take("Q")
    kv = {}
    for _ in range(nkv):
        k = string(); t = take("I"); kv[k] = value(t)
    tensors = []
    for _ in range(nt):
        name = string(); nd = take("I"); dims = [take("Q") for _ in range(nd)]; typ = take("I"); off = take("Q")
        tensors.append((name, dims, typ, off))
    align = kv.get("general.alignment", 32)
    data0 = (o + align - 1) // align * align
    out = {}
    for name, dims, typ, off in tensors:
        if typ != 0: raise SystemExit(f"{path}: tensor {name} is not F32")
        n = math.prod(dims); a = array("f"); a.frombytes(b[data0 + off:data0 + off + 4 * n])
        out[name] = (a, data0 + off)
    return b, out


def layers(vecs):
    return {int(k.split(".")[1]): a for k, (a, _) in vecs.items() if k.startswith("direction.")}


def norm(a):
    return math.sqrt(sum(x * x for x in a))


def main():
    if len(sys.argv) < 3: raise SystemExit(__doc__)
    cmd = sys.argv[1]
    if cmd == "norms":
        _, v = read_gguf(sys.argv[2])
        for il, a in sorted(layers(v).items()): print(f"{il}\t{norm(a):.6f}")
    elif cmd == "negate":
        raw, v = read_gguf(sys.argv[2]); buf = bytearray(raw)
        for a, off in v.values():
            neg = array("f", (-x for x in a)); buf[off:off + 4 * len(a)] = neg.tobytes()
        open(sys.argv[3], "wb").write(bytes(buf)); print(f"wrote {sys.argv[3]}")
    elif cmd == "match":
        _, va = read_gguf(sys.argv[2]); _, vc = read_gguf(sys.argv[3])
        l0, l1, s = int(sys.argv[4]), int(sys.argv[5]), float(sys.argv[6])
        la, lc = layers(va), layers(vc)
        rng = [il for il in range(l0, l1 + 1) if il in la and il in lc]
        na = sum(norm(la[il]) for il in rng) / len(rng); nc = sum(norm(lc[il]) for il in rng) / len(rng)
        print(f"{s * na / nc:.4f}")
        print(f"layers {rng[0]}-{rng[-1]}: mean length anxiety {na:.4f}, control {nc:.4f}", file=sys.stderr)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
