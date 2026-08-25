"""Minimal Mach-O 64-bit parser sufficient for decompilation input.

Handles: segments/sections, LC_FUNCTION_STARTS, symbol tables,
indirect symbol table (stub/__got resolution), and byte reads by vmaddr.
"""
import struct

LC_SEGMENT_64 = 0x19
LC_SYMTAB = 0x02
LC_DYSYMTAB = 0x0B
LC_FUNCTION_STARTS = 0x26

MH_EXECUTE = 2
MH_OBJECT = 1


def uleb128(data, off):
    result = 0
    shift = 0
    while True:
        b = data[off]
        off += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, off
        shift += 7


class Section:
    def __init__(self, segname, sectname, addr, size, offset, flags, r1, r2):
        self.segname = segname
        self.sectname = sectname
        self.addr = addr
        self.size = size
        self.offset = offset
        self.flags = flags
        self.reserved1 = r1
        self.reserved2 = r2

    @property
    def key(self):
        return f"{self.segname},{self.sectname}"

    def end(self):
        return self.addr + self.size


class MachO:
    def __init__(self, path_or_bytes):
        if isinstance(path_or_bytes, (bytes, bytearray)):
            self.data = bytes(path_or_bytes)
        else:
            with open(path_or_bytes, "rb") as f:
                self.data = f.read()
        d = self.data
        magic = struct.unpack_from("<I", d)[0]
        if magic != 0xFEEDFACF:
            raise ValueError(f"not a little-endian MH_MAGIC_64 file (magic={magic:#x})")
        self.cputype, self.cpusubtype, self.filetype = struct.unpack_from("<III", d, 4)
        ncmds, sizeofcmds, self.flags = struct.unpack_from("<III", d, 16)
        self.sections = {}
        self.segments = []          # (segname, vmaddr, vmsize, fileoff, filesize)
        self.func_starts = []
        self.symbols = {}           # value -> name
        self.name_to_value = {}
        self.indirect_symbols = []  # symbol-table indices
        self._parse_load_commands()

    # ---------------- parsing ----------------
    def _parse_load_commands(self):
        d = self.data
        ncmds = struct.unpack_from("<I", d, 16)[0]
        off = 32
        symtab_off = symtab_n = strtab_off = None
        dysym = None
        for _ in range(ncmds):
            cmd, cmdsize = struct.unpack_from("<II", d, off)
            if cmd == LC_SEGMENT_64:
                segname = d[off + 8:off + 24].rstrip(b"\0").decode()
                vmaddr, vmsize, fileoff, filesize, maxprot, initprot, nsects = \
                    struct.unpack_from("<QQQQIII", d, off + 24)
                self.segments.append((segname, vmaddr, vmsize, fileoff, filesize))
                so = off + 72
                for _i in range(nsects):
                    sectname = d[so:so + 16].rstrip(b"\0").decode()
                    ssegname = d[so + 16:so + 32].rstrip(b"\0").decode()
                    addr, size, secoff, align, reloff, nreloc, flags, r1, r2, r3 = \
                        struct.unpack_from("<QQIIIIIIII", d, so + 32)
                    sec = Section(ssegname, sectname, addr, size, secoff, flags, r1, r2)
                    self.sections[sec.key] = sec
                    so += 80
            elif cmd == LC_SYMTAB:
                symtab_off, symtab_n, strtab_off, _strsize = struct.unpack_from("<IIII", d, off + 8)
            elif cmd == LC_DYSYMTAB:
                dysym = struct.unpack_from("<" + "I" * 18, d, off + 8)
            elif cmd == LC_FUNCTION_STARTS:
                blob_off, blob_size = struct.unpack_from("<II", d, off + 8)
                self.func_starts = self._parse_func_starts(d[blob_off:blob_off + blob_size])
            off += cmdsize
        if symtab_off is not None:
            self._parse_symtab(symtab_off, symtab_n, strtab_off)
        if dysym is not None:
            iu = dysym[12]  # indirectsymoff
            nu = dysym[13]  # nindirectsyms
            if iu and nu:
                self.indirect_symbols = list(struct.unpack_from(f"<{nu}I", d, iu))

    @staticmethod
    def _parse_func_starts(blob):
        addrs = []
        cur = 0
        o = 0
        while o < len(blob):
            delta, o = uleb128(blob, o)
            cur += delta
            addrs.append(cur)
        return addrs

    def _parse_symtab(self, symoff, nsyms, stroff):
        d = self.data
        for i in range(nsyms):
            base = symoff + i * 16
            n_strx, n_type, n_sect, n_desc, n_value = struct.unpack_from("<IBBHQ", d, base)
            if n_type & 0x0E == 0:  # N_UNDF
                continue
            end = d.index(b"\0", stroff + n_strx)
            name = d[stroff + n_strx:end].decode(errors="replace")
            if not name:
                continue
            self.symbols[n_value] = name.lstrip("_")
            self.name_to_value[name.lstrip("_")] = n_value

    # ---------------- queries ----------------
    def _find_section_for_addr(self, addr):
        for sec in self.sections.values():
            if sec.addr <= addr < sec.end():
                return sec
        return None

    def read(self, addr, n):
        """Read n file bytes mapped at vmaddr addr."""
        sec = self._find_section_for_addr(addr)
        if sec is None:
            for segname, vmaddr, vmsize, fileoff, filesize in self.segments:
                if vmaddr <= addr < vmaddr + max(vmsize, filesize):
                    fo = fileoff + (addr - vmaddr)
                    return self.data[fo:fo + n]
            raise ValueError(f"address {addr:#x} not mapped")
        fo = sec.offset + (addr - sec.addr)
        return self.data[fo:fo + n]

    def section_of(self, addr):
        return self._find_section_for_addr(addr)

    def symbol_at(self, addr):
        return self.symbols.get(addr)

    def stub_target_name(self, addr):
        """Resolve a BL target inside __stubs to the imported function name."""
        stubs = self.sections.get("__TEXT,__stubs")
        if stubs is None or not (stubs.addr <= addr < stubs.end()):
            return None
        stub_size = stubs.reserved2 or 12
        idx = stubs.reserved1 + (addr - stubs.addr) // stub_size
        if idx >= len(self.indirect_symbols):
            return None
        symidx = self.indirect_symbols[idx]
        return self._symbol_name_by_index(symidx)

    def _symbol_name_by_index(self, idx):
        d = self.data
        # find symtab command again cheaply
        ncmds = struct.unpack_from("<I", d, 16)[0]
        off = 32
        for _ in range(ncmds):
            cmd, cmdsize = struct.unpack_from("<II", d, off)
            if cmd == LC_SYMTAB:
                symoff, _, nsyms, stroff, _ = struct.unpack_from("IIIII", d, off + 8)
                if 0 <= idx < nsyms:
                    base = symoff + idx * 16
                    n_strx = struct.unpack_from("<I", d, base)[0]
                    end = d.index(b"\0", stroff + n_strx)
                    return d[stroff + n_strx:end].decode(errors="replace").lstrip("_")
            off += cmdsize
        return None

    def got_pointer_name(self, addr):
        """Resolve an address inside __got / __la_symbol_ptr to imported name."""
        for key in ("__DATA_CONST,__got", "__DATA,__got", "__DATA,__la_symbol_ptr",
                    "__DATA_CONST,__auth_got", "__DATA,__nl_symbol_ptr"):
            sec = self.sections.get(key)
            if sec is None:
                continue
            if sec.addr <= addr < sec.end():
                slot = (addr - sec.addr) // 8
                idx = sec.reserved1 + slot
                if idx < len(self.indirect_symbols):
                    return self._symbol_name_by_index(self.indirect_symbols[idx])
                return None
        return None

    def text_sections(self):
        out = []
        for sec in self.sections.values():
            if sec.flags & 0x400:  # S_ATTR_SOME_INSTRUCTIONS
                out.append(sec)
        return sorted(out, key=lambda s: s.addr)
