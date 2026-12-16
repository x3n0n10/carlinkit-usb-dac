#!/usr/bin/env python3
"""Fix the audioserver crash when a USB DAC is routed through Android's mixer (SC218-T6.00.05).

Carlinkit added a "suding_audio changePackageName" step to AudioFlinger's Track constructor that
looks up the client app's package via client->pid(). Tracks that AudioFlinger creates itself
(OutputTrack, used by the DuplicatingThread that plays to two outputs at once) have no client,
so this dereferences NULL and audioserver crashes (SIGSEGV in DuplicatingThread::addOutputTrack).

Patch (arm64, /system/lib64/libaudioflinger.so), right after `ldr x20, [x8]` loads the client:
    0xf4234  adrp x8, ... ; add x8, ... ; ldr x1, [x20] ; cmp x1, x8 ; b.ne <cfi_fail>
 -> 0xf4234  cbz x20, 0xf49b8 ; nop ; nop ; nop ; nop
i.e. "no client -> jump past Carlinkit's package lookup". The four nops drop the compiler's CFI
vtable check on that pointer (it is the load `ldr x1, [x20]` that crashed on NULL).
Located by byte pattern, verified by hashes.

usage: patch_libaudioflinger.py IN OUT
"""
import hashlib, sys

ORIG_SHA = 'a1c79e6fd1f101bd3eee'          # prefix of sha256 of the SC218-T6.00.05 library
NEW_SHA = '2d2e5e18a44c2a336280'
OLD = bytes.fromhex('080100b008e13491810240f93f0008eb418b0054')
NEW = bytes.fromhex('343c00b41f2003d51f2003d51f2003d51f2003d5')
CTX = bytes.fromhex('f60319aa140140f9')       # mov x22, x25 ; ldr x20, [x8]  (the two instructions before)

src, dst = sys.argv[1], sys.argv[2]
d = bytearray(open(src, 'rb').read())
h = hashlib.sha256(d).hexdigest()
if not h.startswith(ORIG_SHA):
    print(f'warning: input sha256 {h[:20]}... is not the tested one ({ORIG_SHA}...)')
at = d.find(CTX + OLD)
assert at >= 0 and d.find(CTX + OLD, at + 1) < 0, 'pattern not found exactly once: different firmware?'
at += len(CTX)
# the cbz is PC-relative: only valid at the tested offset (0xf4234 -> target 0xf49b8)
assert at == 0xf4234, f'pattern at {hex(at)}, expected 0xf4234: recompute the cbz target for this build'
d[at:at + len(OLD)] = NEW
open(dst, 'wb').write(d)
h2 = hashlib.sha256(d).hexdigest()
print('patched at', hex(at), 'sha256', h2, 'OK' if h2.startswith(NEW_SHA) else '(not the tested result)')
