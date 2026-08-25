"""AArch64 decoder for the Apple clang -O2 computation-code subset.

Strategy: hand-coded decode for the large regular groups (ALU, branches,
loads/stores, pairs, SIMD three-same/reductions) whose layouts were verified
against ground truth; empirical dispatch tables (tables_a64.py, mined from
otool-validated instruction datasets) cover the remaining FP-scalar and NEON
ops. Unknown encodings raise UnknownInstruction -- never silently wrong.
"""
from .tables_a64 import match_table_op


class UnknownInstruction(Exception):
    def __init__(self, word, addr):
        self.word = word
        self.addr = addr
        super().__init__(f"unknown AArch64 opcode {word:#010x} at {addr:#x}")


class Ins:
    __slots__ = ("addr", "op", "args")

    def __init__(self, addr, op, *args):
        self.addr = addr
        self.op = op
        self.args = list(args)

    def __repr__(self):
        return f"Ins({self.op} {' '.join(map(str, self.args))})"


def _sx(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


CONDS = ["eq", "ne", "hs", "lo", "mi", "pl", "vs", "vc",
         "hi", "ls", "ge", "lt", "gt", "le", "al", "nv"]

EXT_OPTS = {0b000: "uxtb", 0b001: "uxth", 0b010: "uxtw", 0b011: "uxtx",
            0b100: "sxtb", 0b101: "sxth", 0b110: "sxtw", 0b111: "sxtx"}


class ShiftedReg:
    __slots__ = ("reg", "shift", "amount")

    def __init__(self, reg, shift="lsl", amount=0):
        self.reg = reg
        self.shift = shift
        self.amount = amount

    def __repr__(self):
        if self.shift == "lsl" and self.amount == 0:
            return str(self.reg)
        return f"{self.reg}, {self.shift} #{hex(self.amount)}"


class ExtReg:
    __slots__ = ("reg", "ext", "amount")

    def __init__(self, reg, ext, amount):
        self.reg = reg
        self.ext = ext
        self.amount = amount

    def __repr__(self):
        return f"{self.reg}, {self.ext}" if not self.amount else \
            f"{self.reg}, {self.ext} #{hex(self.amount)}"


class Mem:
    __slots__ = ("base", "offset", "mode", "index", "extend", "scale")

    def __init__(self, base, offset=0, mode="uoff", index=None, extend=None, scale=0):
        self.base = base
        self.offset = offset
        self.mode = mode          # uoff | pre | post | reg
        self.index = index
        self.extend = extend
        self.scale = scale

    def __repr__(self):
        if self.mode == "uoff":
            if self.offset:
                return f"[{self.base}, #{hex(self.offset)}]"
            return f"[{self.base}]"
        if self.mode == "pre":
            return f"[{self.base}, {hex(self.offset)}]!"
        if self.mode == "post":
            return f"[{self.base}], {hex(self.offset)}"
        ext = ""
        if self.extend:
            nm = "lsl" if (self.extend in ("uxtx", "sxtx") and self.scale
                           ) else self.extend
            if not (self.scale == 0 and self.extend in ("uxtx",)):
                ext = f", {nm}"
            if self.scale:
                ext += f" #{hex(self.scale)}"
        return f"[{self.base}, {self.index}{ext}]"


def _logical_imm(N, imms, immr, sf):
    imm = (N << 6) | (~imms & 0x3F)
    length = imm.bit_length() - 1
    if length < 0:
        return None
    esize = 1 << length
    if esize > (64 if sf else 32):
        return None
    levels = esize - 1
    s = imms & levels
    r = immr & levels
    if s == levels:
        return None
    welem = (1 << (s + 1)) - 1
    welem = ((welem >> r) | (welem << (esize - r))) & ((1 << esize) - 1)
    width = 64 if sf else 32
    result = 0
    for _ in range(width // esize):
        result = (result << esize) | welem
    return result & ((1 << width) - 1)


def _fp_imm8(raw):
    """Empirically verified against otool: s | NOT(b)<<2|cd | eeee fraction."""
    sign = -1.0 if raw & 0x80 else 1.0
    b = (raw >> 6) & 1
    exp = ((1 - b) << 2) | ((raw >> 4) & 3)
    frac = raw & 15
    return sign * (1.0 + frac / 16.0) * (2.0 ** (exp - 3))


_ARR = {(0, 0): ".8b", (0, 1): ".16b", (1, 0): ".4h", (1, 1): ".8h",
        (2, 0): ".2s", (2, 1): ".4s", (3, 0): ".2d"}

# AdvSIMD three-same integer: opcode[15:11] -> (signed_name, unsigned_name)
_SIMD_THREE = {
    0b10000: ("add", "add"),
    0b11000: ("sub", "sub"),
    0b10011: ("mul", "mul"),
    0b01100: ("smax", "umax"),
    0b01101: ("smin", "umin"),
}
# logical three-same: opcode[15:11]
_SIMD_LOGIC = {
    0b00011: ("and", "bic"),     # U=0 -> AND, U=1 -> BIC
    0b01110: ("orr", "eor"),
}

# reductions (across lanes): opcode[15:11]
_SIMD_ACROSS = {
    0b11011: ("addv", "addv"),
    0b11010: ("smaxv", "umaxv"),
    0b11001: ("sminv", "uminv"),
}


def decode_word(addr, word):
    w = word
    # ---------------- branches ----------------
    if ((w >> 26) & 0x1F) == 0b00101:               # B / BL
        op = "bl" if (w >> 31) & 1 else "b"
        return Ins(addr, op, hex(addr + _sx(w & 0x03FFFFFF, 26) * 4))

    if (w >> 25) == 0b0101010 and (w & 0x10) == 0:  # B.cond: cond=[3:0]
        return Ins(addr, "b." + CONDS[w & 15],
                   hex(addr + _sx((w >> 5) & 0x7FFFF, 19) * 4))

    if ((w >> 25) & 0x3F) == 0b011010:                # CBZ/CBNZ
        sf = (w >> 31) & 1
        rt = ("x" if sf else "w") + str(w & 31)
        op = "cbnz" if (w >> 24) & 1 else "cbz"
        return Ins(addr, op, rt, hex(addr + _sx((w >> 5) & 0x7FFFF, 19) * 4))

    if ((w >> 25) & 0x3F) == 0b011011:                # TBZ/TBNZ
        b5 = (w >> 31) & 1
        rt = ("x" if b5 else "w") + str(w & 31)
        op = "tbnz" if (w >> 24) & 1 else "tbz"
        return Ins(addr, op, rt, hex((w >> 19) & 31),
                   hex(addr + _sx((w >> 5) & 0x3FFF, 14) * 4))

    # system / hints (NOP etc.)
    if (w >> 22) == 0b1101010100:
        if ((w >> 12) & 0xFF) in (0b00110100, 0b00110101):
            return Ins(addr, "nop")
        raise UnknownInstruction(w, addr)

    # unconditional branch register: BR/BLR/RET
    if (w >> 25) == 0b1101011:
        opc = (w >> 21) & 0xF
        rn = (w >> 5) & 31
        if ((w >> 16) & 0x1F) == 0b11111 and ((w >> 10) & 0x3F) == 0 and (w & 31) == 0:
            if opc == 0b0000:
                return Ins(addr, "br", f"x{rn}")
            if opc == 0b0001:
                return Ins(addr, "blr", f"x{rn}")
            if opc == 0b0010 and rn == 30:
                return Ins(addr, "ret")
        raise UnknownInstruction(w, addr)

    # ---------------- data processing immediate ----------------
    if ((w >> 24) & 0x1F) == 0b10000:                 # ADR/ADRP
        rd = w & 31
        immlo = (w >> 29) & 3
        immhi = (w >> 5) & 0x7FFFF
        if (w >> 31) & 1:
            return Ins(addr, "adrp", f"x{rd}", hex((addr & ~0xFFF) + _sx((immhi << 2) | immlo, 21) * 4096))
        return Ins(addr, "adr", f"x{rd}", hex(addr + _sx((immhi << 2) | immlo, 21)))

    sf = (w >> 31) & 1

    if ((w >> 24) & 0x1F) == 0b10001:                 # add/sub immediate
        op = (w >> 30) & 1
        s = (w >> 29) & 1
        sh = (w >> 22) & 1
        rd, rn = w & 31, (w >> 5) & 31
        imm = ((w >> 10) & 0xFFF) << (12 if sh else 0)
        x = "x" if sf else "w"
        rz = lambda n: ("xzr" if sf else "wzr") if n == 31 else f"{x}{n}"
        rsp = lambda n: "sp" if n == 31 else f"{x}{n}"
        if s:
            if rd == 31:
                return Ins(addr, "cmp" if op else "cmn", rz(rn), hex(imm))
            return Ins(addr, "adds" if op == 0 else "subs", rz(rd), rz(rn), hex(imm))
        mnem = "add" if op == 0 else "sub"
        return Ins(addr, mnem, rsp(rd), rsp(rn), hex(imm))

    if ((w >> 23) & 0x3F) == 0b100100:                # logical immediate
        opc = (w >> 29) & 3
        immr = (w >> 16) & 63
        imms = (w >> 10) & 63
        imm = _logical_imm((w >> 22) & 1, imms, immr, sf)
        if imm is None:
            raise UnknownInstruction(w, addr)
        x = "x" if sf else "w"
        rz = lambda nm: ("xzr" if sf else "wzr") if nm == 31 else f"{x}{nm}"
        rd, rn = w & 31, (w >> 5) & 31
        mnem = ["and", "orr", "eor", "ands"][opc]
        if opc == 3 and rd == 31:
            return Ins(addr, "tst", rz(rn), hex(imm))
        return Ins(addr, mnem, rz(rd), rz(rn), hex(imm))

    if ((w >> 23) & 0x3F) == 0b100101:   # move wide (movn/movz/movk)
        opc = (w >> 29) & 3
        hw = (w >> 21) & 3
        imm16 = (w >> 5) & 0xFFFF
        mnem = ["movn", "unalloc", "movz", "movk"][opc]
        if mnem == "unalloc":
            raise UnknownInstruction(w, addr)
        args = [("x" if sf else "w") + str(w & 31), hex(imm16)]
        if hw:
            args.append(("lsl", hw * 16))
        return Ins(addr, mnem, *args)

    if ((w >> 23) & 0x3F) == 0b100110 and ((w >> 29) & 3) != 3:   # bitfield
        opc = (w >> 29) & 3
        return Ins(addr, ["sbfm", "bfm", "ubfm"][opc],
                   ("x" if sf else "w") + str(w & 31),
                   ("x" if sf else "w") + str((w >> 5) & 31),
                   (w >> 10) & 63, (w >> 16) & 63)

    if ((w >> 23) & 0x3F) == 0b100111 and ((w >> 29) & 3) == 0:   # extract
        return Ins(addr, "extr", ("x" if sf else "w") + str(w & 31),
                   ("x" if sf else "w") + str((w >> 5) & 31),
                   ("x" if sf else "w") + str((w >> 16) & 31),
                   (w >> 10) & 63)

    # ---------------- loads / stores ----------------
    v = (w >> 26) & 1
    size = (w >> 30) & 3

    if ((w >> 27) & 7) == 0b101 and ((w >> 25) & 1) == 0:         # pairs (int+vec)
        opc = (w >> 30) & 3
        mode = (w >> 23) & 7
        ld = (w >> 22) & 1
        off = _sx((w >> 15) & 0x7F, 7)
        rt2 = (w >> 10) & 31
        rn = (w >> 5) & 31
        rt1 = w & 31
        if v == 0:
            scale = 3 if opc == 2 else 2
            x = "x" if opc == 2 else "w"
            letter = x
        else:
            scale = {0: 2, 1: 3, 2: 4}[min(opc, 2)] if opc != 3 else 2
            scale = {0: 2, 1: 3, 2: 4, 3: 2}[opc]
            letter = {0: "s", 1: "d", 2: "q", 3: "h"}[opc]
        off <<= scale
        base = "sp" if rn == 31 else f"x{rn}"
        t1, t2 = f"{letter}{rt1}", f"{letter}{rt2}"
        if mode == 0:
            return Ins(addr, "ldnp" if ld else "stnp", t1, t2, Mem(base, off))
        mnem = "ldp" if ld else "stp"
        if mode == 1:
            return Ins(addr, mnem, t1, t2, Mem(base, off, "post"))
        if mode == 3:
            return Ins(addr, mnem, t1, t2, Mem(base, off, "pre"))
        return Ins(addr, mnem, t1, t2, Mem(base, off))

    if ((w >> 27) & 7) == 0b111:                                # single reg LS
        opc = (w >> 22) & 3
        rn = (w >> 5) & 31
        rt = w & 31
        base = "sp" if rn == 31 else f"x{rn}"
        kind = (w >> 24) & 3
        if kind == 0b01:                                      # unsigned imm
            imm12 = (w >> 10) & 0xFFF
            scale = _ls_width(size, v, opc)
            return Ins(addr, *_ls_op(size, v, opc, rt, Mem(base, imm12 * scale)))
        if kind == 0b00:
            lsb = (w >> 10) & 3
            if lsb == 0b10:                                   # register offset
                rm = (w >> 16) & 31
                option = (w >> 13) & 7
                sc = (w >> 12) & 1
                ext = EXT_OPTS.get(option, "uxtx")
                scaled = sc if option >= 0b010 else 0
                mem = Mem(base, 0, "reg", index=f"x{rm}", extend=ext, scale=scaled)
                return Ins(addr, *_ls_op(size, v, opc, rt, mem))
            imm9 = _sx((w >> 12) & 0x1FF, 9)
            if lsb == 0b00:
                return Ins(addr, *_ls_op(size, v, opc, rt, Mem(base, imm9)))
            if lsb == 0b01:
                return Ins(addr, *_ls_op(size, v, opc, rt, Mem(base, imm9, "post")))
            if lsb == 0b11:
                return Ins(addr, *_ls_op(size, v, opc, rt, Mem(base, imm9, "pre")))
        # kind==0b10 belongs to other groups (ccmp/csel etc.): fall through
        if kind != 0b10:
            raise UnknownInstruction(w, addr)

    if ((w >> 27) & 7) == 0b011 and v == 0 and ((w >> 24) & 3) == 0:
        # load literal
        opc = (w >> 30) & 3
        rt = w & 31
        reg = ("w" if opc == 0 else "x") + str(rt) if opc < 2 else \
            ("s" if opc == 2 else "d") + str(rt)
        return Ins(addr, "ldr", reg, hex(addr + _sx((w >> 5) & 0x7FFFF, 19) * 4))

    # ---------------- data processing register ----------------
    if ((w >> 24) & 0x1F) == 0b01010 and ((w >> 29) & 3) != 3:
        pass
    dp_bits = (w >> 24) & 0x1F
    if dp_bits == 0b01010:
        # logical shifted register: opc=[30:29], N=[21], shift amount=[15:10]
        opc = (w >> 29) & 3
        nbit = (w >> 21) & 1
        rm = (w >> 16) & 31
        shamt = (w >> 10) & 63
        rn = (w >> 5) & 31
        rd = w & 31
        x = "x" if sf else "w"
        rz = lambda nm: ("xzr" if sf else "wzr") if nm == 31 else f"{x}{nm}"
        shift = ["lsl", "lsr", "asr", "ror"][(w >> 22) & 3]
        sr = ShiftedReg(f"{x}{rm}", shift, shamt)
        mnem = [["and", "bic"], ["orr", "orn"], ["eor", "eon"],
                ["ands", "bics"]][opc][nbit]
        if mnem in ("ands", "bics") and rd == 31:
            return Ins(addr, "tst", rz(rn), sr)
        if mnem == "orr" and ((w >> 22) & 3) == 0 and shamt == 0 and rn == 31:
            return Ins(addr, "mov", rz(rd), f"{x}{rm}")
        return Ins(addr, mnem, rz(rd), rz(rn), sr)

    if dp_bits == 0b01011:
        # add/sub shifted / extended register
        op = (w >> 30) & 1
        s = (w >> 29) & 1
        nbit = (w >> 21) & 1
        rm = (w >> 16) & 31
        rn = (w >> 5) & 31
        rd = w & 31
        x = "x" if sf else "w"
        rz = lambda nm: ("xzr" if sf else "wzr") if nm == 31 else f"{x}{nm}"
        rsp = lambda nm: "sp" if nm == 31 else f"{x}{nm}"
        if not nbit:
            imm6 = (w >> 10) & 63
            shift = ["lsl", "lsr", "asr", "ror"][(w >> 22) & 3]
            sr = ShiftedReg(f"{x}{rm}", shift, imm6)
            if s:
                if rd == 31:
                    return Ins(addr, "cmp" if op else "cmn", rz(rn), sr)
                return Ins(addr, "adds" if op == 0 else "subs", rz(rd), rz(rn), sr)
            rdn = "sp" if rd == 31 else rz(rd)
            rnn = ("sp" if rn == 31 and rd == 31 else
                   ("xzr" if sf else "wzr") if rn == 31 else f"{x}{rn}")
            return Ins(addr, "add" if op == 0 else "sub", rdn, rnn, sr)
        option = (w >> 13) & 7
        imm3 = (w >> 10) & 7
        er = ExtReg(("x" if option >= 0b011 else "w") + str(rm),
                    EXT_OPTS[option], imm3)
        if s:
            if rd == 31:
                return Ins(addr, "cmp" if op else "cmn", rz(rn), er)
            return Ins(addr, "adds" if op == 0 else "subs", rz(rd), rz(rn), er)
        return Ins(addr, "add" if op == 0 else "sub", rsp(rd), rsp(rn), er)

    if ((w >> 21) & 0xFF) == 0b11010100:                        # conditional select
        cond = CONDS[(w >> 12) & 15]
        icond = CONDS[(w >> 12) & 15 ^ 1] if False else \
            CONDS[((w >> 12) & 15) ^ 1]
        op2 = (w >> 10) & 3
        ng = (w >> 30) & 1
        x = "x" if sf else "w"
        rzn = lambda nm: ("xzr" if sf else "wzr") if nm == 31 else f"{x}{nm}"
        rd_, rn_, rm_ = w & 31, (w >> 5) & 31, (w >> 16) & 31
        if op2 == 0:
            return Ins(addr, "csel", rzn(rd_), rzn(rn_), rzn(rm_), cond)
        if rn_ == 31 and rm_ == 31:
            if op2 == 1:
                return Ins(addr, "cset", rzn(rd_), icond)
            if op2 == 2:
                return Ins(addr, "csetm", rzn(rd_))
        if rd_ == rn_ == rm_:
            if op2 == 1:
                return Ins(addr, "cneg" if ng else "cinc", rzn(rd_), rzn(rn_), icond)
            if op2 == 2:
                return Ins(addr, "cinv", rzn(rd_), icond)
            if op2 == 3:
                return Ins(addr, "cneg", rzn(rd_), icond)
        return Ins(addr, ["csel", "csinc", "csinv", "csneg"][op2],
                   rzn(rd_), rzn(rn_), rzn(rm_), cond)

    if ((w >> 24) & 0x1F) == 0b11010 and ((w >> 29) & 3) == 0b11:
        rn2 = (w >> 5) & 31
        x2 = "x" if sf else "w"
        rz2 = lambda nm: ("xzr" if sf else "wzr") if nm == 31 else f"{x2}{nm}"
        cond2 = CONDS[(w >> 12) & 15]
        nzcv = w & 15
        mnem2 = "ccmn" if ((w >> 30) & 1) == 0 else "ccmp"
        if (w >> 11) & 1:
            return Ins(addr, mnem2, rz2(rn2), hex((w >> 16) & 31), hex(nzcv), cond2)
        return Ins(addr, mnem2, rz2(rn2), f"{x2}{(w >> 16) & 31}", hex(nzcv), cond2)

    if ((w >> 21) & 0xFF) == 0b11110100:                        # condition compare
        imm_or_rm = (w >> 16) & 31
        cond = CONDS[(w >> 12) & 15]
        op2 = (w >> 10) & 3
        rn = (w >> 5) & 31
        nzcv = w & 15
        x = "x" if sf else "w"
        mnem = "ccmn" if op2 == 0 else "ccmp"
        if (w >> 11) & 1:
            return Ins(addr, mnem, f"{x}{rn}", hex(imm_or_rm), hex(nzcv), cond)
        return Ins(addr, mnem, f"{x}{rn}", f"{x}{imm_or_rm}", hex(nzcv), cond)

    if ((w >> 23) & 0x1FF) == ((sf << 8) | 0b001101011):        # DP 1/2-source
        rm = (w >> 16) & 31
        op6 = (w >> 10) & 0x3F
        rn = (w >> 5) & 31
        rd = w & 31
        x = "x" if sf else "w"
        if rm == 31:
            one_src = {0b000000: "rbit", 0b000001: "rev16", 0b000010: "rev32",
                       0b000011: "rev", 0b000100: "clz", 0b000101: "cls"}
            if op6 in one_src:
                return Ins(addr, one_src[op6], f"{x}{rd}", f"{x}{rn}")
        two_src = {0b000010: "udiv", 0b000011: "sdiv", 0b001000: "lslv",
                   0b001001: "lsrv", 0b001010: "asrv", 0b001011: "rorv"}
        if op6 in two_src:
            return Ins(addr, two_src[op6], f"{x}{rd}", f"{x}{rn}", f"{x}{rm}")
        raise UnknownInstruction(w, addr)

    if ((w >> 24) & 0x1F) == 0b11011 and ((w >> 29) & 3) == 0b00:
        rm = (w >> 16) & 31
        o1 = (w >> 21) & 1
        o0 = (w >> 15) & 1
        ra = (w >> 10) & 31
        rn = (w >> 5) & 31
        rd = w & 31
        x = "x" if sf else "w"
        if o1 == 1:
            if ra == 31 and o0 == 0:
                mnem = "smull" if ((w >> 23) & 1) == 0 else "umull"
                return Ins(addr, mnem, f"x{rd}", f"w{rn}", f"w{rm}")
            raise UnknownInstruction(w, addr)
        if ra == 31:
            return Ins(addr, "mul" if o0 == 0 else "mneg",
                       f"{x}{rd}", f"{x}{rn}", f"{x}{rm}")
        return Ins(addr, "madd" if o0 == 0 else "msub",
                   f"{x}{rd}", f"{x}{rn}", f"{x}{rm}", f"{x}{ra}")

    # ---------------- FP scalar + AdvSIMD ----------------
    q = (w >> 30) & 1
    u = (w >> 29) & 1
    ins = _decode_neon(w, addr, q, u)
    if ins:
        return ins

    # ---------------- empirical tables (fallback) -------------
    ins = match_table_op(w, addr)
    if ins is not None:
        return ins

    raise UnknownInstruction(w, addr)


_FP_2SRC = {0b000010: "fmul", 0b000110: "fdiv", 0b001010: "fadd",
            0b001110: "fsub", 0b010010: "fmax", 0b010110: "fmin",
            0b011010: "fmaxnm", 0b011110: "fminnm"}


def _decode_neon(w, addr, q, u):
    """FP-scalar (top byte 1E/9E) + AdvSIMD, empirically verified layouts."""
    top = (w >> 24) & 0xFF
    typ = (w >> 22) & 3

    # ---- FP scalar ----
    if top in (0x1E, 0x9E):
        if typ == 2:
            return None                      # half precision: unsupported
        letter = "s" if typ == 0 else "d"
        sf = (w >> 31) & 1
        rn = (w >> 5) & 31
        rd = w & 31
        rm = (w >> 16) & 31
        k10 = (w >> 10) & 63
        if ((w >> 13) & 7) == 0b100 and ((w >> 21) & 1):
            return Ins(addr, "fmov", f"{letter}{rd}", _fp_imm8((w >> 13) & 0xFF))
        if k10 == 0 and ((w >> 21) & 1):
            conv = {(0b00110): ("fmov", "gs"), (0b00111): ("fmov", "sg"),
                    (0b00010): ("scvtf", None), (0b00011): ("ucvtf", None),
                    (0b11000): ("fcvtzs", None), (0b11001): ("fcvtzu", None),
                    }.get(rm)
            if not conv:
                return None
            mnem, kind = conv
            if kind == "gs":     # FMOV Wd/Xd, Sn/Dn
                return Ins(addr, "fmov", ("w" if sf == 0 else "x") + str(rd),
                           f"{letter}{rn}")
            if kind == "sg":     # FMOV Sd/Dd, Wn/Xn
                return Ins(addr, "fmov", f"{letter}{rd}",
                           ("w" if sf == 0 else "x") + str(rn))
            if mnem.startswith("scvtf") or mnem.startswith("ucvtf"):
                return Ins(addr, mnem, f"{letter}{rd}", ("w" if sf == 0 else "x") + str(rn))
            return Ins(addr, mnem, ("w" if sf == 0 else "x") + str(rd), f"{letter}{rn}")
        if k10 in _FP_2SRC:
            return Ins(addr, _FP_2SRC[k10], f"{letter}{rd}", f"{letter}{rn}",
                       f"{letter}{rm}")
        if k10 == 8:                          # compare
            opc2 = (w >> 14) & 3
            mnem = "fcmp" if opc2 < 2 else None
            cmpe = bool((w >> 4) & 1)
            low = w & 0x1F
            if mnem is None:
                return None
            if low & ~0x10 == 8:
                return Ins(addr, mnem + ("e" if cmpe else "") + "z", f"{letter}{rn}")
            if low & ~0x10 == 0:
                return Ins(addr, mnem + ("e" if cmpe else ""),
                           f"{letter}{rn}", f"{letter}{rm}")
            return None
        if k10 in (48, 16) and rm <= 2:
            # fcvt / 1-source family
            if k10 == 48 and typ == 0 and rm == 2:
                return Ins(addr, "fcvt", "d" + str(rd), "s" + str(rn))
            if k10 == 16 and typ == 1 and rm == 2:
                return Ins(addr, "fcvt", "s" + str(rd), "d" + str(rn))
            one = {(0, 48): "fabs", (1, 48): "fsqrt", (1, 16): "fneg",
                   (0, 16): "fmov"}.get((rm, k10))
            if one:
                return Ins(addr, one, f"{letter}{rd}", f"{letter}{rn}")
            return None
        if ((w >> 10) & 3) == 3 and ((w >> 21) & 1):
            cond = CONDS[(w >> 12) & 15]
            return Ins(addr, "fcsel", f"{letter}{rd}", f"{letter}{rn}",
                       f"{letter}{rm}", cond)
        if k10 == 4:                          # FMOV immediate
            imm = _fp_imm8((w >> 13) & 0xFF)
            return Ins(addr, "fmov", f"{letter}{rd}", imm)
        return None

    # ---- AdvSIMD ----
    if (w >> 31) & 1:
        return None                    # NEON requires bit31 == 0
    head = (w >> 24) & 0x1F
    rn = (w >> 5) & 31
    rd = w & 31
    rm = (w >> 16) & 31
    size = typ

    def arr(esize_log=None):
        sl = esize_log if esize_log is not None else size
        cnt = (16 >> sl) if q else (8 >> sl)
        letter = ("b", "h", "s", "d")[sl]
        return f".{cnt}{letter}"

    if head == 0b01110:
        b21 = (w >> 21) & 1
        op5 = (w >> 11) & 0x1F
        b10 = (w >> 10) & 1
        if b21 and b10 == 1:
            A = arr()
            three_i = {0b10000: ("add", "sub"),
                       0b10001: ("cmeq", "cmeq"),
                       0b00110: ("cmgt", "cmhi"),
                       0b00111: ("cmge", "cmhs"),
                       0b01000: ("sshl", "ushl"),
                       0b01100: ("smax", "umax"),
                       0b01101: ("smin", "umin"),
                       0b10011: ("mul", "mul")}
            pair3 = three_i.get(op5)
            if pair3:
                return Ins(addr, pair3[u], f"v{rd}", f"v{rn}", f"v{rm}", A)
            if op5 == 0b10110 and rm == 31 and u == 0:
                return Ins(addr, "cmlt", f"v{rd}", f"v{rn}", A)
        if b21 and op5 == 3 and b10 == 1 and u == 0:
            A = arr(0)
            logic = ["and", "bic", "orr", "eor"][size]
            return Ins(addr, logic, f"v{rd}", f"v{rn}", f"v{rm}", A)
        if b21 and op5 == 3 and b10 == 1 and u == 1 and size < 2:
            A = arr(0)
            return Ins(addr, "eor", f"v{rd}", f"v{rn}", f"v{rm}", A)
        if b21 and op5 == 3 and b10 == 1 and size == 3:
            A = arr(0)
            return Ins(addr, "bsl" if u == 0 else "bif",
                       f"v{rd}", f"v{rn}", f"v{rm}", A)
        if b21 and b10 == 0 and rm == 0:
            A = arr()
            misc = {(0, 0b10111): "abs", (1, 0b10111): "neg",
                    (0, 0b01011): "cnt", (1, 0b01011): "not"}
            m = misc.get((u, op5))
            if m:
                return Ins(addr, m, f"v{rd}", f"v{rn}", A)
        if b21 and b10 == 0 and rm in (16, 17):
            red = {(0, 17, 23): "addv", (0, 16, 21): "smaxv", (1, 16, 21): "umaxv",
                   (0, 16, 20): "sminv", (1, 17, 21): "uminv",
                   (1, 17, 23): "addp"}
            m = "addp" if (op5 == 23 and rm == 17 and size == 3) else \
                red.get((u, rm, op5))
            if m:
                dst = ("b", "h", "s", "d")[size] + str(rd)
                return Ins(addr, m, dst, f"v{rn}", arr())
        if not b21:
            # permutes: uzp1/uzp2/zip1/zip2 etc: op5=[15:11], bits[19:?]
            perm = {0b00011: ("uzp1", "uzp2"), 0b00110: ("zip1", "zip2")}
            if b10 == 0 and op5 in perm:
                idxbit = (w >> 10) & 0  # placeholder; distinguished below
            # empirical: uzp1 observed op5=3,b10=0? handled by tables fallback

    if head == 0b01111:
        immh = (w >> 19) & 0x1F
        immb = (w >> 16) & 7
        op5 = (w >> 11) & 0x1F
        b10 = (w >> 10) & 1
        if immh:
            esl = immh.bit_length() - 1       # element log2 size
            amt = (immh << 3) | immb
            shifts = {0b000001: ("sshr", -1, 0), 0b000010: ("ushr", -1, 1),
                      0b001010: ("shl", +1, 0)}
            if op5 in shifts and b10 == 1:
                mnem, sgn, uu = shifts[op5]
                if uu != u:
                    return None
                sh = amt - (8 << esl)          # all shifts subtract esize
                A = arr(esl)
                return Ins(addr, mnem, f"v{rd}", f"v{rn}", "#" + hex(sh), A)
        if b10 == 0 and immh and op5 in (0, 0b10000):
            # by-element MLA / MUL: lane index H at bit 11
            h = (w >> 11) & 1
            rm4 = (w >> 16) & 15
            A2 = arr()
            mnem = "mla" if op5 == 0 else "mul"
            return Ins(addr, mnem, f"v{rd}", f"v{rn}",
                       f"v{rm4}[{h}]", A2)
        if immh == 0:
            return None                        # movi/mvni: tables fallback
        return None
    if head == 0b01110 and ((w >> 21) & 1) == 0:
        marker = (w >> 10) & 0x3F
        imm5 = (w >> 16) & 31
        if marker == 0b000011 and ((w >> 29) & 1) == 0 and imm5 in (1, 2, 4, 8):
            esl = {1: 0, 2: 1, 4: 2, 8: 3}[imm5]
            cnt = (16 >> esl) if q else (8 >> esl)
            src = ("x" if esl == 3 else "w") + str(rn)
            letter = ("b", "h", "s", "d")[esl]
            return Ins(addr, "dup", f"v{rd}", src, f".{cnt}{letter}")
        if marker == 0b000111:
            tz = (imm5 & -imm5).bit_length() - 1 if imm5 else 0
            idx = (imm5 >> (tz + 1)) if imm5 else 0
            letter = ("b", "h", "s", "d")[tz] if tz < 4 else "d"
            return Ins(addr, "ins", f"v{rd}[{idx}]",
                       ("x" if tz == 3 else "w") + str(rn),
                       f".{cnt}{letter}" if False else "." + letter)
    return None
    return None



def _ls_width(size, v, opc):
    if v == 0:
        if size == 0:
            return 1
        if size == 1:
            return 2
        if size == 2:
            return 4
        return 8
    if size == 0:
        return 16 if opc >= 2 else 1
    if size == 1:
        return 2
    if size == 2:
        return 4
    return 8


def _ls_op(size, v, opc, rt, mem):
    if v == 0:
        if size == 0:
            m = ["strb", "ldrb", "ldrsb", "ldrsb"][opc]
            rtn = ("x" if opc == 2 else "w") + str(rt)
            return (m, rtn, mem)
        if size == 1:
            m = ["strh", "ldrh", "ldrsh", "ldrsh"][opc]
            rtn = ("x" if opc == 2 else "w") + str(rt)
            return (m, rtn, mem)
        if size == 2:
            if opc == 2:
                return ("ldrsw", "x" + str(rt), mem)
            m = "str" if opc == 0 else "ldr"
            return (m, "w" + str(rt), mem)
        m = "str" if opc == 0 else "ldr"
        return (m, "x" + str(rt), mem)
    letters = {(0, 0): "b", (0, 1): "b", (0, 2): "q", (0, 3): "q",
               (1, 0): "h", (1, 1): "h", (2, 0): "s", (2, 1): "s",
               (3, 0): "d", (3, 1): "d"}
    letter = letters[(size, opc)]
    m = "str" if (opc & 1) == 0 else "ldr"
    return (m, letter + str(rt), mem)


def _fmt_float(v):
    return f"{v:.8f}"


def render(ins):
    """Render Ins as otool -tvV would print it."""
    op = ins.op
    a = ins.args
    S = str

    if op.startswith("b.") or op in ("b", "bl"):
        return f"{op}\t{a[0]}"
    if op == "adrp":
        tgt = int(a[1], 16)
        pages = ((tgt & ~0xFFF) - (ins.addr & ~0xFFF)) >> 12
        return f"adrp\t{a[0]}, {pages}"
    if op.startswith("fcmp") or op.startswith("fcmpe"):
        if op.endswith("z"):
            base = op[:-1]
            return f"{base}\t{a[0]}, #0.0"
        return f"{op}\t{a[0]}, {a[1]}"
    if len(a) >= 1 and isinstance(a[-1], str) and a[-1].startswith(".") and \
            not a[-1].startswith(".8") is False:
        pass
    # vector ops carry arrangement suffix as last arg starting with '.'
    suffix = ""
    args = list(a)
    if args and isinstance(args[-1], str) and \
            re.fullmatch(r"\.\d+[bhsd]", str(args[-1])):
        suffix = args.pop()
    m = op + suffix
    parts = []
    for x in args:
        if isinstance(x, tuple) and len(x) == 2 and isinstance(x[0], str):
            parts.append(f"{x[0]} #{hex(x[1])}")     # ('lsl', n)
        elif isinstance(x, float):
            parts.append("#" + _fmt_float(x))
        else:
            parts.append(S(x))
    return f"{m}\t{', '.join(parts)}"


import re  # noqa: E402
