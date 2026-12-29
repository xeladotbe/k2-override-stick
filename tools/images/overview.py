"""Writes docs/images/overview.svg. Run logo.py first, the last scene shows the logo."""
import re
from common import *
D1,DL=4.6,3.4; TOT=5*D1+DL; TOP=float(cour[-1]); W,H=860,400; CX,CY0=600,196; MUT='#9fb0c3'; GR='#86efac'
def mix(a,b,t):
    a,b=[[int(c[i:i+2],16) for i in(1,3,5)] for c in(a,b)]; return '#%02x%02x%02x'%tuple(round(p+(q-p)*min(max(t,0),1)) for p,q in zip(a,b))
def ak(attr,kv,disc=False,tag='animate',extra=''):
    kv=sorted(kv,key=lambda q:q[0]); kv=([(0,kv[0][1])] if kv[0][0]>0 else [])+kv+([(TOT,kv[-1][1])] if kv[-1][0]<TOT else [])
    return f'<{tag} attributeName="{attr}"{extra} dur="{r(TOT)}s" repeatCount="indefinite"{" calcMode=%sdiscrete%s"%(chr(34),chr(34)) if disc else ""} keyTimes="{";".join("%.5g"%(t/TOT) for t,_ in kv)}" values="{";".join(str(v) for _,v in kv)}"/>'
def show(a,b,inner,f=.25,op=1): return f'<g opacity="0">{ak("opacity",[(a,0),(a+f,op),(b-f,op),(b,0)])}{inner}</g>'
def text(x,y,t,size,fill,w=400,anchor='start',mono=False): 
    ff="font-family=\"ui-monospace,'Cascadia Mono',Consolas,Menlo,monospace\"" if mono else F
    return f'<text x="{r(x)}" y="{r(y)}" {ff} font-size="{size}" font-weight="{w}" fill="{fill}" text-anchor="{anchor}" xml:space="preserve">{t}</text>'
def pr(x,y,h=0,cy=CY0): return CX+(x-y)*88, cy+(x+y)*44-h
s2=lambda q:r(q[0])+','+r(q[1])
G=np.linspace(-1,1,9)
def bed(fill='#2b3a4d',dome=None,h=62,col=None):
    b=[]
    if dome is None: b.append(f'<polygon points="{" ".join(s2(pr(*c)) for c in((-1,-1),(1,-1),(1,1),(-1,1)))}" fill="{fill}">{col or ""}</polygon>'); return ''.join(b)
    for i,j in sorted(((i,j) for i in range(8) for j in range(8)),key=sum):
        q=[(i,j),(i+1,j),(i+1,j+1),(i,j+1)]; f=lambda m:' '.join(s2(pr(G[p],G[w],m*h*pat[w,p])) for p,w in q); k=(i+j)%2*.1
        b.append(f'<polygon points="{f(0)}" fill="{mix("#27364a","#3a4c63",k*2)}">{ak("points",[(t,f(m)) for t,m in dome])}{ak("fill",[(t,mix(mix("#27364a","#3a4c63",k*2),mix("#a3502a","#b86137",k*4),m)) for t,m in dome])}</polygon>')
    return ''.join(b)
def grid(col=CY,op=.6,rng=(0,8),h=0,sw=1.1,wrap=''):
    a,z=rng; b=[]
    for i in range(a,z+1):
        for ax in(0,1):
            b.append('M'+'L'.join(s2(pr(*((G[c],G[i]) if ax==0 else(G[i],G[c])),h*(pat[i,c] if ax==0 else pat[c,i]))) for c in range(a,z+1)))
    return f'<path d="{"".join(b)}" fill="none" stroke="{col}" stroke-width="{sw}" opacity="{op}" stroke-linejoin="round">{wrap}</path>'
NZ='<path d="M-3 0L-13 -17H13L3 0Z" fill="url(#br)" stroke="#0f1722"/><rect x="-15" y="-27" width="30" height="10" rx="1.5" fill="url(#br)" stroke="#0f1722"/><rect x="-10" y="-46" width="20" height="19" rx="2" fill="#aab6c4" stroke="#0f1722"/>'
def nozzle(kv): return f'<g transform="translate({s2(kv[0][1])})">{ak("transform",[(t,s2(p)) for t,p in kv],tag="animateTransform",extra=chr(32)+"type="+chr(34)+"translate"+chr(34))}{NZ}</g>'
def pop(t,inner,x,y,end): return f'<g opacity="0">{ak("opacity",[(t,0),(t+.12,1),(end,1)])}<g transform="translate({r(x)},{r(y)})">{inner}</g></g>'
def pill(x,y,t,fill,fg='#0f1722',w=None): w=w or 18+7.6*len(t); return f'<rect x="{r(x)}" y="{y}" width="{r(w)}" height="26" rx="13" fill="{fill}"/>'+text(x+w/2,y+17.5,t,13,fg,600,'middle')
o=[]
o.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t s"><title id="t">What k2-toolkit does</title><desc id="s">Five short scenes: a Z-offset for every material and plate, a heat soak with its own length for every material and plate, a mesh cache that is checked at 9 points, a mesh only around small prints, and settings that are changed and saved from the console.</desc><defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#16202e"/><stop offset="1" stop-color="{BG}"/></linearGradient><linearGradient id="br" x1="0" x2="1"><stop offset="0" stop-color="#ffd08f"/><stop offset=".5" stop-color="{OR}"/><stop offset="1" stop-color="#b9561a"/></linearGradient></defs><rect width="{W}" height="{H}" rx="14" fill="url(#bg)"/>')
SC=[('Z-offset','for every material and plate',['Set it once, every print','uses the right one.']),
    ('Heat soak','for every material and plate',['The print waits as long as','this material needs.']),
    ('Mesh cache','checked before it is used',['9 points tell if the saved','mesh still fits.','No full mesh every time.']),
    ('Small prints','can start sooner',['Only the area around the part','is measured, without a soak.']),
    ('Settings','from the console',['Change them without editing','files, keep them with','one command.'])]
def head(i):
    a,b,l=SC[i]; return text(48,128,a,34,FG,700)+text(48,156,b,17,OR,600)+''.join(text(48,192+22*n,q,15,MUT) for n,q in enumerate(l))
# 1 Z-offset
t=0*D1; e=t+D1; v=head(0); ST=[('PLA','High Temp Plate','0.015','#4a90d9','#2b3a4d',10),('PETG','High Temp Plate','0.020','#f2a65a','#2b3a4d',20),('ABS','Textured PEI Plate','0.050','#c9c9d2','#5a4a2a',42)]
seg=1.45; ts=[t+seg*i for i in range(3)]
v+=bed(ST[0][4],col=ak('fill',[(ts[0],ST[0][4]),(ts[2]-.1,ST[0][4]),(ts[2]+.25,ST[2][4]),(e,ST[2][4])]))+grid(op=.3)
px,py=pr(0,0); kv=[(ts[0],(px,py-60))]
for i in range(3): kv+=[(ts[i]+.35,(px,py-ST[i][5]))]+([(ts[i+1]-.1,(px,py-ST[i][5]))] if i<2 else [(e,(px,py-ST[i][5]))])
v+=nozzle(kv)
for i,(m,p,z,c,_,g) in enumerate(ST):
    a,b=ts[i],(ts[i+1] if i<2 else e+.3)
    v+=show(a,b,pill(CX-116,48,m,c)+pill(CX-116+18+7.6*len(m)+8,48,p,'#d5dde7')+f'<path d="M{px+26} {r(py)}h26M{px+26} {r(py-g)}h26M{px+39} {r(py)}V{r(py-g)}" stroke="{GR}" stroke-width="2"/>'+text(px+62,py-g/2+8,z+' mm',24,GR,700),.14)
v+=text(CX,CY0+106,'example values',11.5,'#74869a',400,'middle'); o.append(show(t,e,v))
# 2 heat soak
t=1*D1; e=t+D1; q=[(t+.2+2.7*i/6,1-math.exp(-3.2*i/6)) for i in range(7)]; z=q[-1][1]; q=[(a,m/z) for a,m in q]+[(e+.1,1)]
v=head(1)+bed(dome=[(t,0)]+q); R=25; cx,cy=770,70; per=2*math.pi*R
v+=f'<circle cx="{cx}" cy="{cy}" r="{R}" fill="none" stroke="#fff" stroke-opacity=".13" stroke-width="6"/><circle cx="{cx}" cy="{cy}" r="{R}" fill="none" stroke="{OR}" stroke-width="6" stroke-linecap="round" stroke-dasharray="{r(per)}" stroke-dashoffset="{r(per)}" transform="rotate(-90 {cx} {cy})">{ak("stroke-dashoffset",[(t+.2,r(per)),(t+2.9,0),(e,0)])}</circle>'
v+=show(t,t+2.95,f'<path d="M{cx-5} {cy-8}v16M{cx+5} {cy-8}v16" stroke="{FG}" stroke-width="4" stroke-linecap="round"/>'+text(cx-38,cy+5,'print paused',13,MUT,400,'end'),.12)+show(t+2.95,e+.3,f'<path d="M{cx-6} {cy-9}L{cx+10} {cy}L{cx-6} {cy+9}Z" fill="{GR}"/>'+text(cx-38,cy+5,'warm, starting',13,GR,600,'end'),.12)
for i,(m,p,mn,c) in enumerate((('PLA','High Temp Plate',15,'#4a90d9'),('PETG','High Temp Plate',25,'#f2a65a'),('ABS','Textured PEI Plate',35,'#c9c9d2'))):
    yy=238+i*33; bw=290*mn/35; te=t+.2+2.7*mn/35
    v+=text(48,yy+10,m,13,c,700)+text(90,yy+10,p,12.5,MUT)+text(338,yy+10,f'{mn} min',13,FG,600,'end')+show(te,e+.3,text(346,yy+10,'✓',13,GR,700),.12)
    v+=f'<rect x="48" y="{yy+16}" width="{r(bw)}" height="5" rx="2.5" fill="#fff" fill-opacity=".13"/><rect x="48" y="{yy+16}" width="0" height="5" rx="2.5" fill="{c}">{ak("width",[(t+.2,0),(te,r(bw)),(e+.3,r(bw))])}</rect>'
a=pr(-.5,.1,62*P(-.5,.1)); b=pr(.5,.1,62*P(.5,.1)); v+=nozzle([(t,(a[0],a[1]-48)),(t+2.95,(a[0],a[1]-48)),(t+3.3,a),(e+.1,b)]); o.append(show(t,e,v))
# 3 cache
t=2*D1; e=t+D1; h=40; v=head(2)+bed('#3a3038')
v+=grid('#7d8fa5',.75,h=h,wrap=ak('stroke',[(t+3.2,'#7d8fa5'),(t+3.45,CY),(e,CY)])+ak('stroke-width',[(t+3.2,1.1),(t+3.45,1.9),(e,1.9)]))
idx=[(4,4),(1,1),(4,1),(7,1),(7,4),(7,7),(4,7),(1,7),(1,4)]; kv=[]
for n,(i,j) in enumerate(idx):
    p=pr(G[i],G[j],h*pat[j,i]); a=t+.35+n*.3; kv+=[(a-.13,(p[0],p[1]-16)),(a,p),(a+.05,p),(a+.15,(p[0],p[1]-16))]; v+=pop(a,f'<circle r="5" fill="{GR}" stroke="#0f1722" stroke-width="1.5"/>',p[0],p[1],e+.2)
p=pr(1,-1); kv+=[(t+3.3,(p[0]-14,p[1]-62)),(e,(p[0]-14,p[1]-62))]; v+=nozzle(kv)
v+=show(t,t+3.15,text(CX,CY0+110,'saved mesh, checking 9 points',13.5,MUT,400,'middle'),.12)+show(t+3.15,e+.3,text(CX,CY0+110,'✓ still fits, loaded',15,GR,700,'middle'),.12); o.append(show(t,e,v))
# 4 small print
t=3*D1; e=t+D1; v=head(3)+bed()+grid('#7d8fa5',.28); lo,hi=3,6; pts=[(i,j) for j in range(lo,hi+1) for i in(range(lo,hi+1) if j%2 else range(hi,lo-1,-1))]; kv=[]
v+=f'<g opacity="0">{ak("opacity",[(t+2.35,0),(t+2.55,1),(e,1)])}{grid(CY,1,(lo,hi),sw=2)}</g>'
for n,(i,j) in enumerate(pts):
    p=pr(G[i],G[j]); a=t+.4+n*.12; kv+=[(a-.05,(p[0],p[1]-9)),(a,p),(a+.03,p)]; v+=pop(a,f'<circle r="3.6" fill="{CY}"/>',p[0],p[1],e+.2)
q0,q1=G[lo]+.1,G[hi]-.1; ht=lambda m:46*m
def box(m,k):
    A,B,C,E=[pr(*c) for c in((q0,q0),(q1,q0),(q1,q1),(q0,q1))]; u=lambda p:(p[0],p[1]-ht(m)); F_={'l':[E,C,u(C),u(E)],'r':[C,B,u(B),u(C)],'t':[u(A),u(B),u(C),u(E)]}[k]; return ' '.join(map(s2,F_))
v+=f'<g opacity="0">{ak("opacity",[(t+2.75,0),(t+2.8,1),(e,1)])}'+''.join(f'<polygon points="{box(0,k)}" fill="{c}">{ak("points",[(t+2.8,box(.03,k)),(e-.25,box(1,k)),(e,box(1,k))])}</polygon>' for k,c in(('l','#c8661f'),('r','#e67a30'),('t','#ffa25f')))+'</g>'
mid=(q0+q1)/2; n=18; kv+=[(t+2.6,(pr(mid,mid)[0],pr(mid,mid)[1]-30))]+[(t+2.8+(D1-3.05)*i/n,(pr(mid+.2*math.cos(i*2.1),mid+.2*math.sin(i*2.1))[0],pr(mid+.2*math.cos(i*2.1),mid+.2*math.sin(i*2.1))[1]-ht(i/n))) for i in range(n+1)]; v+=nozzle(kv)
v+=text(CX,CY0+110,'16 points instead of 81',13.5,MUT,400,'middle'); o.append(show(t,e,v))
# 5 settings
t=4*D1; e=t+D1; x,y,w,hh=372,58,440,122; v=head(4)
v+=f'<rect x="{x}" y="{y}" width="{w}" height="{hh}" rx="10" fill="#0a0f16" stroke="#2b3a4d"/><circle cx="{x+18}" cy="{y+16}" r="4.500" fill="#ff5f57"/><circle cx="{x+33}" cy="{y+16}" r="4.500" fill="#febc2e"/><circle cx="{x+48}" cy="{y+16}" r="4.500" fill="#28c840"/>'.replace('.500','.5')
def typed(txt,yy,a,b,idn): 
    n=len(txt); fw=8.45; return f'<clipPath id="{idn}"><rect x="{x+38}" y="{yy-16}" width="0" height="22">{ak("width",[(a+(b-a)*i/n,r(fw*i+(3 if i==n else 0))) for i in range(n+1)],True)}</rect></clipPath>'+text(x+20,yy,'&gt;',14,OR,700,mono=True)+f'<g clip-path="url(#{idn})"><text x="{x+38}" y="{yy}" font-family="ui-monospace,\'Cascadia Mono\',Consolas,Menlo,monospace" font-size="14" fill="{FG}" textLength="{r(fw*n)}">{txt}</text></g>'
v+=typed('K2_SET Z_OFFSET=0.0175 MATERIAL=PETG',y+58,t+.3,t+1.8,'c1')+pop(t+2.05,typed('K2_SAVE',y+92,t+2.2,t+2.6,'c2'),0,0,e+.2)
fy=212; v+=pop(t+2.9,f'<rect width="{w}" height="108" rx="10" fill="#1b2737" stroke="#2b3a4d"/>'+text(20,26,'00_user_config.cfg',12.5,MUT,600)+text(20,56,'[k2_settings PETG]',14,CY,400,mono=True)+text(20,80,'z_offset: 0.0175',14,FG,400,mono=True)+text(w-20,56,'✓ on the printer',13.5,GR,600,'end')+text(w-20,80,'✓ on the USB stick',13.5,GR,600,'end'),x,fy,e+.2); o.append(show(t,e,v))
# logo
t=5*D1; lg=re.sub(r'^<svg[^>]*>|</svg>$','',open(OUT+'logo-dark.svg',encoding='utf-8').read()); k=.76
o.append(show(t,TOT,f'<g transform="translate({r(W/2-158*k)},58) scale({k})">{lg}</g>'+text(W/2,300,'Klipper add-ons for the Creality K2 series',17,MUT,400,'middle')+text(W/2,325,'Tuned to your K2.',14.5,OR,600,'middle'),.35))
# progress
n=5; gw=10; sw=(W-96-gw*(n-1))/n
for i in range(n):
    xx=48+i*(sw+gw); o.append(f'<rect x="{r(xx)}" y="368" width="{r(sw)}" height="4" rx="2" fill="#fff" fill-opacity=".12"/><rect x="{r(xx)}" y="368" width="0" height="4" rx="2" fill="{OR}">{ak("width",[(i*D1,0),((i+1)*D1,r(sw)),(TOT-.3,r(sw)),(TOT,0)])}</rect>'+text(xx,358,SC[i][0],11.5,'#74869a')+show(i*D1,(i+1)*D1,text(xx,358,SC[i][0],11.5,FG,600),.15))
o.append('</svg>'); s=''.join(o); open(OUT+'overview.svg','w',encoding='utf-8').write(s)
