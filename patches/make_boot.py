#!/usr/bin/env python3
"""Build a patched boot image from the box's stock boot_a.img (header v2, gzip kernel, AVB footer kept).

Patches in the decompressed kernel:
  1. 0xc79cd4 `cbnz w0, #0xc79e74` -> NOP: snd_card_register no longer rejects card names
     outside the vendor allowlist (sdm660-snd-card-mtp / Loopback / UAC1_Gadget).
  2. Build user@host in both kernel banners: "zhangzy@ubuntu" -> "usbdac@patched" (same length),
     so /proc/version shows the patched kernel. The release string 4.19.157-perf is untouched
     (module vermagic must keep matching).
usage: make_boot.py IN_BOOT OUT_BOOT
"""
import gzip, hashlib, struct, sys, zlib

PS = 4096
NOP_OFF = 0xc79cd4
OLD_ID, NEW_ID = b'zhangzy@ubuntu', b'usbdac@patched'
assert len(OLD_ID) == len(NEW_ID)

al = lambda n: (n + PS - 1) // PS * PS
src, dst = sys.argv[1], sys.argv[2]
d = open(src, 'rb').read()
assert d[:8] == b'ANDROID!' and struct.unpack_from('<I', d, 40)[0] == 2
ks, rs = struct.unpack_from('<I', d, 8)[0], struct.unpack_from('<I', d, 16)[0]
ds = struct.unpack_from('<I', d, 1648)[0]
assert struct.unpack_from('<I', d, 24)[0] == 0 and struct.unpack_from('<I', d, 1632)[0] == 0  # no second / recovery_dtbo
foot = d[-64:]; assert foot[:4] == b'AVBf'
orig = struct.unpack_from('>Q', foot, 12)[0]
koff, roff = PS, PS + al(ks); doff = roff + al(rs)
assert doff + al(ds) == orig

ko = zlib.decompressobj(31).decompress(d[koff:koff + ks])
k = bytearray(ko)
w = struct.unpack_from('<I', k, NOP_OFF)[0]
assert (w >> 24) == 0x35 and (w & 31) == 0 and NOP_OFF + (((w >> 5) & 0x7ffff) << 2) == 0xc79e74, hex(w)
k[NOP_OFF:NOP_OFF + 4] = struct.pack('<I', 0xd503201f)
assert k.count(OLD_ID) == 2
k = bytearray(bytes(k).replace(OLD_ID, NEW_ID))

diffs = [i for i in range(len(ko)) if ko[i] != k[i]]
assert len(k) == len(ko)
nk = gzip.compress(bytes(k), compresslevel=9, mtime=0)
ram, dtb = d[roff:roff + rs], d[doff:doff + ds]
hdr = bytearray(d[:PS]); struct.pack_into('<I', hdr, 8, len(nk))
sha = hashlib.sha1()
for b in (nk, ram, b'', b'', dtb):
    sha.update(b); sha.update(struct.pack('<I', len(b)))
hdr[576:608] = sha.digest().ljust(32, b'\0')
pad = lambda b: b + b'\0' * (al(len(b)) - len(b))
img = bytes(hdr) + pad(nk) + pad(ram) + pad(dtb)
assert len(img) <= orig, 'patched image no longer fits before the AVB vbmeta'
out = img + b'\0' * (orig - len(img)) + d[orig:]
assert len(out) == len(d)
# self-check: re-extract and confirm only the intended kernel bytes changed
k2 = zlib.decompressobj(31).decompress(out[PS:PS + len(nk)])
assert k2 == bytes(k)
assert out[PS + al(len(nk)):PS + al(len(nk)) + rs] == ram
open(dst, 'wb').write(out)
print('changed kernel bytes:', len(diffs), 'ranges:',
      sorted({hex(i & ~0xf) for i in diffs}))
print('banner now:', bytes(k[k.find(b'Linux version'):k.find(b'Linux version') + 60]))
print('sha256', hashlib.sha256(out).hexdigest())
