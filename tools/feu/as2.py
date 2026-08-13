#!/usr/bin/env python3
"""AS2 (ActionScript 2 / SWF4-7 AVM1) disassembler + light decompiler.
Scans a Ubisoft .feu (UEF) container for embedded AVM1 action streams,
which begin with a ConstantPool (0x88) action, and renders them.
"""
import struct, sys, io

def u8(d,i): return d[i]
def u16(d,i): return struct.unpack_from('<H',d,i)[0]
def s16(d,i): return struct.unpack_from('<h',d,i)[0]
def u32(d,i): return struct.unpack_from('<I',d,i)[0]
def f32(d,i): return struct.unpack_from('<f',d,i)[0]
def f64(d,i):
    # SWF doubles are word-swapped in AVM1 push
    b=d[i:i+8]
    return struct.unpack('<d', b[4:8]+b[0:4])[0]

def cstr(d,i):
    j=d.index(b'\0',i)
    return d[i:j].decode('utf-8','replace'), j+1

NAMES = {
0x04:'NextFrame',0x05:'PrevFrame',0x06:'Play',0x07:'Stop',0x08:'ToggleQuality',0x09:'StopSounds',
0x0A:'Add',0x0B:'Subtract',0x0C:'Multiply',0x0D:'Divide',0x0E:'Equals',0x0F:'Less',
0x10:'And',0x11:'Or',0x12:'Not',0x13:'StringEquals',0x14:'StringLength',0x15:'StringExtract',
0x17:'Pop',0x18:'ToInteger',0x1C:'GetVariable',0x1D:'SetVariable',
0x20:'SetTarget2',0x21:'StringAdd',0x22:'GetProperty',0x23:'SetProperty',0x24:'CloneSprite',
0x25:'RemoveSprite',0x26:'Trace',0x27:'StartDrag',0x28:'EndDrag',0x29:'StringLess',
0x2A:'Throw',0x2B:'CastOp',0x2C:'ImplementsOp',0x2D:'CallFunctionFire',0x30:'RandomNumber',0x31:'MBStringLength',
0x32:'CharToAscii',0x33:'AsciiToChar',0x34:'GetTime',0x35:'MBStringExtract',
0x36:'MBCharToAscii',0x37:'MBAsciiToChar',0x3A:'Delete',0x3B:'Delete2',0x3C:'DefineLocal',
0x3D:'CallFunction',0x3E:'Return',0x3F:'Modulo',0x40:'NewObject',0x41:'DefineLocal2',
0x42:'InitArray',0x43:'InitObject',0x44:'TypeOf',0x45:'TargetPath',0x46:'Enumerate',
0x47:'Add2',0x48:'Less2',0x49:'Equals2',0x4A:'ToNumber',0x4B:'ToString',0x4C:'PushDuplicate',
0x4D:'StackSwap',0x4E:'GetMember',0x4F:'SetMember',0x50:'Increment',0x51:'Decrement',
0x52:'CallMethod',0x53:'NewMethod',0x54:'InstanceOf',0x55:'Enumerate2',
0x60:'BitAnd',0x61:'BitOr',0x62:'BitXor',0x63:'BitLShift',0x64:'BitRShift',0x65:'BitURShift',
0x66:'StrictEquals',0x67:'Greater',0x68:'StringGreater',0x69:'Extends',
0x81:'GotoFrame',0x83:'GetURL',0x87:'StoreRegister',0x88:'ConstantPool',
0x8A:'WaitForFrame',0x8B:'SetTarget',0x8C:'GoToLabel',0x8D:'WaitForFrame2',
0x8E:'DefineFunction2',0x8F:'Try',0x94:'With',0x96:'Push',0x99:'Jump',0x9A:'GetURL2',
0x9B:'DefineFunction',0x9D:'If',0x9E:'Call',0x9F:'GotoFrame2',
}

class Fn:
    pass

def parse(d, start, end, pool):
    """Return list of (offset, opcode, name, args) records."""
    out=[]
    i=start
    while i < end:
        op=d[i]
        if op==0:
            out.append((i,0,'End',None)); i+=1
            break
        if op<0x80:
            out.append((i,op,NAMES.get(op,'Unknown%02X'%op),None)); i+=1; continue
        if i+3>end: break
        L=u16(d,i+1)
        body=d[i+3:i+3+L]
        nxt=i+3+L
        name=NAMES.get(op,'Unknown%02X'%op)
        arg=None
        try:
            if op==0x96: # Push
                vals=[]; j=0
                while j<len(body):
                    t=body[j]; j+=1
                    if t==0: s,j2=cstr(body,j); vals.append(('str',s)); j=j2
                    elif t==1: vals.append(('flt',f32(body,j))); j+=4
                    elif t==2: vals.append(('null',None))
                    elif t==3: vals.append(('undef',None))
                    elif t==4: vals.append(('reg',body[j])); j+=1
                    elif t==5: vals.append(('bool',bool(body[j]))); j+=1
                    elif t==6: vals.append(('dbl',f64(body,j))); j+=8
                    elif t==7: vals.append(('int',struct.unpack_from('<i',body,j)[0])); j+=4
                    elif t==8:
                        k=body[j]; j+=1
                        vals.append(('const', pool[k] if k<len(pool) else '<c%d>'%k))
                    elif t==9:
                        k=u16(body,j); j+=2
                        vals.append(('const', pool[k] if k<len(pool) else '<c%d>'%k))
                    else:
                        vals.append(('?',t)); break
                arg=vals
            elif op==0x88:
                n=u16(body,0); j=2; ss=[]
                for _ in range(n):
                    s,j=cstr(body,j); ss.append(s)
                arg=ss
            elif op==0x99 or op==0x9D:
                arg=s16(body,0)
            elif op==0x87:
                arg=body[0]
            elif op==0x8B or op==0x8C:
                arg=cstr(body,0)[0]
            elif op==0x83:
                a,j=cstr(body,0); b,j=cstr(body,j); arg=(a,b)
            elif op==0x9A:
                arg=body[0]
            elif op==0x81:
                arg=u16(body,0)
            elif op==0x9F:
                arg=body[0]
            elif op==0x9B: # DefineFunction
                nm,j=cstr(body,0)
                n=u16(body,j); j+=2
                ps=[]
                for _ in range(n):
                    s,j=cstr(body,j); ps.append(s)
                cs=u16(body,j); j+=2
                f=Fn(); f.name=nm; f.params=ps; f.start=nxt; f.end=nxt+cs; f.regs=None
                arg=f; nxt=f.end
            elif op==0x8E: # DefineFunction2
                nm,j=cstr(body,0)
                n=u16(body,j); j+=2
                regcount=body[j]; j+=1
                flags=u16(body,j); j+=2
                ps=[]
                for _ in range(n):
                    r=body[j]; j+=1
                    s,j=cstr(body,j); ps.append((r,s))
                cs=u16(body,j); j+=2
                f=Fn(); f.name=nm; f.params=ps; f.start=nxt; f.end=nxt+cs
                f.regs=regcount; f.flags=flags
                arg=f; nxt=f.end
            elif op==0x94:
                sz=u16(body,0)
                arg=(nxt,nxt+sz); nxt=nxt+sz
            elif op==0x8F:
                fl=body[0]
                ts=u16(body,1); cs2=u16(body,3); fs=u16(body,5)
                j=7
                if fl & 4:
                    cname='r%d'%body[j]; j+=1
                else:
                    cname,j=cstr(body,j)
                t=Fn(); t.flags=fl; t.cname=cname
                t.ts=(nxt,nxt+ts); t.cs=(nxt+ts,nxt+ts+cs2); t.fs=(nxt+ts+cs2,nxt+ts+cs2+fs)
                arg=t; nxt=nxt+ts+cs2+fs
        except Exception as e:
            arg=('ERR',str(e))
        out.append((i,op,name,arg))
        i=nxt
    return out

# ---------- rendering with stack simulation ----------

REGN = {}

def lit(v):
    t,x=v
    if t=='str' or t=='const':
        return '"%s"'%x.replace('\\','\\\\').replace('"','\\"')
    if t=='null': return 'null'
    if t=='undef': return 'undefined'
    if t=='bool': return 'true' if x else 'false'
    if t=='reg': return 'r%d'%x
    if t in ('int',): return str(x)
    if t in ('flt','dbl'):
        return str(int(x)) if x==int(x) else repr(x)
    return str(x)

BIN = {0x0A:'+',0x0B:'-',0x0C:'*',0x0D:'/',0x0E:'==',0x0F:'<',0x10:'&&',0x11:'||',
       0x13:'eq',0x21:'add',0x29:'lt',0x3F:'%',0x47:'+',0x48:'<',0x49:'==',
       0x60:'&',0x61:'|',0x62:'^',0x63:'<<',0x64:'>>',0x65:'>>>',0x66:'===',0x67:'>',0x68:'gt'}

def render(d, recs, pool, out, indent, depth=0):
    st=[]
    regs={}
    pad='    '*indent
    def push(x): st.append(x)
    def pop():
        return st.pop() if st else '<?>'
    for (off,op,name,arg) in recs:
        if op==0x96:
            for v in arg: push(lit(v))
        elif op==0x88:
            pass
        elif op in BIN:
            b=pop(); a=pop(); push('(%s %s %s)'%(a,BIN[op],b))
        elif op==0x12: push('!%s'%pop())
        elif op==0x4A: push('Number(%s)'%pop())
        elif op==0x4B: push('String(%s)'%pop())
        elif op==0x44: push('typeof %s'%pop())
        elif op==0x1C:
            v=pop(); push(v[1:-1] if v.startswith('"') and v.endswith('"') else 'eval(%s)'%v)
        elif op==0x1D:
            v=pop(); n=pop(); out.append(pad+'%s = %s;'%(n.strip('"'),v))
        elif op==0x4E:
            m=pop(); o=pop()
            if m.startswith('"') and m.endswith('"'): push('%s.%s'%(o,m[1:-1]))
            else: push('%s[%s]'%(o,m))
        elif op==0x4F:
            v=pop(); m=pop(); o=pop()
            mm = m[1:-1] if m.startswith('"') else '['+m+']'
            out.append(pad+('%s.%s = %s;'%(o,mm,v) if not mm.startswith('[') else '%s%s = %s;'%(o,mm,v)))
        elif op==0x3C:
            v=pop(); n=pop(); out.append(pad+'var %s = %s;'%(n.strip('"'),v))
        elif op==0x41:
            n=pop(); out.append(pad+'var %s;'%n.strip('"'))
        elif op==0x87:
            r=arg; regs[r]=st[-1] if st else '<?>'
            out.append(pad+'r%d = %s;'%(r, st[-1] if st else '<?>'))
        elif op==0x2D:
            # Fire-specific CallFunction: [args...][name][slotcount] ; slotcount = nargs+1
            n=pop(); fn=pop()
            try: k=int(float(n))-1
            except: k=0
            args=[pop() for _ in range(k)]
            push('%s(%s)'%(fn.strip('"'), ', '.join(args)))
        elif op==0x3D:
            fn=pop(); n=pop()
            try: k=int(float(n))
            except: k=0
            args=[pop() for _ in range(k)]
            push('%s(%s)'%(fn.strip('"'), ', '.join(args)))
        elif op==0x52:
            m=pop(); o=pop(); n=pop()
            try: k=int(float(n))
            except: k=0
            args=[pop() for _ in range(k)]
            mm = m[1:-1] if m.startswith('"') else '['+m+']'
            if mm=='' : push('%s(%s)'%(o,', '.join(args)))
            elif mm.startswith('['): push('%s%s(%s)'%(o,mm,', '.join(args)))
            else: push('%s.%s(%s)'%(o,mm,', '.join(args)))
        elif op==0x40:
            c=pop(); n=pop()
            try: k=int(float(n))
            except: k=0
            args=[pop() for _ in range(k)]
            push('new %s(%s)'%(c.strip('"'),', '.join(args)))
        elif op==0x53:
            m=pop(); o=pop(); n=pop()
            try: k=int(float(n))
            except: k=0
            args=[pop() for _ in range(k)]
            push('new %s.%s(%s)'%(o,m.strip('"'),', '.join(args)))
        elif op==0x42:
            n=pop()
            try: k=int(float(n))
            except: k=0
            args=[pop() for _ in range(k)]
            push('[%s]'%', '.join(args))
        elif op==0x43:
            n=pop()
            try: k=int(float(n))
            except: k=0
            args=[]
            for _ in range(k):
                v=pop(); key=pop(); args.append('%s: %s'%(key.strip('"'),v))
            push('{%s}'%', '.join(reversed(args)))
        elif op==0x3E:
            out.append(pad+'return %s;'%pop())
        elif op==0x17:
            v=pop()
            if v!='<?>': out.append(pad+'%s;'%v)
        elif op==0x4C:
            v=st[-1] if st else '<?>'; push(v)
        elif op==0x4D:
            if len(st)>=2: st[-1],st[-2]=st[-2],st[-1]
        elif op==0x50: push('(%s + 1)'%pop())
        elif op==0x51: push('(%s - 1)'%pop())
        elif op==0x69:
            b=pop(); a=pop(); out.append(pad+'%s extends %s;'%(a,b))
        elif op==0x2C:
            n=pop()
            try: k=int(float(n))
            except: k=0
            args=[pop() for _ in range(k)]
            o=pop()
            out.append(pad+'%s implements %s;'%(o,', '.join(args)))
        elif op==0x26: out.append(pad+'trace(%s);'%pop())
        elif op==0x2A: out.append(pad+'throw %s;'%pop())
        elif op==0x3A:
            m=pop(); o=pop(); out.append(pad+'delete %s.%s;'%(o,m.strip('"')))
        elif op==0x3B:
            out.append(pad+'delete %s;'%pop())
        elif op==0x9D:
            c=pop(); out.append(pad+'if (%s) goto +%d;  // -> %04X'%(c,arg,off+5+arg))
        elif op==0x99:
            out.append(pad+'goto +%d;  // -> %04X'%(arg,off+5+arg))
        elif op==0x83:
            out.append(pad+'getURL("%s", "%s");'%arg)
        elif op==0x9A:
            b=pop(); a=pop(); out.append(pad+'getURL2(%s, %s, flags=0x%02X);'%(a,b,arg))
        elif op in (0x9B,0x8E):
            f=arg
            ps = f.params if op==0x9B else [p[1] for p in f.params]
            hdr='function %s(%s) {'%(f.name, ', '.join(ps))
            if op==0x8E:
                regmap={}
                for idx,(r,n) in enumerate(f.params):
                    if r: regmap[r]=n
                hdr='function %s(%s) {   // fn2 regs=%d flags=0x%04X %s'%(
                    f.name, ', '.join('%s%s'%(n,'@r%d'%r if r else '') for r,n in f.params),
                    f.regs, f.flags, preload(f.flags))
            out.append(pad+hdr)
            sub=parse(d,f.start,f.end,pool)
            render(d,sub,pool,out,indent+1,depth+1)
            out.append(pad+'}')
            if f.name=='':
                push('<anonfn@%04X>'%f.start)
        elif op==0x55 or op==0x46:
            out.append(pad+'// enumerate %s'%pop())
        elif op==0x22:
            p=pop(); o=pop(); push('%s.prop[%s]'%(o,p))
        elif op==0x23:
            v=pop(); p=pop(); o=pop(); out.append(pad+'%s.prop[%s] = %s;'%(o,p,v))
        elif op==0x2B:
            o=pop(); c=pop(); push('%s(%s)'%(c,o))
        elif op==0x54:
            c=pop(); o=pop(); push('(%s instanceof %s)'%(o,c))
        elif op==0x8F:
            t=arg
            out.append(pad+'try {')
            render(d,parse(d,t.ts[0],t.ts[1],pool),pool,out,indent+1,depth+1)
            if t.cs[1]>t.cs[0]:
                out.append(pad+'} catch (%s) {'%t.cname)
                render(d,parse(d,t.cs[0],t.cs[1],pool),pool,out,indent+1,depth+1)
            if t.fs[1]>t.fs[0]:
                out.append(pad+'} finally {')
                render(d,parse(d,t.fs[0],t.fs[1],pool),pool,out,indent+1,depth+1)
            out.append(pad+'}')
        elif op==0x94:
            out.append(pad+'with (%s) {'%pop())
            render(d,parse(d,arg[0],arg[1],pool),pool,out,indent+1,depth+1)
            out.append(pad+'}')
        elif op==0x8C:
            out.append(pad+'gotoAndPlay_label("%s");'%arg)
        elif op==0x8B:
            out.append(pad+'setTarget("%s");'%arg)
        elif op==0x81:
            out.append(pad+'gotoAndPlay_frame(%r);'%(arg,))
        elif op==0x9F:
            v=pop(); out.append(pad+'gotoFrame2(%s, flags=0x%02X);'%(v,arg))
        elif op==0x07:
            out.append(pad+'stop();')
        elif op==0x06:
            out.append(pad+'play();')
        elif op==0x00:
            pass
        else:
            out.append(pad+'// %s (0x%02X) stack=%r'%(name,op,st[-3:]))
    if st:
        out.append(pad+'// leftover stack: %r'%(st[-5:],))

def preload(fl):
    m=[]
    for bit,nm in [(0,'preload_this'),(1,'no_this'),(2,'preload_args'),(3,'no_args'),
                   (4,'preload_super'),(5,'no_super'),(6,'preload_root'),(7,'preload_parent'),
                   (8,'preload_global')]:
        if fl & (1<<bit): m.append(nm)
    return ','.join(m)

def find_pools(d):
    hits=[]
    for i in range(len(d)-6):
        if d[i]!=0x88: continue
        L=u16(d,i+1)
        if L<4 or i+3+L>len(d): continue
        n=u16(d,i+3)
        if n==0 or n>5000: continue
        body=d[i+5:i+3+L]
        parts=body.split(b'\0')
        if len(parts)==n+1 and parts[-1]==b'':
            ok=True
            for q in parts[:-1]:
                if any(c<9 or (13<c<32) or c==127 for c in q): ok=False; break
                try: q.decode('utf-8')
                except Exception: ok=False; break
            if ok:
                hits.append(i)
    return hits

def main():
    path=sys.argv[1]
    d=open(path,'rb').read()
    pools=find_pools(d)
    out=[]
    for pi,off in enumerate(pools):
        L=u16(d,off+1)
        body=d[off+5:off+3+L]
        pool=[s.decode('utf-8','replace') for s in body.split(b'\0')[:-1]]
        # walk until End or invalid
        recs=parse(d,off,len(d),pool)
        end=recs[-1][0] if recs else off
        out.append('')
        out.append('// ======================================================================')
        out.append('// block %d  @0x%06X  (%d consts, ends 0x%06X)'%(pi,off,len(pool),end))
        out.append('// ======================================================================')
        render(d,recs,pool,out,0)
    print('\n'.join(out))

main()
