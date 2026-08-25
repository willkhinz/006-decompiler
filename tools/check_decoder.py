"""Validate decoder against otool ground truth.

Usage: python3 tools/check_decoder.py [--verbose]
Reads out/ins_dataset.json; decodes every word; renders; normalizes both
sides (alias folding); reports mismatch classes.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from src.decomp import a64


def strip_comment(t):
    return t.split(";")[0].strip()


def norm(s):
    s = s.replace(", ", ",").replace(" ", "")
    return s


def inv_cond(c):
    return {"eq": "ne", "ne": "eq", "hs": "lo", "lo": "hs", "mi": "pl",
            "pl": "mi", "vs": "vc", "vc": "vs", "hi": "ls", "ls": "hi",
            "ge": "lt", "lt": "ge", "gt": "le", "le": "gt",
            "al": "al", "nv": "nv"}[c]


def render_otool_alias(ins):
    """Render Ins the way otool prints aliases."""
    op = ins.op
    a = ins.args
    if op == "orr" and len(a) == 4 and isinstance(a[3], str) and a[3].startswith("."):
        rd, rn, rm, arr = a
        if rn == rm:
            return f"mov{arr}\t{rd}, {rn}"
        return f"orr{arr}\t{rd}, {rn}, {rm}"

    def S(x):
        return str(x)

    if op == "movz" and len(a) == 2:
        return f"mov\t{a[0]}, {a[1]}"
    if op == "movn":
        hw = a[2][1] if len(a) > 2 else 0
        sh = hw * 16
        sf64 = str(a[0]).startswith("x")
        width = 64 if sf64 else 32
        imm = int(a[1], 16)
        v = (~(imm << sh)) & ((1 << width) - 1)
        if v >= (1 << (width - 1)):
            return f"mov\t{a[0]}, #{hex(v - (1 << width))}"
        return f"mov\t{a[0]}, #{hex(v)}"
    if op in ("subs", "adds") and a[0] in ("xzr", "wzr"):
        m = "cmp" if op == "subs" else "cmn"
        rest = [S(x) for x in a[1:]]
        return f"{m}\t{', '.join(rest)}"
    if op in ("ands", "bics") and a[0] in ("xzr", "wzr"):
        rest = [S(x) for x in a[1:]]
        return f"tst\t{', '.join(rest)}"
    # cset/csetm/cinc/cinv/cneg aliases
    if op == "csinc":
        rd, rn, rm, cond = a
        if rn in ("xzr", "wzr") and rm in ("xzr", "wzr"):
            return f"cset\t{rd}, {inv_cond(cond)}"
        if rn == rm and rd == rn:
            return f"cinc\t{rd}, {rn}, {inv_cond(cond)}"
    if op == "csinv":
        rd, rn, rm, cond = a
        if rn in ("xzr", "wzr") and rm in ("xzr", "wzr"):
            return f"csetm\t{rd}"
        if rn == rm and rd == rn:
            return f"cinv\t{rd}, {rn}, {inv_cond(cond)}"
    if op == "csneg":
        rd, rn, rm, cond = a
        if rn == rm and rd == rn:
            return f"cneg\t{rd}, {rn}, {inv_cond(cond)}"
    if op == "sub" and a[1] in ("xzr", "wzr"):
        return f"neg\t{a[0]}, {S(a[2])}"
    if op == "madd" and a[3] in ("xzr", "wzr"):
        return f"mul\t{a[0]}, {a[1]}, {a[2]}"
    if op == "msub" and a[3] in ("xzr", "wzr"):
        return f"mneg\t{a[0]}, {a[1]}, {a[2]}"
    if op == "orn" and a[1] in ("xzr", "wzr"):
        return f"mvn\t{a[0]}, {S(a[2])}"
    if op == "udiv" and a[1] == a[2]:
        pass  # otool keeps udiv w8,w8,w8? actually prints same
    # bitfield aliases
    if op == "sbfm":
        rd, rn, imms, immr = a
        if imms >= immr and imms != 31 and imms != 63:
            return f"sbfx\t{rd}, {rn}, #{hex(immr)}, #{hex(imms - immr + 1)}"
    if op == "ubfm":
        rd, rn, imms, immr = a
        sf64 = rd.startswith("x")
        dsz = 64 if sf64 else 32
        if imms + 1 == immr:
            return f"lsl\t{rd}, {rn}, #{hex(dsz - immr)}"
        if imms < immr and imms + 1 < dsz:
            return f"ubfiz\t{rd}, {rn}, #{hex(dsz - immr)}, #{hex(imms + 1)}"
        if imms == dsz - 1:
            return f"lsr\t{rd}, {rn}, #{hex(immr)}"
        if imms + 1 + immr == dsz:
            return f"lsl\t{rd}, {rn}, #{hex(dsz - 1 - imms)}"
        if imms + 1 == immr:
            return f"lsl\t{rd}, {rn}, #{hex(dsz - immr)}"
        # lsl encoding: immr = (dsz - amount), imms = dsz-1-amount
        if imms == dsz - 1 and False:
            pass
    if op == "sbfm":
        rd, rn, imms, immr = a
        sf64 = rd.startswith("x")
        dsz = 64 if sf64 else 32
        if imms == dsz - 1:
            return f"asr\t{rd}, {rn}, #{hex(immr)}"
        # sxth/sxtb/sxtw: sbfm Rd, Rn(32-bit), 0, 15/7/31
        if immr == 0 and rn.startswith("w"):
            if imms == 31 and rd.startswith("x"):
                return f"sxtw\t{rd}, {rn}"
            if imms == 15:
                return f"sxth\t{rd}, {rn}"
            if imms == 7:
                return f"sxtb\t{rd}, {rn}"
        if immr == 0 and rd == rn:
            return f"sxt{'' }{rd}, {rn}" if False else None
    if op == "ubfm":
        rd, rn, imms, immr = a
        if immr == 0 and rn.startswith("w") and not rd.startswith("x"):
            if imms == 31:
                return None
            if imms == 15:
                return f"uxth\t{rd}, {rn}"
            if imms == 7:
                return f"uxtb\t{rd}, {rn}"
            if imms == 23:
                return None
        if immr == 16 and rn.startswith("w") and rd.startswith("x"):
            return f"uxtw? {rd}, {rn}"  # placeholder; handled below
    if op == "ins" and len(a) >= 2:
        arr2 = a[-1] if isinstance(a[-1], str) and a[-1].startswith(".") else None
        if arr2:
            return f"mov{arr2}\t{a[0]}, {a[1]}"
    if op == "extr":
        rd, rn, rm, imms = a
        if rd == rn or True:
            return f"ror\t{rd}, {rn}, #{hex(imms)}" if rn == rm else \
                f"extr\t{rd}, {rn}, {rm}, #{hex(imms)}"
    # var shifts
    for vop, alias in (("lslv", "lsl"), ("lsrv", "lsr"), ("asrv", "asr"),
                       ("rorv", "ror")):
        if op == vop:
            return f"{alias}\t{a[0]}, {a[1]}, {a[2]}"
    # mov register
    if op == "orr" and len(a) == 3 and isinstance(a[2], a64.ShiftedReg):
        sr = a[2]
        if str(a[1]) in ("xzr", "wzr") and sr.shift == "lsl" and sr.amount == 0:
            return f"mov\t{a[0]}, {sr.reg}"
    def default():
        parts = ", ".join(S(x) for x in a)
        return f"{op}\t{parts}"
    r = default()
    return r


def main():
    data = json.load(open("out/ins_dataset.json"))
    fails = {}
    ok = 0
    verbose = "--verbose" in sys.argv
    limit = int(sys.argv[sys.argv.index("-n") + 1]) if "-n" in sys.argv else 40
    shown = 0
    for rec in data:
        word, addr, text = rec["word"], rec["addr"], rec["text"]
        try:
            ins = a64.decode_word(addr, word)
        except a64.UnknownInstruction as e:
            key = f"UNDECODED top=0x{(word >> 24):02x} {strip_comment(text).split()[0]}"
            fails.setdefault(key, []).append((hex(word), text))
            continue
        except Exception as e:
            key = f"CRASH {type(e).__name__}: {e} | {strip_comment(text)[:40]}"
            fails.setdefault(key, []).append((hex(word), text))
            continue
        mine = norm(a64.render(ins))
        theirs = norm(strip_comment(text))
        if mine != theirs:
            aliased = norm(render_otool_alias(ins))
            if aliased and aliased != mine and aliased == theirs:
                ok += 1
                continue
            if aliased and _fuzzy_eq(aliased, theirs):
                ok += 1
                continue
            if _fuzzy_eq(mine, theirs):
                ok += 1
                continue
            key = f"MISMATCH {mine.split(chr(9))[0]} vs {theirs.split(chr(9))[0]}"
            fails.setdefault(key, []).append((hex(word), mine, theirs))
        else:
            ok += 1
    total = len(data)
    print(f"\n{ok}/{total} match, {total - ok} failures, {len(fails)} failure classes\n")
    for i, (k, v) in enumerate(sorted(fails.items(), key=lambda kv: -len(kv[1]))):
        print(f"[{len(v)}] {k}")
        for sample in v[:3]:
            print("     ", sample)
        if i > limit:
            break


def _fuzzy_eq(mine, theirs):
    """Compare ignoring whitespace/commas and numeric formatting variants."""
    def canon(t):
        t = t.replace(",", " ").replace("#", " ").replace("!", "")
        toks = []
        for tk in t.split():
            tk = tk.strip()
            if re.fullmatch(r"-?0[xX][0-9a-fA-F]+", tk):
                tk = str(int(tk, 16))
            elif re.fullmatch(r"#?-?\d+", tk):
                tk = tk.lstrip("#")
            toks.append(tk)
        return " ".join(toks)
    return canon(mine) == canon(theirs)


if __name__ == "__main__":
    main()
