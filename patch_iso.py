#!/usr/bin/env python3
"""
iPhone USB connection fix for the Opel/Vauxhall Navi 600 / Navi 900, firmware GM10.8V208 (Europe).

Patches YOUR OWN copy of the factory update disc image. This file contains no manufacturer code or data.
Needs Python 3.8 or newer, nothing else.

    python patch_iso.py FACTORY.iso PATCHED.iso

What it does: find ProcHMI.out in the image, decompress it, add the fix, compress it again, write it back in
place, then re-read the new image and check it. It refuses any input it doesn't recognise.
See docs/HOW_IT_WORKS.md for an explanation of the fix.
"""
import binascii
import hashlib
import os
import struct
import sys
import time

ISO_SHA256 = "a65fabfe187de6da04fec36218754d475ab6d2da92a973cee34c43c94378615e"        # factory disc image
ELF_SHA256 = "a9c016433ce3a84c69210cc4622d5a0c23f18cd6ee7af26b8d94d597764d34f6"        # original program inside it
FIXED_ELF_SHA256 = "4a6871aff9dd6df0f90900652436f339fdb0579684871721db3cfef7910fd228"  # program with the fix
FIXED_ISO_SHA256 = "2bf4ca46bf998c8aca9b3404415ec89e41363e2d45f92176e1736195dc6b946b"  # resulting disc image

SECTOR = 2048
FOLDER = ["dnl", "bin", "system", "adit"]
VARIANTS = ("g__eeu10", "g_mpeu10")            # Navi 600, Navi 900 (both use the same ProcHMI.out)
TARGET = "prochmi.out"


class PatchError(Exception):
    pass


def check(ok, message):
    if not ok:
        raise PatchError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------------------------- LZO1X
def lzo1x_decompress(src, size):
    """Decompress an LZO1X stream of known output size."""
    out = bytearray()
    ip = 0

    def extended(base):
        nonlocal ip
        n = base
        while src[ip] == 0:
            n += 255
            ip += 1
        n += src[ip]
        ip += 1
        return n

    state = 0                                   # literals copied after the last match (4 = a long literal run)
    if src[0] > 17:
        n = src[0] - 17
        out += src[1:1 + n]
        ip = 1 + n
        state = min(n, 4)
    while True:
        t = src[ip]
        ip += 1
        if t >= 64:                             # short match, distance up to 2 KB
            length = (t >> 5) + 1
            dist = (src[ip] << 3) + ((t >> 2) & 7) + 1
            ip += 1
            state = t & 3
        elif t >= 32:                           # distance up to 16 KB
            length = (t & 31) + 2 if t & 31 else extended(33)
            v = src[ip] | src[ip + 1] << 8
            ip += 2
            dist = (v >> 2) + 1
            state = v & 3
        elif t >= 16:                           # distance 16..48 KB, or end of stream
            length = (t & 7) + 2 if t & 7 else extended(9)
            v = src[ip] | src[ip + 1] << 8
            ip += 2
            dist = ((t & 8) << 11) + (v >> 2) + 16384
            state = v & 3
            if dist == 16384:
                break
        elif state == 0:                        # long literal run
            n = t + 3 if t else extended(18)
            out += src[ip:ip + n]
            ip += n
            state = 4
            continue
        else:                                   # two very short match forms
            length, base = (3, 2049) if state == 4 else (2, 1)
            dist = (src[ip] << 2) + (t >> 2) + base
            ip += 1
            state = t & 3
        start = len(out) - dist
        check(start >= 0, "corrupt compressed data")
        if dist >= length:
            out += out[start:start + length]
        else:
            piece = bytes(out[start:])
            out += (piece * (length // dist + 1))[:length]
        if state:
            out += src[ip:ip + state]
            ip += state
    check(ip == len(src) and len(out) == size, "unexpected decompressed size")
    return bytes(out)


def lzo1x_compress(src):
    """Simple greedy LZO1X compressor. The output is deterministic, so everybody gets the same disc image."""
    out = bytearray()
    end = len(src)
    bits = 18
    table = [-1] * (1 << bits)
    shift = 32 - bits
    from_bytes = int.from_bytes

    def extended(n):
        while n > 255:
            out.append(0)
            n -= 255
        out.append(n)

    def literals(a, b):
        n = b - a
        if not n:
            return
        if not out and n <= 238:
            out.append(17 + n)
        elif out and n <= 3:
            out[-2] |= n                        # stored in the two low bits of the previous match
        elif n <= 18:
            out.append(n - 3)
        else:
            out.append(0)
            extended(n - 18)
        out.extend(src[a:b])

    ip, lit = 4, 0                              # start with a few literals, so the stream start is unambiguous
    limit = end - 8
    while ip < limit:
        key = src[ip:ip + 4]
        h = ((from_bytes(key, "little") * 0x9E3779B1) & 0xFFFFFFFF) >> shift
        ref = table[h]
        table[h] = ip
        if ref < 0 or ip - ref > 0xBFFF or src[ref:ref + 4] != key:
            ip += 1 + ((ip - lit) >> 6)         # speed up through incompressible data
            continue
        dist = ip - ref
        n = 4
        while ip + n + 32 <= end and src[ref + n:ref + n + 32] == src[ip + n:ip + n + 32]:
            n += 32
        while ip + n < end and src[ref + n] == src[ip + n]:
            n += 1
        floor = lit if out else 4               # keep the first literal run at 4 bytes or more
        while ip > floor and ref > 0 and src[ip - 1] == src[ref - 1]:
            ip -= 1
            ref -= 1
            n += 1
        literals(lit, ip)
        if dist <= 2048 and n <= 8:
            d = dist - 1
            out.append((n - 1) << 5 | (d & 7) << 2)
            out.append(d >> 3)
        else:
            if dist <= 16384:
                d, first, small = dist - 1, 32, 33
            else:
                d = dist - 16384
                first, small = 16 | (d & 0x4000) >> 11, 9
                d &= 0x3FFF
            if n <= small:
                out.append(first | n - 2)
            else:
                out.append(first)
                extended(n - small)
            out.append(d << 2 & 0xFF)
            out.append(d >> 6)
        ip += n
        lit = ip
    literals(lit, end)
    out += b"\x11\0\0"
    return bytes(out)


# ------------------------------------------------------------------------------------- program container
def unpack_out(blob):
    """.out container: 36-byte header, LZO1X data, trailer, CRC32 of everything before it."""
    check(blob[:4] == b"XOZL", "ProcHMI.out has an unknown format")
    size, packed, crc = struct.unpack_from("<III", blob, 0x18)
    check(binascii.crc32(blob[:-4]) == struct.unpack("<I", blob[-4:])[0], "ProcHMI.out: file checksum is wrong")
    program = lzo1x_decompress(blob[0x24:0x24 + packed], size)
    check(binascii.crc32(program) == crc, "ProcHMI.out: content checksum is wrong")
    return program


def pack_out(program, reference):
    packed = lzo1x_compress(program)
    old = struct.unpack_from("<I", reference, 0x1C)[0]
    body = (reference[:0x18] + struct.pack("<III", len(program), len(packed), binascii.crc32(program))
            + packed + reference[0x24 + old:-4])
    return body + struct.pack("<I", binascii.crc32(body))


# ------------------------------------------------------------------------------------------- the fix itself
# MIPS IV, little endian. Virtual address = file offset in the code section.
def _i(op, rs, rt, imm):
    return op << 26 | rs << 21 | rt << 16 | imm & 0xFFFF


def addiu(rt, rs, imm): return _i(0x09, rs, rt, imm)
def andi(rt, rs, imm): return _i(0x0C, rs, rt, imm)
def lw(rt, off, base): return _i(0x23, base, rt, off)
def lbu(rt, off, base): return _i(0x24, base, rt, off)
def sb(rt, off, base): return _i(0x28, base, rt, off)
def sh(rt, off, base): return _i(0x29, base, rt, off)
def sw(rt, off, base): return _i(0x2B, base, rt, off)
def daddu(rd, rs, rt): return rs << 21 | rt << 16 | rd << 11 | 0x2D
def j(target): return 2 << 26 | target >> 2 & 0x3FFFFFF
def jal(target): return 3 << 26 | target >> 2 & 0x3FFFFFF


NOP, ZERO, SP, FP = 0, 0, 29, 30
BEQ, BNE, BGTZ = 4, 5, 7

GAP, GAP_END = 0x9A87A0, 0x9A9000               # unused zero bytes after the code
GLOBALS = 21                                    # $21 points to the driver's variables in this function

# driver variables, relative to $21
REQUEST = -0x1E48        # what the phone wants: 1 sign, 2 identify, 3 certificate, 4 login finished, 5 attached
TIMEOUT = -0x1E60        # reply timeout in ms
PRESENT = -0x1E98        # phone is plugged in
IDENTIFIED = -0x1E50     # full identification done
OUTSTANDING = -0x1E54    # replies we still wait for
LAST_ACKED = -0x1E5A     # command of the last acknowledgement

ON_IDENTIFY, ON_SIGN, ON_FINISHED = 0x98CE0C, 0x98CE64, 0x98CCE4     # start of the three short handlers
CERT_SEND = 0x98CF5C     # certificate was read, sending is about to start
CERT_WAIT = 0x98D200     # wait for the phone to acknowledge one part of the certificate
CERT_NEXT = 0x98D12C     # continue with the next part, $16 = result
MAIN_LOOP = 0x98CCD8     # back to the driver's main loop
WAIT_REPLY = 0x993920    # existing function: wait for a reply

SLICE_MS, SLICES = 250, 240                     # 240 x 250 ms = the original 60 s


class Assembler:
    def __init__(self, base):
        self.base, self.words, self.labels, self.branches = base, [], {}, []

    def label(self, name):
        self.labels[name] = self.base + 4 * len(self.words)

    def emit(self, *words):
        self.words += words

    def branch(self, op, rs, rt, name, delay_slot):
        self.branches.append((len(self.words), op, rs, rt, name))
        self.words += [0, delay_slot]

    def finish(self):
        for i, op, rs, rt, name in self.branches:
            self.words[i] = _i(op, rs, rt, (self.labels[name] - (self.base + 4 * i + 4)) >> 2)
        return struct.pack("<%dI" % len(self.words), *self.words)


def apply_fix(original):
    check(sha256(original) == ELF_SHA256, "ProcHMI is not the expected version (GM10.8V208)")
    elf = bytearray(original)
    check(not any(elf[GAP - 4:GAP_END]), "the gap for the new code is not empty")

    def word(address):                          # instructions we displace are taken from the user's own file
        return struct.unpack_from("<I", elf, address)[0]

    asm = Assembler(GAP)
    hooks = []
    taken = sb(ZERO, REQUEST, GLOBALS)          # "this request is being handled"

    # 1. A request is marked as taken as soon as its handler starts. Its wake-up signal may still be set, but it can't run
    #    the same step a second time any more.
    for name, site in (("identify", ON_IDENTIFY), ("sign", ON_SIGN), ("finished", ON_FINISHED)):
        asm.label(name)
        asm.emit(word(site), word(site + 4), j(site + 8), NOP)
        hooks.append((site, name, taken))

    # 2. The same for the certificate, right before the first part is sent. THIS is what makes the iPhone connect.
    #    The last acknowledged command is forgotten too, so that a late reply can't be mistaken for a new one.
    asm.label("cert_send")
    asm.emit(lbu(2, REQUEST, GLOBALS), addiu(3, ZERO, 3))
    asm.branch(BNE, 2, 3, "cert_send_go", word(CERT_SEND))
    asm.emit(taken)
    asm.label("cert_send_go")
    asm.emit(word(CERT_SEND + 4), j(CERT_SEND + 8), sh(ZERO, LAST_ACKED, GLOBALS))
    hooks.append((CERT_SEND, "cert_send", NOP))

    # 3. Safety net: wait in short slices. If the phone asks for something new meanwhile, stop and serve that.
    #    In: $4 = reply buffer, $17 = number of the next part.
    asm.label("cert_wait")
    asm.emit(addiu(SP, SP, -0x38), sw(4, 0x24, SP), addiu(2, ZERO, SLICES), sw(2, 0x20, SP),
             lw(2, TIMEOUT, GLOBALS), sw(2, 0x28, SP), addiu(2, ZERO, SLICE_MS), sw(2, TIMEOUT, GLOBALS))
    asm.label("slice")
    asm.emit(jal(WAIT_REPLY), lw(4, 0x24, SP))
    asm.branch(BEQ, 2, ZERO, "acked", lbu(5, REQUEST, GLOBALS))
    asm.branch(BNE, 5, ZERO, "restart", lbu(3, PRESENT, GLOBALS))
    asm.branch(BEQ, 3, ZERO, "done", lw(3, 0x20, SP))            # unplugged: original behaviour
    asm.branch(BGTZ, 2, 0, "done", addiu(3, 3, -1))              # phone reported an error: original behaviour
    asm.branch(BNE, 3, ZERO, "slice", sw(3, 0x20, SP))
    asm.branch(BEQ, ZERO, ZERO, "restart", NOP)
    asm.label("acked")
    asm.emit(addiu(3, ZERO, 1))
    asm.branch(BNE, 17, 3, "acked_later_part", addiu(3, ZERO, 3))
    asm.emit(andi(4, 5, 2))                                      # first part accepted: the phone knows who we are, and
    asm.branch(BEQ, 4, ZERO, "done", sw(FP, IDENTIFIED, GLOBALS))  # older identify/certificate requests are answered
    asm.branch(BEQ, ZERO, ZERO, "done", taken)
    asm.label("acked_later_part")
    asm.branch(BEQ, 5, 3, "restart", NOP)
    asm.label("done")
    asm.emit(lw(3, 0x28, SP), sw(3, TIMEOUT, GLOBALS), addiu(SP, SP, 0x38), j(CERT_NEXT), daddu(16, 2, ZERO))
    asm.label("restart")
    asm.emit(sw(ZERO, OUTSTANDING, GLOBALS),
             lw(3, 0x28, SP), sw(3, TIMEOUT, GLOBALS), addiu(SP, SP, 0x38), j(MAIN_LOOP), lbu(3, REQUEST, GLOBALS))
    hooks.append((CERT_WAIT, "cert_wait", NOP))

    code = asm.finish()
    gap_used = (len(code) + 7 & ~7) + 15 & ~15
    check(GAP + gap_used <= GAP_END, "the new code doesn't fit")
    elf[GAP:GAP + len(code)] = code
    for site, name, delay_slot in hooks:
        struct.pack_into("<II", elf, site, j(asm.labels[name]), delay_slot)

    # make the loader load the gap as well: first program segment and the .fini section
    segment = struct.unpack_from("<I", elf, 0x1C)[0]
    kind, _, start, _, file_size, mem_size = struct.unpack_from("<6I", elf, segment)
    check(kind == 1 and file_size == mem_size and start + file_size <= GAP, "unexpected program header")
    struct.pack_into("<II", elf, segment + 16, *[GAP + gap_used - start] * 2)
    sections = struct.unpack_from("<I", elf, 0x20)[0]
    count, names_index = struct.unpack_from("<HH", elf, 0x30)
    names = struct.unpack_from("<I", elf, sections + names_index * 40 + 16)[0]
    for i in range(count):
        header = sections + i * 40
        name = names + struct.unpack_from("<I", elf, header)[0]
        if elf[name:name + 6] == b".fini\0":
            struct.pack_into("<I", elf, header + 20, GAP + gap_used - struct.unpack_from("<I", elf, header + 12)[0])
            break
    else:
        raise PatchError("section .fini not found")
    return bytes(elf)


# ------------------------------------------------------------------------------------------------ disc image
def directory(iso, sector, size, joliet):
    """Yield (name, first sector, size, is_folder, record offset) for every entry of a folder."""
    pos, end = sector * SECTOR, sector * SECTOR + size
    while pos < end:
        length = iso[pos]
        if not length:
            pos = (pos // SECTOR + 1) * SECTOR
            continue
        raw = bytes(iso[pos + 33:pos + 33 + iso[pos + 32]])
        name = raw.decode("utf-16-be" if joliet and raw not in (b"\0", b"\1") else "latin-1")
        yield (name.split(";")[0].rstrip(".").lower(), struct.unpack_from("<I", iso, pos + 2)[0],
               struct.unpack_from("<I", iso, pos + 10)[0], bool(iso[pos + 25] & 2), pos)
        pos += length


def find_target(iso):
    """All directory records of ProcHMI.out: (first sector, size, record offset)."""
    found = []
    for sector in range(16, 64):
        vd = iso[sector * SECTOR:(sector + 1) * SECTOR]
        if vd[1:6] != b"CD001" or vd[0] == 255:
            break
        joliet = vd[0] == 2 and vd[88:91] in (b"%/@", b"%/C", b"%/E")
        if vd[0] != 1 and not joliet:
            continue
        for variant in VARIANTS:
            where = struct.unpack_from("<I", vd, 158)[0], struct.unpack_from("<I", vd, 166)[0]
            for part in FOLDER + [variant]:
                match = [e for e in directory(iso, *where, joliet) if e[0] == part and e[3]]
                check(match, "folder %s not found in the image" % part)
                where = match[0][1:3]
            found += [(e[1], e[2], e[4]) for e in directory(iso, *where, joliet) if e[0] == TARGET and not e[3]]
    check(len(found) == 4, "expected 4 directory entries for ProcHMI.out, found %d" % len(found))
    return found


def patch_image(factory):
    iso = bytearray(factory)
    records = find_target(iso)
    extents = sorted({(sector, size) for sector, size, _ in records})
    blobs = {bytes(iso[s * SECTOR:s * SECTOR + n]) for s, n in extents}
    check(len(blobs) == 1, "the Navi 600 and Navi 900 copies differ")
    reference = blobs.pop()

    say("Unpacking ProcHMI ...")
    program = unpack_out(reference)
    say("Adding the fix ...")
    fixed = apply_fix(program)
    check(sha256(fixed) == FIXED_ELF_SHA256, "internal error: the patched program is not the tested one")
    say("Packing it again (this takes a moment) ...")
    new = pack_out(fixed, reference)

    for sector, size in extents:
        room = (size + SECTOR - 1) // SECTOR * SECTOR
        check(len(new) <= room, "the patched file is too big for its place on the disc")
        iso[sector * SECTOR:sector * SECTOR + room] = new + bytes(room - len(new))
    for _, _, record in records:
        struct.pack_into("<I", iso, record + 10, len(new))
        struct.pack_into(">I", iso, record + 14, len(new))
    return bytes(iso)


def verify_image(factory, patched):
    """Independent check of the result: right program inside, nothing else touched."""
    records = find_target(patched)
    for sector, size in {(s, n) for s, n, _ in records}:
        check(sha256(unpack_out(patched[sector * SECTOR:sector * SECTOR + size])) == FIXED_ELF_SHA256, "verification failed")
    a, b = bytearray(factory), bytearray(patched)
    for sector, size, record in find_target(factory):
        room = (size + SECTOR - 1) // SECTOR * SECTOR
        for image in (a, b):
            image[sector * SECTOR:sector * SECTOR + room] = bytes(room)
            image[record + 10:record + 18] = bytes(8)
    check(a == b, "verification failed: something else on the disc changed")


def say(text):
    print(text, flush=True)


def main():
    if len(sys.argv) != 3:
        print(__doc__.strip())
        return 2
    source, target = sys.argv[1:]
    try:
        check(os.path.isfile(source), "file not found: " + source)
        check(not os.path.exists(target), "the output file already exists: " + target)
        started = time.time()
        say("Checking the factory image ...")
        with open(source, "rb") as f:
            factory = f.read()
        digest = sha256(factory)
        check(digest != FIXED_ISO_SHA256, "this image already contains the fix")
        check(digest == ISO_SHA256, "this is not the supported factory image.\n  expected SHA-256 %s\n  yours             %s"
              % (ISO_SHA256, digest))
        patched = patch_image(factory)
        say("Verifying the new image ...")
        verify_image(factory, patched)
        check(sha256(patched) == FIXED_ISO_SHA256, "internal error: unexpected result")
        with open(target, "xb") as f:
            f.write(patched)
        with open(target, "rb") as f:
            check(sha256(f.read()) == FIXED_ISO_SHA256, "the file was not written correctly, please try again")
    except PatchError as error:
        print("ERROR: %s\nNo usable image was written." % error, file=sys.stderr)
        return 1
    say("Done in %d s: %s\nSHA-256 %s" % (time.time() - started, target, FIXED_ISO_SHA256))
    return 0


if __name__ == "__main__":
    sys.exit(main())
