#!/usr/bin/env python3
"""Build the images of the permanent USB DAC version from the installed ones.

  boot   : BOOT_PATCHED + kernel cmdline `snd_usb_audio.index=8,9,10,11`, so USB sound cards
           never take card 0 (Carlinkit's car link/HDMI forwarder expects the built-in chip there).
  vendor : VENDOR with the licence comment at the top of /vendor/etc/init/ipacm.rc overwritten
           in place (same length) by an init hook that runs /data/vendor/usbdac/boot.sh at early-boot.
           dm-verity hash tree regenerated (checked first: rebuilding the untouched image gives the
           original root digest).
  vbmeta : VBMETA with the new vendor root digest and boot digest. Not re-signed: the
           bootloader is unlocked (orange), which already accepts the patched kernel the same way.
           FEC data of vendor is left as it was (only used to repair blocks that fail verification).

usage: make_perm.py BOOT_PATCHED VBMETA VENDOR IPACM_RC OUTDIR
  BOOT_PATCHED: output of patches/make_boot.py; VBMETA, VENDOR: the box's vbmeta_a and vendor images;
  IPACM_RC: /vendor/etc/init/ipacm.rc pulled from the box (used to find it inside the vendor image).
"""
import hashlib, os, shutil, struct, sys

BOOT_IN, VBMETA_IN, VENDOR_IN, RC_IN, out = sys.argv[1:6]
os.makedirs(out, exist_ok=True)
CMDLINE_ADD = b' snd_usb_audio.index=8,9,10,11'
# boot.sh binds the files (init waits for it); the rate service is a real service because init kills
# everything an exec'd script leaves behind (vendor API >= 30)
HOOK = (b'on early-boot\n    exec u:r:init:s0 root root -- /system/bin/sh /data/vendor/usbdac/boot.sh\n'
        b'service vendor.usbdac_rate /system/bin/sh /data/vendor/usbdac/ratefollow.sh\n'
        b'    disabled\n    oneshot\n    seclabel u:r:init:s0\n')
RC_ORIG = open(RC_IN, 'rb').read()   # pulled from the box: /vendor/etc/init/ipacm.rc


def descriptors(vb):
    """yield (tag, body_offset, body) of each descriptor in a vbmeta blob"""
    assert vb[:4] == b'AVB0'
    auth = struct.unpack_from('>Q', vb, 12)[0]
    doff, dsz = struct.unpack_from('>QQ', vb, 96)
    p = 256 + auth + doff
    end = p + dsz
    while p < end:
        tag, n = struct.unpack_from('>QQ', vb, p)
        yield tag, p + 16, vb[p + 16:p + 16 + n]
        p += 16 + n


def find(vb, want_tag, name):
    for tag, off, b in descriptors(vb):
        if tag == 1 and want_tag == 1:      # hashtree
            pl, sl, rl = struct.unpack_from('>III', b, 88)
            if b[164:164 + pl] == name:
                ht = dict(zip('ver isz toff tsz dbs hbs fecn fecoff fecsz'.split(),
                              struct.unpack_from('>IQQQIIIQQ', b, 0)))
                ht['alg'] = b[56:88].rstrip(b'\0')
                ht['salt'] = b[164 + pl:164 + pl + sl]
                ht['digest_off'] = off + 164 + pl + sl
                ht['digest'] = b[164 + pl + sl:164 + pl + sl + rl]
                return ht
        if tag == 2 and want_tag == 2:      # hash
            isz = struct.unpack_from('>Q', b, 0)[0]
            pl, sl, dl = struct.unpack_from('>III', b, 40)
            if b[116:116 + pl] == name:
                return dict(isz=isz, alg=b[8:40].rstrip(b'\0'), salt=b[116 + pl:116 + pl + sl],
                            digest_off=off + 116 + pl + sl, digest=b[116 + pl + sl:116 + pl + sl + dl])
    raise KeyError(name)


def footer_vbmeta(f, size):
    f.seek(size - 64); ft = f.read(64)
    assert ft[:4] == b'AVBf'
    orig, vboff, vbsz = struct.unpack_from('>QQQ', ft, 12)
    return vboff, vbsz


def hash_tree(f, image_size, bs, salt, alg):
    """dm-verity tree as avbtool builds it: returns (root_digest, tree_bytes)
    (sha1 entries are padded to 32 bytes, like avbtool's digest_padding)"""
    H = lambda b: hashlib.new(alg, b).digest()
    pad = b'\0' * (32 - hashlib.new(alg).digest_size)
    sizes = []
    size = image_size
    while size > bs:
        size = -(-(-(-size // bs) * 32) // bs) * bs
        sizes.append(size)
    offsets = [sum(sizes[n + 1:]) for n in range(len(sizes))]
    tree = bytearray(sum(sizes))
    src_size = image_size
    level = None
    for n in range(len(sizes)):
        outl = bytearray()
        if n == 0:
            f.seek(0)
            remaining = src_size
            while remaining > 0:
                blk = f.read(min(bs, remaining))
                remaining -= len(blk)
                outl += H(salt + blk.ljust(bs, b'\0')) + pad
        else:
            prev = tree[offsets[n - 1]:offsets[n - 1] + src_size]
            for i in range(0, src_size, bs):
                outl += H(salt + bytes(prev[i:i + bs]).ljust(bs, b'\0')) + pad
        outl += b'\0' * (-(-len(outl) // bs) * bs - len(outl))
        tree[offsets[n]:offsets[n] + len(outl)] = outl
        src_size = len(outl)
        level = outl
    return H(salt + bytes(level)), bytes(tree)


vbmeta = bytearray(open(VBMETA_IN, 'rb').read())

# ---- boot
boot = bytearray(open(BOOT_IN, 'rb').read())
cmd = bytes(boot[64:64 + 512]).split(b'\0')[0]
assert CMDLINE_ADD.strip() not in cmd
new_cmd = cmd + CMDLINE_ADD
assert len(new_cmd) < 512
boot[64:64 + 512] = new_cmd.ljust(512, b'\0')
bh = find(vbmeta, 2, b'boot')
assert bh['alg'] == b'sha256'
bdig = hashlib.sha256(bh['salt'] + bytes(boot[:bh['isz']])).digest()
vbmeta[bh['digest_off']:bh['digest_off'] + 32] = bdig
with open(os.path.join(out, 'boot.img'), 'wb') as f:
    f.write(boot)
with open(os.path.join(out, 'boot.img'), 'r+b') as f:   # keep the image's own footer vbmeta consistent
    vboff, vbsz = footer_vbmeta(f, len(boot))
    fv = bytearray(boot[vboff:vboff + vbsz])
    d = find(fv, 2, b'boot'); fv[d['digest_off']:d['digest_off'] + 32] = bdig
    f.seek(vboff); f.write(fv)
print('boot cmdline:', new_cmd.decode())

# ---- vendor
vt = find(vbmeta, 1, b'vendor')
alg = vt['alg'].decode(); assert alg in ('sha1', 'sha256') and vt['dbs'] == vt['hbs'] == 4096
vpath = os.path.join(out, 'vendor.img')
print('copying vendor image...')
shutil.copyfile(VENDOR_IN, vpath)
with open(vpath, 'r+b') as f:
    root0, _ = hash_tree(f, vt['isz'], 4096, vt['salt'], alg)
    assert root0 == vt['digest'], 'hash tree code does not reproduce the original root digest'
    print('self-check: original vendor root digest reproduced')
    f.seek(0); data = f.read(vt['isz'])
    at = data.find(RC_ORIG)
    assert at >= 0 and data.find(RC_ORIG, at + 1) < 0, 'ipacm.rc not found exactly once (contiguous)'
    L = RC_ORIG.index(b'\n', len(HOOK) + 1)
    repl = HOOK + b'#' * (L - len(HOOK)) + b'\n'
    assert len(repl) == L + 1 and all(l.startswith(b'#') or not l for l in RC_ORIG[:L + 1].split(b'\n'))
    new_rc = repl + RC_ORIG[L + 1:]
    assert len(new_rc) == len(RC_ORIG)
    f.seek(at); f.write(new_rc)
    del data
    root, tree = hash_tree(f, vt['isz'], 4096, vt['salt'], alg)
    assert len(tree) == vt['tsz']
    f.seek(vt['toff']); f.write(tree)
    vboff, vbsz = footer_vbmeta(f, os.path.getsize(vpath))
    f.seek(vboff); fv = bytearray(f.read(vbsz))
    d = find(fv, 1, b'vendor'); fv[d['digest_off']:d['digest_off'] + len(root)] = root
    f.seek(vboff); f.write(fv)
assert len(root) == len(vt['digest'])
vbmeta[vt['digest_off']:vt['digest_off'] + len(root)] = root
open(os.path.join(out, 'vbmeta.img'), 'wb').write(vbmeta)
open(os.path.join(out, 'ipacm.rc.new'), 'wb').write(new_rc)
print('ipacm.rc patched at image offset', at)
print('vendor root', root.hex())
for n in ('boot.img', 'vendor.img', 'vbmeta.img'):
    h = hashlib.sha256()
    with open(os.path.join(out, n), 'rb') as f:
        for c in iter(lambda: f.read(1 << 20), b''):
            h.update(c)
    print(n, h.hexdigest())
