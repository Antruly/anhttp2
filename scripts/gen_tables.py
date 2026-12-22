#!/usr/bin/env python3
"""Generate src/tables.anl from the RFC 7541 static and Huffman tables.

The binary tables are encoded as AnLang string literals.  Bytes below 0x20
and the quote/backslash bytes use AnLang escapes; all other bytes are emitted
verbatim (the AnLang string parser accepts arbitrary bytes >= 0x20).
"""
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parent.parent
NG = Path("/home/zwy/projects/anhttp2-refs/nghttp2/lib")


def lit(data: bytes) -> bytes:
    out = bytearray(b'"')
    for c in data:
        if c == 0x22:
            out += b'\\"'
        elif c == 0x5C:
            out += b'\\\\'
        elif c == 0x0A:
            out += b'\\n'
        elif c == 0x0D:
            out += b'\\r'
        elif c == 0x09:
            out += b'\\t'
        elif c < 0x20:
            out += ('\\u{%x}' % c).encode()
        else:
            out.append(c)
    out += b'"'
    return bytes(out)


def parse_static():
    src = (NG / "nghttp2_hd.c").read_text()
    m = re.search(r"static const nghttp2_hd_static_entry static_table\[\] = \{(.*?)\n\};", src, re.S)
    entries = []
    for line in m.group(1).splitlines():
        mm = re.search(r'MAKE_STATIC_ENT\("([^"]*)",\s*"([^"]*)"', line)
        if mm:
            entries.append((mm.group(1), mm.group(2)))
    assert len(entries) == 61, len(entries)
    data = bytearray()
    meta = bytearray()
    for name, value in entries:
        noff = len(data)
        data += name.encode()
        voff = len(data)
        data += value.encode()
        meta += struct.pack("<HHHH", noff, len(name), voff, len(value))
    return bytes(data), bytes(meta)


def hp_hash(data: bytes) -> int:
    n = len(data)
    if n == 0:
        return 0
    b0 = data[0]
    bl = data[n - 1]
    bp = data[n - 2] if n >= 2 else 0
    bm = data[n >> 1]
    x = (n * 2654435761 + b0 * 16777619 + bl * 374761393
         + bp * 668265263 + bm * 2246822519) & 0xFFFFFFFF
    return (x ^ (x >> 13)) & 0xFFFFFFFF


def build_static_slots(data: bytes, meta: bytes):
    entries = []
    for i in range(61):
        noff, nlen, voff, vlen = struct.unpack_from("<HHHH", meta, i * 8)
        entries.append((data[noff:noff + nlen], data[voff:voff + vlen]))
    exact = bytearray(512)
    for idx, (name, value) in enumerate(entries, 1):
        x = (hp_hash(name) * 31 + hp_hash(value) * 131 + len(name) * 7 + len(value) * 3) & 0xFFFFFFFF
        b = (x ^ (x >> 16)) & 511
        while exact[b] != 0:
            b = (b + 1) & 511
        exact[b] = idx
    name_slots = bytearray(256)
    seen = set()
    for idx, (name, value) in enumerate(entries, 1):
        if name in seen:
            continue
        seen.add(name)
        b = hp_hash(name) & 255
        while name_slots[b] != 0:
            b = (b + 1) & 255
        name_slots[b] = idx
    return bytes(exact), bytes(name_slots)


def parse_huff():
    src = (NG / "nghttp2_hd_huffman_data.c").read_text()
    m = re.search(r"const nghttp2_huff_sym huff_sym_table\[\] = \{(.*?)\};", src, re.S)
    syms = []
    for nb, code in re.findall(r"\{\s*(\d+)\s*,\s*0x([0-9A-Fa-f]+)U?\s*\}", m.group(1)):
        syms.append((int(nb), int(code, 16)))
    assert len(syms) == 257, len(syms)
    # Encode each symbol as a 4-byte LE MSB-aligned code plus a separate
    # 1-byte length table (Huffman codes may have leading zero bits, so the
    # length cannot be recovered from the aligned code alone).
    sym_bytes = bytearray()
    len_bytes = bytearray()
    enc_bytes = bytearray()
    for idx, (nb, code) in enumerate(syms):
        assert nb <= 30 and code & ((1 << (32 - nb)) - 1) == 0, (idx, nb, hex(code))
        sym_bytes += struct.pack("<I", code)
        len_bytes.append(nb)
        # Low 32 bits hold the MSB-aligned code so the streaming encoder can
        # place it with a single variable left shift.
        enc_bytes += struct.pack("<II", code, nb)
    # 256x256 pair encode table indexed by little-endian byte pair
    # (b0 | b1 << 8): u32 LE entry = low5 bits total_bits, bits5..31 = code
    # left-aligned in 32 bits (code << (32 - total_bits)); 0 means fall back
    # to two single-symbol steps (total length > 27).
    pair_bytes = bytearray(256 * 256 * 4)
    for b0 in range(256):
        nb0 = syms[b0][0]
        lsb0 = syms[b0][1] >> (32 - nb0)
        for b1 in range(256):
            nb1 = syms[b1][0]
            tot = nb0 + nb1
            if tot <= 27:
                lsb1 = syms[b1][1] >> (32 - nb1)
                code = (lsb0 << nb1) | lsb1
                ent = (code << (32 - tot)) | tot
            else:
                ent = 0
            struct.pack_into("<I", pair_bytes, ((b0 | (b1 << 8)) * 4), ent)
    # 8-bit fast decode table: 256 x u32 LE entries.  bits = low byte
    # (5..8 for a complete symbol, 0 for a prefix of a longer code);
    # sym = byte 1.  Every 8-bit prefix is either a complete code or a
    # prefix of a longer code (the HPACK code tree is complete).
    children = {}
    leaf = {}
    for idx, (nb, code) in enumerate(syms):
        node = 0
        for i in range(nb):
            bit = (code >> (31 - i)) & 1
            key = (node, bit)
            if key not in children:
                children[key] = len(children) + 1
            node = children[key]
        leaf[node] = idx
    fast = bytearray()
    slow = 0
    paircount = 0
    FAST_BITS = 14
    fast_bits = bytearray()
    for p in range(1 << FAST_BITS):
        node = 0
        len1 = 0
        sym1 = 0
        for i in range(FAST_BITS):
            bit = (p >> (FAST_BITS - 1 - i)) & 1
            node = children[(node, bit)]
            if node in leaf:
                len1 = i + 1
                sym1 = leaf[node]
                break
        if len1 == 0:
            slow += 1
            ent = 0
            fast_bits.append(0)
        else:
            assert sym1 < 256, sym1
            len2 = 0
            sym2 = 0
            node2 = 0
            if len1 < FAST_BITS:
                for j in range(len1, FAST_BITS):
                    bit = (p >> (FAST_BITS - 1 - j)) & 1
                    node2 = children[(node2, bit)]
                    if node2 in leaf:
                        ls = leaf[node2]
                        if ls < 256:
                            sym2 = ls
                            len2 = j + 1 - len1
                        break
            if len2:
                total = len1 + len2
                paircount += 1
                ent = total | (sym1 << 8) | (sym2 << 16) | (1 << 24) | (len1 << 25)
            else:
                ent = len1 | (sym1 << 8) | (len1 << 25)
            # split layout: bits byte = consumed (0 slow), syms u32:
            # bytes0..1 = symbols, bit16 = two symbols, bits17-21 = first_len
            fast_bits.append(len1 + len2 if len2 else len1)
            if len2:
                ent = sym1 | (sym2 << 8) | (1 << 16) | (len1 << 17)
            else:
                ent = sym1 | (len1 << 17)
        fast += struct.pack("<I", ent)
    assert len(fast_bits) == (1 << FAST_BITS)
    # Canonical long-code decoder metadata: per length 1..30 record
    # [u32 first_code, u16 count, u16 first_index] (8 bytes); sorted symbol
    # list (257 bytes, EOS is last at index 256).
    by_len = {}
    for idx, (nb, code) in enumerate(syms):
        by_len.setdefault(nb, []).append((code >> (32 - nb), idx))
    meta = bytearray()
    sorted_syms = bytearray()
    for ln in range(32):
        lst = sorted(by_len.get(ln, []))
        if lst:
            vals = [v for v, _ in lst]
            assert vals == list(range(vals[0], vals[0] + len(lst))), (ln, vals)
            first = vals[0]
            count = len(lst)
            fidx = len(sorted_syms)
            sorted_syms += bytes(idx if idx < 256 else 0 for _, idx in lst)
        else:
            first = 0
            count = 0
            fidx = 0
        meta += struct.pack("<IHH", first, count, fidx)
    assert len(sorted_syms) == 257 and sorted_syms[256] == 0
    return bytes(sym_bytes), bytes(len_bytes), bytes(enc_bytes), bytes(pair_bytes), bytes(fast), bytes(fast_bits), bytes(meta), bytes(sorted_syms)


def main():
    data, meta = parse_static()
    exact_slots, name_slots = build_static_slots(data, meta)
    sym, symlen, enc, pair, fast, fast_bits, long_meta, long_syms = parse_huff()
    header = b"""(anl 1
  (module anhttp2.tables)

  ;; Generated by scripts/gen_tables.py from RFC 7541 tables.
  ;; Binary string literals are read with str.byte_at / str.load_u32_le.

  (fn static_data
    (doc "Concatenated static table names and values (61 entries).")
    (params) (ret string) (effects)
    (return """
    body = header + lit(data) + b"))\n\n"
    body += b"""  (fn static_meta
    (doc "Static table metadata: 4 little-endian u16 per entry (name off/len, value off/len).")
    (params) (ret string) (effects)
    (return """
    body += lit(meta) + b"))\n\n"
    body += b"""  (fn static_exact_slots
    (doc "Open-addressed static exact lookup table: 512 bytes, u8 static index (0 = empty).")
    (params) (ret string) (effects)
    (return """
    body += lit(exact_slots) + b"))\n\n"
    body += b"""  (fn static_name_slots
    (doc "Open-addressed static name lookup table: 256 bytes, u8 static index (0 = empty).")
    (params) (ret string) (effects)
    (return """
    body += lit(name_slots) + b"))\n\n"
    body += b"""  (fn huff_sym
    (doc "Huffman encoder table: 257 little-endian u32 MSB-aligned codes (0xFFFF for invalid index).")
    (params) (ret string) (effects)
    (return """
    body += lit(sym) + b"))\n\n"
    body += b"""  (fn huff_enc
    (doc "Huffman encoder packed table: 257 x u64 LE entries, low32 = MSB-aligned 32-bit code, high32 = bit length.")
    (params) (ret string) (effects)
    (return """
    body += lit(enc) + b"))\n\n"
    body += b"""  (fn huff_pair
    (doc "Huffman pair encode table: 256x256 u32 LE entries (index b0|(b1<<8)), low 5 bits = total bit length, bits 5..31 = code left-aligned in 32 bits, 0 = fallback.")
    (params) (ret string) (effects)
    (return """
    body += lit(pair) + b"))\n\n"
    body += b"""  (fn huff_len
    (doc "Huffman encoder code lengths: 257 bytes, one per symbol.")
    (params) (ret string) (effects)
    (return """
    body += lit(symlen) + b"))\n\n"
    body += b"""  (fn huff_fast
    (doc "Huffman 14-bit decode symbol table: 16384 x u32 LE entries; bytes0..1 = packed symbols, bit16 = two symbols, bits17..21 = first symbol bits.")
    (params) (ret string) (effects)
    (return """
    body += lit(fast) + b"))\n\n"
    body += b"""  (fn huff_fast_bits
    (doc "Huffman 14-bit decode consumed-bit table: 16384 bytes (0 = long prefix).")
    (params) (ret string) (effects)
    (return """
    body += lit(fast_bits) + b"))\n\n"
    body += b"""  (fn huff_long_meta
    (doc "Canonical long-code metadata for lengths 0..31: 8 bytes per length [u32 first_code, u16 count, u16 first_index].")
    (params) (ret string) (effects)
    (return """
    body += lit(long_meta) + b"))\n\n"
    body += b"""  (fn huff_long_syms
    (doc "Symbols sorted by (length, code), 257 bytes; index 256 is EOS.")
    (params) (ret string) (effects)
    (return """
    body += lit(long_syms) + b"))\n)\n"
    (ROOT / "src" / "tables.anl").write_bytes(body)
    print("wrote src/tables.anl", len(data), len(meta), len(sym), len(symlen), len(enc), len(pair), len(fast), len(fast_bits), len(long_meta), len(long_syms))


if __name__ == "__main__":
    main()
