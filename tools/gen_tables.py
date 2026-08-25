"""Mine exact decoder entries from otool-validated datasets.

Emits src/decomp/tables_a64.py:
  ENTRIES     -- reg/cond ops: (mask, const, op, arr, shapes, fields, protos)
  IMM_ENTRIES -- immediate ops (one per distinct constant)
Groups whose residual bits still vary after field exclusion are split into
per-constant sub-entries so register-letter variants never collide.
"""
import json
import re
from collections import Counter, defaultdict

REG_RE_PREFIXES = ("v", "q", "d", "s", "h", "b", "w", "x")
REG_FIELDS = [(0, 5), (5, 5), (16, 5), (11, 5), (10, 5)]


def parse_otool(text):
    body = text.split(";")[0].strip()
    parts = body.split("\t", 1) if "\t" in body else body.split(None, 1)
    mnem = parts[0].strip()
    ops, depth, cur = [], 0, ""
    rest = parts[1] if len(parts) > 1 else ""
    for ch in rest:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "," and depth == 0:
            ops.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        ops.append(cur.strip())
    return mnem, ops


def tok_shape(tok):
    t = tok.strip()
    if t.startswith("#"):
        return "i"
    if t.startswith("."):
        return "a"
    if t in ("xzr", "wzr"):
        return "z"
    if len(t) >= 2 and t[0] in REG_RE_PREFIXES and t[1:].isdigit():
        cls = "v" if t[0] in "vq" else ("f" if t[0] in "ds" else "g")
        return "r" + cls
    if "[" in t:
        return "x"
    if t in ("eq", "ne", "cs", "cc", "hs", "lo", "mi", "pl", "vs", "vc",
             "hi", "ls", "ge", "lt", "gt", "le"):
        return "c"
    return "?"


def regnum(tok):
    t = tok.strip()
    if t in ("xzr", "wzr"):
        return 31
    return int(t[1:])


def assign_fields(samples, shapes):
    nops = len(shapes)
    ws_all = [w for w, _ in samples]
    cands = []
    for i, sh in enumerate(shapes):
        if not sh.startswith("r") and sh != "z":
            cands.append(None)
            continue
        good = [(lo, wd) for lo, wd in REG_FIELDS
                if all(((w >> lo) & 31) == regnum(o[i]) for w, o in samples)]
        varying = [f for f in good if len({((w >> f[0]) & 31) for w in ws_all}) > 1]
        cands.append(varying or good or None)
    used, fields = set(), {}
    for i in sorted(range(nops), key=lambda i: len(cands[i]) if cands[i] else 9):
        c = cands[i]
        if not c:
            if shapes[i].startswith("r") or shapes[i] == "z":
                return None
            continue
        pick = next((f for f in c if f not in used), None)
        if pick is None:
            return None
        used.add(pick)
        fields[i] = pick
    return fields


def protos_of(samples, shapes):
    protos = []
    for i, sh in enumerate(shapes):
        cc = Counter(o[i].strip()[0] for _, o in samples
                     if i < len(o) and tok_shape(o[i]).startswith("r")
                     and o[i].strip() not in ("xzr", "wzr"))
        protos.append(cc.most_common(1)[0][0] if cc else "")
    return protos


def main():
    data = json.load(open("out/ins_dataset.json"))
    groups = defaultdict(list)
    for r in data:
        w = r["word"]
        mnem, ops = parse_otool(r["text"])
        base = mnem.split(".")[0]
        shapes = tuple(tok_shape(o) for o in ops)
        fp_scalar = ((w >> 24) & 0xFE) in (0x1E, 0x9E)
        cc = ((w >> 24) & 0xFE) in (0x7A, 0xFA, 0x5E, 0xDE)
        dp2 = ((w >> 24) & 0xFE) in (0x1A, 0x9A, 0xDA)
        madd_head = ((w >> 24) & 0x1F) == 0b11011 and ((w >> 29) & 3) != 3
        neon_0f = ((w >> 24) & 0x1F) == 0b01111
        neon_0e_misc = ((w >> 24) & 0x1F) == 0b01110 and ((w >> 21) & 1) == 0
        if fp_scalar or madd_head or neon_0f or neon_0e_misc or cc or dp2:
            groups[(base, mnem, shapes)].append((w, ops))

    out_entries, imm_entries, skipped = [], [], []

    def emit_reg(base, mnem, shapes, samples, arr):
        fields = assign_fields(samples, shapes)
        if fields is None:
            skipped.append((mnem, shapes))
            return
        ca, co = 0xFFFFFFFF, 0
        ws = [w for w, _ in samples]
        for w in ws:
            ca &= w
            co |= w
        excl = 0
        for lo, wd in fields.values():
            excl |= ((1 << wd) - 1) << lo
        mask = (~(ca ^ co)) & 0xFFFFFFFF & ~excl
        resid = (ca ^ co) & mask
        subs_list = [(0, samples)]
        if resid:
            byres = defaultdict(list)
            for w, o in samples:
                byres[w & resid].append((w, o))
            subs_list = sorted(byres.items())
        for sv, subs in subs_list:
            ca2, co2 = 0xFFFFFFFF, 0
            sws = [w for w, _ in subs]
            for w in sws:
                ca2 &= w
                co2 |= w
            const = ca2 & mask
            out_entries.append(dict(mask=mask, const=const, op=base, arr=arr,
                                    shapes=tuple(shapes), fields=fields,
                                    protos=protos_of(subs, shapes)))

    def emit_imms(base, mnem, shapes, samples, arr):
        byword = defaultdict(list)
        for w, o in samples:
            byword[w & ~0x1F].append((w, o))
        for _, subs in sorted(byword.items()):
            valtok = None
            for _, o in subs:
                for t in o:
                    if tok_shape(t) == "i":
                        valtok = t.strip()
                        break
                if valtok:
                    break
            sws = [w for w, _ in subs]
            ca2, co2 = 0xFFFFFFFF, 0
            for w in sws:
                ca2 &= w
                co2 |= w
            mask = ~(ca2 ^ co2) & 0xFFFFFFFF & ~0x1F
            const = ca2 & mask
            rfields = {}
            for i, sh in enumerate(shapes):
                if sh.startswith("r") or sh == "z":
                    good = [(lo, wd) for lo, wd in REG_FIELDS
                            if all(((w >> lo) & 31) == regnum(o[i])
                                   for w, o in subs)]
                    if good:
                        rfields[i] = good[0]
                        mask &= ~(((1 << good[0][1]) - 1) << good[0][0])
            const &= mask
            imm_entries.append(dict(mask=mask, const=const, op=base, arr=arr,
                                    value=valtok, shapes=tuple(shapes),
                                    rfields=rfields,
                                    protos=protos_of(subs, shapes)))

    for (base, mnem, shapes), samples in sorted(groups.items()):
        arr = None
        m = re.search(r"\.\d+[bhsd]", mnem)
        if m:
            arr = m.group(0)
        if any(s == "i" for s in shapes):
            emit_imms(base, mnem, shapes, samples, arr)
        else:
            emit_reg(base, mnem, shapes, samples, arr)

    with open("src/decomp/tables_a64.py", "w") as f:
        f.write('"""AUTO-GENERATED by tools/gen_tables.py -- do not edit.\n')
        f.write('ENTRIES: (mask, const, op, arr, shapes, {pos:(lo,w)}, letters)\n')
        f.write('IMM_ENTRIES: (mask, const, op, arr, value, shapes, rfields, protos)\n"""\n\n')
        f.write("ENTRIES = [\n")
        for e in sorted(out_entries, key=lambda e: (-bin(e["mask"]).count("1"), e["op"])):
            f.write(f"    ({e['mask']:#010x}, {e['const']:#010x}, {e['op']!r}, "
                    f"{e['arr']!r}, {(e['shapes'])!r}, "
                    f"{ {str(k): v for k, v in e['fields'].items()} }, "
                    f"{tuple(e['protos'])}),\n")
        f.write("]\n\nIMM_ENTRIES = [\n")
        for e in sorted(imm_entries, key=lambda e: (-bin(e["mask"]).count("1"), e["op"])):
            f.write(f"    ({e['mask']:#010x}, {e['const']:#010x}, {e['op']!r}, "
                    f"{e['arr']!r}, {e['value']!r}, {(e['shapes'])!r}, "
                    f"{ {str(k): v for k, v in e['rfields'].items()} }, "
                    f"{tuple(e['protos'])}),\n")
        f.write("]\n")
        f.write(_CONSUMER)
    print(f"reg entries: {len(out_entries)}  imm entries: {len(imm_entries)}  skipped: {len(skipped)}")
    for s in skipped[:20]:
        print("  SKIP:", s)


_CONSUMER = '''

def match_table_op(word, addr):
    """Last-resort empirical dispatch. Returns Ins or None."""
    from .a64 import Ins, CONDS
    for mask, const, op, arr, shapes, fields, protos in ENTRIES:
        if (word & mask) != const:
            continue
        args = []
        ok = True
        for i, sc in enumerate(shapes):
            fw = fields.get(str(i))
            if sc.startswith("r") or sc == "z":
                if fw is None:
                    ok = False
                    break
                lo, wd = fw
                n = (word >> lo) & 31
                p = protos[i] or "x"
                args.append(f"{p}{n}")
            elif sc == "c":
                args.append(CONDS[(word >> 12) & 15])
            elif sc == "a":
                pass
            else:
                ok = False
                break
        if not ok:
            continue
        if arr:
            args.append(arr)
        return Ins(addr, op, *args)
    for mask, const, op, arr, value, shapes, rfields, protos in IMM_ENTRIES:
        if (word & mask) != const:
            continue
        args = []
        ok = True
        for i, sc in enumerate(shapes):
            fw = rfields.get(str(i))
            if sc.startswith("r") or sc == "z":
                if fw is None:
                    ok = False
                    break
                lo, wd = fw
                n = (word >> lo) & 31
                p = protos[i] or "x"
                args.append(f"{p}{n}")
            elif sc == "a":
                pass
            elif sc == "i":
                args.append(value)
            elif sc == "c":
                args.append(CONDS[(word >> 12) & 15])
            else:
                ok = False
                break
        if not ok:
            continue
        if arr:
            args.append(arr)
        return Ins(addr, op, *args)
    return None
'''

if __name__ == "__main__":
    main()
