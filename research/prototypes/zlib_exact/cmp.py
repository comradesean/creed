import hashlib;from deflate import compress
n=bad=0
for x in open("go.txt"):
    f,l,h=x.split(); n+=1
    if hashlib.sha1(compress(open("in/"+f,"rb").read(),int(l))).hexdigest()!=h: bad+=1; print("DIFF",f,l)
print(n,"compared",bad,"different")
