"""Extract (addr, raw_word, otool_text) tuples from Mach-O binaries."""
import json
import re
import struct
import subprocess
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from src.decomp.macho import MachO


def otool_text(path):
    out = subprocess.run(["otool", "-tvV", path], capture_output=True, text=True).stdout
    entries = {}
    for line in out.splitlines():
        m = re.match(r"^([0-9a-f]{16})\t(.*)$", line.strip())
        if not m:
            continue
        addr = int(m.group(1), 16)
        entries[addr] = m.group(2).strip()
    return entries


def extract(path):
    mo = MachO(path)
    texts = otool_text(path)
    recs = []
    for sec in mo.text_sections():
        base, size, off = sec.addr, sec.size, sec.offset
        nwords = size // 4
        words = struct.unpack_from(f"<{nwords}I", mo.data, off)
        for i, wd in enumerate(words):
            a = base + i * 4
            txt = texts.get(a)
            if txt is None:
                continue
            recs.append({"file": path, "addr": a, "word": wd, "text": txt})
    return recs


if __name__ == "__main__":
    all_recs = []
    for p in sys.argv[1:]:
        all_recs.extend(extract(p))
    out_path = sys.argv[1].rsplit("/", 1)[-1]
    json.dump(all_recs, open("out/ins_dataset.json", "w"))
    uniq_words = {r["word"] for r in all_recs}
    print(f"{len(all_recs)} instructions, {len(uniq_words)} distinct words")
