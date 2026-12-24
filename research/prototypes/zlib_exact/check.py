import re,sys,hashlib,time,zlib,glob
from deflate import compress
t=open(sys.argv[1]).read()
def lcg(n):
    x=12345;o=bytearray()
    for _ in range(n): x=(x*1103515245+12345)&0x7fffffff;o.append(x>>16&255)
    return bytes(o)
V={"empty":b"","hello":b"hello world","repetitive":b"abcdefgh"*10000,"pseudo":lcg(100000),"zeros":bytes(65536),"text":b"The quick brown fox jumps over the lazy dog. "*2000}
bad=0
for name,body in re.findall(r'"(\w+)":\s*\{((?:\s*\d: "[0-9a-f]{40}",?)+)\}',t):
    for l,h in re.findall(r'(\d): "(\w+)"',body):
        g=compress(V[name],int(l)); ok=hashlib.sha1(g).hexdigest()==h; bad+=not ok
        print(name,l,"ok" if ok else "DIFF",zlib.decompress(g)==V[name])
for f in sys.argv[2:]:
    raw=open(f,'rb').read(); off=raw.find(b"\x78\x9c",0,64); plain=zlib.decompressobj().decompress(raw[off:])
    a=time.time(); g=compress(plain,6)
    print(f[-60:],len(raw),"offset",off,"plain",len(plain),"mine",len(g),"EXACT" if g==raw[off:off+len(g)] else "DIFF",round(time.time()-a,1),"s")
