#!/usr/bin/env python3
"""Build a full A/B OTA payload.bin (update_engine v2) from raw partition images and sign it.

usage: build_payload.py OUT_DIR KEY.pem MAX_TIMESTAMP name=path [name=path ...]
Dynamic partitions (system, system_ext, product, vendor) go into group qti_dynamic_partitions.
Writes OUT_DIR/payload.bin and OUT_DIR/payload_properties.txt.
"""
import base64, hashlib, lzma, os, struct, sys
from concurrent.futures import ProcessPoolExecutor
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

BS = 4096
CHUNK = 2 * 1024 * 1024
DYNAMIC = ['system', 'product', 'vendor', 'system_ext']  # order as in the vendor's own payload
GROUP, GROUP_SIZE = 'qti_dynamic_partitions', 7511998464
REPLACE, REPLACE_XZ, ZERO = 0, 8, 6

# --- minimal protobuf encoder ---
def varint(n):
    out = bytearray()
    while True:
        b = n & 0x7f; n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n: return bytes(out)
def f_int(fn, v): return varint(fn << 3) + varint(v)
def f_bytes(fn, b): return varint(fn << 3 | 2) + varint(len(b)) + b
def f_fixed32(fn, v): return varint(fn << 3 | 5) + struct.pack('<I', v)

def extent(start, num): return f_int(1, start) + f_int(2, num)

def chunk_op(args):
    path, off, length = args
    with open(path, 'rb') as f:
        f.seek(off); data = f.read(length)
    assert len(data) == length and length % BS == 0
    if data.count(0) == length:
        return ZERO, None
    xz = lzma.compress(data, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32, preset=6)
    if len(xz) < length:
        return REPLACE_XZ, xz
    return REPLACE, data

def rsa_sign_digest(key, digest):
    from cryptography.hazmat.primitives.asymmetric.utils import Prehashed
    return key.sign(digest, padding.PKCS1v15(), Prehashed(hashes.SHA256()))

def signatures_proto(sig):
    # Signatures { Signature { data=2, unpadded_signature_size=3 } }, same layout as the vendor payload
    return f_bytes(1, f_bytes(2, sig) + f_fixed32(3, len(sig)))

def main():
    out_dir, key_path, max_ts = sys.argv[1], sys.argv[2], int(sys.argv[3])
    parts = [a.split('=', 1) for a in sys.argv[4:]]
    key = serialization.load_pem_private_key(open(key_path, 'rb').read(), None)
    os.makedirs(out_dir, exist_ok=True)
    blob_path = os.path.join(out_dir, 'blobs.tmp')
    part_msgs = []
    data_off = 0
    with open(blob_path, 'wb') as blobs, ProcessPoolExecutor() as ex:
        for name, path in parts:
            size = os.path.getsize(path)
            assert size % BS == 0, (name, size)
            jobs = [(path, o, min(CHUNK, size - o)) for o in range(0, size, CHUNK)]
            ops = b''
            for (p, o, ln), (typ, blob) in zip(jobs, ex.map(chunk_op, jobs, chunksize=4)):
                op = f_int(1, typ)
                if blob is not None:
                    op += f_int(2, data_off) + f_int(3, len(blob))
                op += f_bytes(6, extent(o // BS, ln // BS))
                if blob is not None:
                    op += f_bytes(8, hashlib.sha256(blob).digest())
                    blobs.write(blob); data_off += len(blob)
                ops += f_bytes(8, op)
            h = hashlib.sha256()
            with open(path, 'rb') as f:
                for c in iter(lambda: f.read(1 << 24), b''): h.update(c)
            info = f_int(1, size) + f_bytes(2, h.digest())
            part_msgs.append(f_bytes(1, name.encode()) + f_bytes(7, info) + ops)
            print(f'{name}: {size} bytes, {len(jobs)} ops, data so far {data_off}', flush=True)

    dummy_sig = signatures_proto(b'\0' * (key.key_size // 8))
    dyn_names = [n for n, _ in parts if n in DYNAMIC]
    group = f_bytes(1, GROUP.encode()) + f_int(2, GROUP_SIZE) + b''.join(f_bytes(3, n.encode()) for n in dyn_names)
    dpm = f_bytes(1, group) + f_int(2, 1)  # snapshot_enabled = true (Virtual A/B)
    manifest = (f_int(3, BS) + f_int(4, data_off) + f_int(5, len(dummy_sig)) + f_int(12, 0)
                + b''.join(f_bytes(13, m) for m in part_msgs) + f_int(14, max_ts) + f_bytes(15, dpm))
    header = b'CrAU' + struct.pack('>QQI', 2, len(manifest), len(dummy_sig))
    md = hashlib.sha256(header + manifest).digest()
    meta_sig = signatures_proto(rsa_sign_digest(key, md))
    assert len(meta_sig) == len(dummy_sig)

    ph = hashlib.sha256(header + manifest)
    with open(blob_path, 'rb') as f:
        for c in iter(lambda: f.read(1 << 24), b''): ph.update(c)
    pay_sig = signatures_proto(rsa_sign_digest(key, ph.digest()))
    assert len(pay_sig) == len(dummy_sig)

    out = os.path.join(out_dir, 'payload.bin')
    fh = hashlib.sha256()
    with open(out, 'wb') as o, open(blob_path, 'rb') as f:
        for c in [header, manifest, meta_sig]: o.write(c); fh.update(c)
        for c in iter(lambda: f.read(1 << 24), b''): o.write(c); fh.update(c)
        o.write(pay_sig); fh.update(pay_sig)
    os.remove(blob_path)
    fsize = os.path.getsize(out)
    props = (f'FILE_HASH={base64.b64encode(fh.digest()).decode()}\nFILE_SIZE={fsize}\n'
             f'METADATA_HASH={base64.b64encode(md).decode()}\nMETADATA_SIZE={len(header) + len(manifest)}\n')
    open(os.path.join(out_dir, 'payload_properties.txt'), 'w').write(props)
    # for `update_engine_client --verify --metadata=...` (dry check on the box)
    open(os.path.join(out_dir, 'payload_metadata.bin'), 'wb').write(header + manifest + meta_sig)
    print(props)

if __name__ == '__main__':
    main()
