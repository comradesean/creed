import random,sys,glob,os
r=random.Random(7)
def w(n,b): open(f"in/{n}.bin","wb").write(b)
for i,n in enumerate([1,2,3,4,257,258,259,261,262,263,16382,16383,16384,32505,32506,32507,32768,33030,65274,65275,65536,98304]):
    w(f"skew{n}",bytes(min(255,int(r.expovariate(.05))) for _ in range(n)))
    w(f"two{n}",bytes(r.choice(b"ab") for _ in range(n)))
for i in range(12):
    o=bytearray()
    while len(o)<r.randrange(1000,300000):
        if o and r.random()<.6:
            d=r.randrange(1,min(len(o),40000)+1); l=r.randrange(3,600)
            for _ in range(l): o.append(o[-d])
        else: o+=bytes(int(r.random()**3*256) for _ in range(r.randrange(1,60)))
    w(f"mix{i}",bytes(o))
f=[1,1]
while len(f)<24: f.append(f[-1]+f[-2])
b=bytearray(b"".join(bytes([i*7%256])*c for i,c in enumerate(f))); r.shuffle(b); w("fib",bytes(b))
R=sys.argv[1]
for i,p in enumerate(sorted(glob.glob(R+"/runtime/assets/gamesettings/**/*",recursive=True))+[R+"/docs/uplay.md",R+"/cmd/acbserver/main.go"]):
    if os.path.isfile(p): w(f"real{i}",open(p,"rb").read()[:400000])
