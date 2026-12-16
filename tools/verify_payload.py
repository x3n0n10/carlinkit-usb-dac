"""verify_payload.py payload.bin cert.pem [payload_properties.txt] - checks both signatures, op hashes, and props."""
import sys,struct,hashlib,base64
from cryptography import x509
pub=x509.load_pem_x509_certificate(open(sys.argv[2],'rb').read()).public_key().public_numbers()
def varint(b,i):
    r=s=0
    while True:
        c=b[i]; i+=1; r|=(c&0x7f)<<s; s+=7
        if c<0x80: return r,i
def parse(b):
    i=0; out=[]
    while i<len(b):
        k,i=varint(b,i); fn,wt=k>>3,k&7
        if wt==0: v,i=varint(b,i)
        elif wt==2: l,i=varint(b,i); v=b[i:i+l]; i+=l
        elif wt==5: v=b[i:i+4]; i+=4
        elif wt==1: v=b[i:i+8]; i+=8
        out.append((fn,wt,v))
    return out
def ok(sigproto,digest):
    s=[v for fn,_,v in parse(sigproto) if fn==1][0]; d=[v for fn,_,v in parse(s) if fn==2][0]
    m=pow(int.from_bytes(d,'big'),pub.e,pub.n).to_bytes(len(d),'big')
    return m.startswith(b'\x00\x01\xff') and m.endswith(bytes.fromhex('3031300d060960864801650304020105000420')+digest)
f=open(sys.argv[1],'rb'); h=f.read(24); mg,ver,msz,ssz=struct.unpack('>4sQQI',h); assert mg==b'CrAU' and ver==2
man=f.read(msz); msig=f.read(ssz); top=parse(man); t={fn:v for fn,_,v in top}
print('metadata signature OK:', ok(msig, hashlib.sha256(h+man).digest()))
base=24+msz+ssz; f.seek(base); data=f.read(t[4]); psig=f.read(t[5]); assert not f.read()
print('payload signature OK:', ok(psig, hashlib.sha256(h+man+data).digest()))
bad=0
for fn,_,p in top:
    if fn!=13: continue
    pp=parse(p); name=[v for a,_,v in pp if a==1][0].decode(); nops=0
    for a,_,o in pp:
        if a!=8: continue
        od={x:v for x,_,v in parse(o)}; nops+=1
        if 2 in od and hashlib.sha256(data[od[2]:od[2]+od[3]]).digest()!=od[8]: bad+=1
    print(name, nops, 'ops')
print('op hash mismatches:', bad, '| max_timestamp', t.get(14))
if len(sys.argv)>3:
    p=dict(l.split('=',1) for l in open(sys.argv[3]).read().split())
    f.seek(0); fh=hashlib.sha256(f.read()).digest()
    print('props OK:', base64.b64decode(p['FILE_HASH'])==fh and int(p['METADATA_SIZE'])==24+msz and base64.b64decode(p['METADATA_HASH'])==hashlib.sha256(h+man).digest())
