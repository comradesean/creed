"""Stock zlib's deflate (levels 1-9, default window, memory and strategy)."""
import struct, zlib
WSIZE=32768; MAX_DIST=WSIZE-262; TOO_FAR=4096; SYMS=16383
CONFIG={1:(4,4,8,4),2:(4,5,16,8),3:(4,6,32,32),4:(4,4,16,16),5:(8,16,32,32),
        6:(8,16,128,128),7:(8,32,128,256),8:(32,128,258,1024),9:(32,258,258,4096)}
XL=[0]*8+[1]*4+[2]*4+[3]*4+[4]*4+[5]*4+[0]
XD=[0,0]+[i//2 for i in range(2,30)]; XD=[0,0,0,0]+[n for n in range(1,14) for _ in(0,1)]
XB=[0]*16+[2,3,7]
ORDER=[16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15]
LBASE=[];LCODE=[0]*256
n=0
for c in range(28):
    LBASE.append(n)
    for _ in range(1<<XL[c]):
        LCODE[n]=c; n+=1
LCODE[255]=28; LBASE.append(0)
DBASE=[];n=0
for c in range(30): DBASE.append(n); n+=1<<XD[c]
from bisect import bisect_right
DCODE=[bisect_right(DBASE,d)-1 for d in range(32768)]
def rev(code,n):
    r=0
    for _ in range(n): r=r<<1|code&1; code>>=1
    return r
def codes(lens):
    cnt=[0]*16
    for l in lens: cnt[l]+=1
    cnt[0]=0; nxt=[0]*16; code=0
    for b in range(1,16): code=(code+cnt[b-1])<<1; nxt[b]=code
    out=[]
    for l in lens:
        if l: out.append(rev(nxt[l],l)); nxt[l]+=1
        else: out.append(0)
    return out
SL=[8]*144+[9]*112+[7]*24+[8]*8; SLC=codes(SL); SD=[5]*30; SDC=[rev(i,5) for i in range(30)]

def build(freq,elems,extra,base,maxlen):
    """zlib's build_tree: (lengths, max_code). Mutates freq when forcing codes."""
    freq=freq+[0]*(elems+1); size=2*elems+1
    dad=[0]*size; ln=[0]*size; depth=[0]*size; heap=[0]*size
    hl=0; hm=size; mc=-1
    for i in range(elems):
        if freq[i]: hl+=1; heap[hl]=mc=i
    while hl<2:
        if mc<2: mc+=1; node=mc
        else: node=0
        hl+=1; heap[hl]=node; freq[node]=1
    def down(k):
        v=heap[k]; j=k<<1
        while j<=hl:
            if j<hl:
                a=heap[j+1]; b=heap[j]
                if freq[a]<freq[b] or freq[a]==freq[b] and depth[a]<=depth[b]: j+=1
            m=heap[j]
            if freq[v]<freq[m] or freq[v]==freq[m] and depth[v]<=depth[m]: break
            heap[k]=m; k=j; j<<=1
        heap[k]=v
    for i in range(hl//2,0,-1): down(i)
    node=elems
    while True:
        a=heap[1]; heap[1]=heap[hl]; hl-=1; down(1); b=heap[1]
        hm-=1; heap[hm]=a; hm-=1; heap[hm]=b
        freq[node]=freq[a]+freq[b]; depth[node]=max(depth[a],depth[b])+1
        dad[a]=dad[b]=node; heap[1]=node; node+=1; down(1)
        if hl<2: break
    hm-=1; heap[hm]=heap[1]
    cnt=[0]*16; ln[heap[hm]]=0; over=0; h=hm+1
    while h<size:
        x=heap[h]; bits=ln[dad[x]]+1
        if bits>maxlen: bits=maxlen; over+=1
        ln[x]=bits
        if x<=mc: cnt[bits]+=1
        h+=1
    if over:
        while over>0:
            bits=maxlen-1
            while not cnt[bits]: bits-=1
            cnt[bits]-=1; cnt[bits+1]+=2; cnt[maxlen]-=1; over-=2
        h=size
        for bits in range(maxlen,0,-1):
            x=cnt[bits]
            while x:
                h-=1; m=heap[h]
                if m>mc: continue
                ln[m]=bits; x-=1
    return [ln[i] if freq[i] else 0 for i in range(elems)],mc,freq
def runs(lens):
    out=[];prev=-1;nx=lens[0];count=0
    mx,mn=(138,3) if nx==0 else (7,4)
    for i in range(len(lens)):
        cur=nx; nx=lens[i+1] if i+1<len(lens) else -1; count+=1
        if count<mx and cur==nx: continue
        if count<mn: out+= [(cur,0)]*count
        elif cur:
            if cur!=prev: out.append((cur,0)); count-=1
            out.append((16,count-3))
        elif count<=10: out.append((17,count-3))
        else: out.append((18,count-11))
        count=0; prev=cur
        mx,mn=(138,3) if nx==0 else (6,3) if cur==nx else (7,4)
    return out

class Bits:
    def __init__(s): s.out=bytearray(b""); s.v=0; s.n=0
    def put(s,v,n):
        s.v|=v<<s.n; s.n+=n
        if s.n>=512:
            k=s.n>>3; s.out+=(s.v&((1<<k*8)-1)).to_bytes(k,'little'); s.v>>=k*8; s.n&=7
    def align(s):
        k=(s.n+7)>>3; s.out+=s.v.to_bytes(k,'little'); s.v=s.n=0

def compress(data,level=6):
    good,lazy,nice,chain=CONFIG[level]
    slow=level>=4; end=len(data); w=Bits()
    w.out+={0:b"\x78\x01",1:b"\x78\x5e",2:b"\x78\x9c",3:b"\x78\xda"}[0 if level<2 else 1 if level<6 else 2 if level==6 else 3]
    head={}; prev=[-1]*WSIZE; hget=head.get; M=WSIZE-1
    base=0; filled=0; blk=0; syms=[]
    def flush(pos,last):
        nonlocal blk,syms
        lf=[0]*286; df=[0]*30; lf[256]=1
        for d,l in syms:
            if d: lf[257+LCODE[l]]+=1; df[DCODE[d-1]]+=1
            else: lf[l]+=1
        ll,lm,lf2=build(lf,286,None,257,15); dl,dm,df2=build(df,30,None,0,15)
        # forced codes count as length but zlib nets them out: use original freq
        ex=sum(lf[257+i]*XL[i] for i in range(29))+sum(df[i]*XD[i] for i in range(30))
        opt=sum(map(int.__mul__,lf,ll))+sum(map(int.__mul__,df,dl))+ex
        sta=sum(map(int.__mul__,lf,SL))+5*sum(df)+ex
        # forced codes: opt_len-- once, + freq(1)*len
        opt+=sum((df2[i]-df[i])*dl[i]-(df2[i]-df[i]) for i in range(30))+sum((lf2[i]-lf[i])*(ll[i]-1) for i in range(286))
        r=runs(ll[:lm+1])+runs(dl[:dm+1]); bf=[0]*19
        for c,_ in r: bf[c]+=1
        bl,_,_=build(bf,19,None,0,7)
        opt+=sum(bf[i]*(bl[i]+XB[i]) for i in range(19))
        mb=18
        while mb>=3 and not bl[ORDER[mb]]: mb-=1
        opt+=3*(mb+1)+14
        ob=(opt+10)>>3; sb=(sta+10)>>3
        if sb<=ob: ob=sb
        n=pos-blk
        if n+4<=ob and blk>=base:
            w.put(last,3); w.align(); w.out+=struct.pack("<HH",n,n^0xffff)+data[blk:pos]
        else:
            if sb==ob: w.put(2+last,3); L,LC,D,DC=SL,SLC,SD,SDC
            else:
                w.put(4+last,3); w.put(lm-256,5); w.put(dm,5); w.put(mb-3,4)
                for i in range(mb+1): w.put(bl[ORDER[i]],3)
                bc=codes(bl)
                for c,x in r:
                    w.put(bc[c],bl[c])
                    if c>15: w.put(x,XB[c])
                L,LC,D,DC=ll,codes(ll),dl,codes(dl)
            put=w.put
            for d,l in syms:
                if d:
                    c=LCODE[l]; put(LC[257+c],L[257+c])
                    if XL[c]: put(l-LBASE[c],XL[c])
                    c=DCODE[d-1]; put(DC[c],D[c])
                    if XD[c]: put(d-1-DBASE[c],XD[c])
                else: put(LC[l],L[l])
            put(LC[256],L[256])
        if last: w.align()
        blk=pos; syms=[]
    def longest(s,cur,plen):
        ch=chain>>2 if slow and plen>=good else chain
        look=filled-s; ni=min(nice,look); best=plen; start=-1
        lim=max(base,s-MAX_DIST); top=min(258,look)
        if best>=look: return best,start
        tail=data[s:s+best+1]
        while True:
            if data[cur+best]==tail[best] and data[cur:cur+best+1]==tail:
                k=best+1
                while k<top and data[cur+k]==data[s+k]: k+=1
                best=k; start=cur
                if k>=ni: break
                tail=data[s:s+best+1]
            cur=prev[cur&M]
            if cur<=lim: break
            ch-=1
            if not ch: break
        return best,start
    def fill(s):
        nonlocal base,filled
        while True:
            more=2*WSIZE-(filled-base)
            if s-base>=WSIZE+MAX_DIST: base+=WSIZE; more+=WSIZE
            if filled==end: return
            filled=min(end,filled+more)
            if filled-s>=262: return
    def insert(s):
        h=(data[s]<<10^data[s+1]<<5^data[s+2])&0x7fff
        p=hget(h,-1); prev[s&M]=p; head[h]=s; return p
    s=0; ml=2; ms=0; avail=False
    while True:
        if filled-s<262:
            fill(s)
            if s==end: break
        hh=insert(s) if filled-s>=3 else -1
        ok=hh>base and s-hh<=MAX_DIST
        if slow:
            pl,pm=ml,ms; ml=2
            if ok and pl<lazy:
                ml,x=longest(s,hh,pl)
                if x>=0: ms=x
                if ml==3 and s-ms>TOO_FAR: ml=2
            if pl>=3 and ml<=pl:
                mx=filled-3; syms.append((s-1-pm,pl-3))
                for k in range(s+1,s+pl-1):
                    if k<=mx: insert(k)
                s+=pl-1; avail=False; ml=2
                if len(syms)==SYMS: flush(s,0)
            elif avail:
                syms.append((0,data[s-1]))
                if len(syms)==SYMS: flush(s,0)
                s+=1
            else: avail=True; s+=1
        else:
            m=2
            if ok: m,ms=longest(s,hh,2)
            if m>=3:
                syms.append((s-ms,m-3))
                if m<=lazy and filled-s-m>=3:
                    for k in range(s+1,s+m): insert(k)
                s+=m
            else: syms.append((0,data[s])); s+=1
            if len(syms)==SYMS: flush(s,0)
    if avail: syms.append((0,data[s-1]))
    flush(s,1)
    return bytes(w.out)+struct.pack(">I",zlib.adler32(data))
