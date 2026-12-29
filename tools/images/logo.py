"""Writes the logo and the icons to docs/images."""
import math,numpy as np
from common import OUT
# the letters of "toolkit": x, y, path
g=[
    ('285', '94', 'M9 -55V-12C9 -3 14 0 23 0M0 -40H22'),
    ('327', '94', 'M0 -20A20 20 0 1 1 40 -20A20 20 0 1 1 0 -20Z'),
    ('386', '94', 'M0 -20A20 20 0 1 1 40 -20A20 20 0 1 1 0 -20Z'),
    ('445', '94', 'M0 -60V-12C0 -3 4 0 10 0'),
    ('474', '94', 'M0 0V-60M25 -40L1 -16M9.5 -24L27 0'),
    ('520', '94', 'M0 -40V0M0 -58V-57.9'),
    ('539', '94', 'M9 -55V-12C9 -3 14 0 23 0M0 -40H22'),
]
def seg(p,a,b): 
    a,b=np.array(a),np.array(b); t=np.clip(((p-a)@(b-a))/((b-a)@(b-a)),0,1); return np.hypot(*(p-(a+t[:,None]*(b-a))).T)
H=200; W2=25  # height, half stroke
arc=[(236+53*math.cos(a),78-0+53*math.sin(a)) for a in np.linspace(math.radians(188),math.radians(395),26)]
two=arc+[(190,175),(290,175)]
def inside(xs,y):
    p=np.stack([xs,np.full_like(xs,y)],1); k=(xs>=0)&(xs<=50)
    for a,b in(((44,116),(120,10)),((70,88),(122,190))): k|=seg(p,a,b)<W2-1
    t=np.zeros_like(k)
    for a,b in zip(two,two[1:]): t|=seg(p,a,b)<W2
    return k|t
def mix(a,b,t): a,b=[[int(c[i:i+2],16) for i in(1,3,5)] for c in(a,b)]; return '#%02x%02x%02x'%tuple(round(p+(q-p)*t) for p,q in zip(a,b))
ST=[(0,'#2457ff'),(.28,'#1f9bff'),(.5,'#2fe0ee'),(.571,'#ffb52e'),(.8,'#ff8420'),(1,'#ff4d17')]
def col(t):
    for (a,c),(b,e) in zip(ST,ST[1:]):
        if t<=b: return mix(c,e,(t-a)/(b-a))
def layers(n,amp=6.5):
    h=H/n; w=h*.8; out=[]
    for i in range(n):
        y=H-h*(i+.5); f=i/(n-1); A=amp*max(0,1-f/.62)**1.25; xs=np.arange(-10,340,.5); m=inside(xs,y); d=np.flatnonzero(np.diff(np.r_[0,m.astype(int),0])); sg=[]
        for a,b in zip(d[::2],d[1::2]):
            x0,x1=xs[a]+w/2,xs[b-1]-w/2
            if x1-x0<2: continue
            q=np.linspace(x0,x1,max(2,int((x1-x0)/6))) if A>.05 else np.array([x0,x1]); wy=lambda x:y+A*(math.sin(x/25+.4)+.2*math.sin(x/12+1))-A*.3
            sg.append([(x,wy(x)) for x in q])
        out.append((sg,col(f),w,y))
    return out
P=lambda q:'M'+'L'.join('%.1f %.1f'%p for p in q)
NZ='<g transform="scale(1.45)" stroke="{o}" stroke-width="2.6" stroke-linejoin="round" paint-order="stroke"><path d="M-4.5 0L-14 -13H14L4.5 0Z" fill="url(#ln)"/><rect x="-17" y="-22" width="34" height="9.5" rx="2" fill="url(#ln)"/><rect x="-10" y="-34" width="20" height="12" rx="2.5" fill="#aab8c8"/></g>'
DEF='<defs><linearGradient id="ln" x1="0" x2="1"><stop offset="0" stop-color="#ffd59a"/><stop offset=".5" stop-color="#e0a040"/><stop offset="1" stop-color="#a8661c"/></linearGradient><filter id="gl" x="-30%" y="-300%" width="160%" height="700%"><feGaussianBlur stdDeviation="7"/></filter></defs>'
def word(c):
    q=g[-7:]; X=[float(a) for a,_,_ in q]; k=.6; W=(X[-1]-X[0]+26)*k; gap=(306-W)/6
    return f'<g fill="none" stroke="{c}" stroke-width="9.5" stroke-linecap="round" stroke-linejoin="round">'+''.join(f'<path transform="translate({8+(x-X[0])*k+i*gap:.1f},264) scale({k})" d="{d}"/>' for i,(x,(_,_,d)) in enumerate(zip(X,q)))+'</g>'
def line(q,c,w,e='',x=''): return f'<path d="{P(q)}" fill="none" stroke="{c}" stroke-width="{w:.1f}" stroke-linecap="round" stroke-linejoin="round"{x}>{e}</path>'
def cut(L): # last layer: the 2 is only half done
    sg,c,w,y=L[-1]; q=sg[-1]; a,b=q[0][0],q[-1][0]; L[-1]=(sg[:-1]+[[q[0],(a+(b-a)*.62,y)]],c,w,y); return a+(b-a)*.62,y-w/2
def svg(b,vb,W): return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" width="{W}" role="img" aria-label="k2-toolkit">{DEF}{b}</svg>'
VB='-24 -66 364 354'
def still(n,tc,o,full=True,noz=True):
    L=layers(n); x,y=cut(L) if noz else (0,0); b=''
    for i,(sg,c,w,_) in enumerate(L):
        for q in sg: b+=(line(q,c,w,'',' filter="url(#gl)" opacity=".55"') if i==n-1 and noz else '')+line(q,c,w)
    return b+(f'<g transform="translate({x:.1f},{y:.1f})">{NZ.format(o=o)}</g>' if noz else '')+(word(tc) if full else '')
def anim(n,tc,o,T=9.5,t0=.3,per=.3):
    L=layers(n); cut(L); b='';pos=[(0,L[0][0][0][0])]
    an=lambda a,kv,tag='animate',x='':f'<{tag} attributeName="{a}"{x} dur="{T}s" repeatCount="indefinite" keyTimes="{";".join("%.5f"%(t/T) for t,_ in kv)}" values="{";".join(v if isinstance(v,str) else "%.1f"%v for _,v in kv)}"/>'
    for i,(sg,c,w,_) in enumerate(L):
        sg=[q[::-1] for q in sg[::-1]] if i%2 and i<n-1 else sg; ln=[sum(math.dist(p,r) for p,r in zip(q,q[1:])) for q in sg]; t=t0+i*per; tot=sum(ln)
        for q,l in zip(sg,ln):
            e=t+per*.86*l/tot; pos+=[(t,(q[0][0],q[0][1]-w/2)),(e,(q[-1][0],q[-1][1]-w/2))]
            b+=f'<g opacity="0">{an("opacity",[(0,"0"),(t,"0"),(t+.01,"1"),(T,"1")])}'+line(q,c,w,an('stroke-dashoffset',[(0,l),(t,l),(e,0.),(T,0.)]),f' stroke-dasharray="{l:.1f} 999"')+'</g>'; t=e+.01
    end=t0+n*per; f=lambda p:'%.1f,%.1f'%p; pos=[(a,f(p)) for a,p in [(0,pos[1][1])]+pos[1:]+[(T-.5,pos[-1][1]),(T,pos[1][1])]]
    b=f'<g>{an("opacity",[(0,"1"),(T-.9,"1"),(T-.5,"0"),(T,"0")])}{b}<g opacity="0">{an("opacity",[(0,"0"),(end,"0"),(end+.5,"1"),(T,"1")])}{word(tc)}</g></g>'
    return b+f'<g>{an("transform",pos,"animateTransform",chr(32)+"type="+chr(34)+"translate"+chr(34))}{NZ.format(o=o)}</g>'
# One logo for light and dark pages: a page can't tell reliably which one the reader sees.
TEXT,EDGE='#2f7bff','#0d1117'
open(OUT+'logo.svg','w',encoding='utf-8').write(svg(still(15,TEXT,EDGE),VB,334)); open(OUT+'logo-anim.svg','w',encoding='utf-8').write(svg(anim(15,TEXT,EDGE),VB,334))
open(OUT+'icon.svg','w',encoding='utf-8').write(svg(still(8,'','',False,False),'-6 -63 326 326',326))
# solid letters, same outline and colours as the logo, for 16 to 32 px
st=''.join(f'<stop offset="{o}" stop-color="{c}"/>' for o,c in((0,'#ff4d17'),(.46,'#ffb52e'),(.46,'#2fe0ee'),(1,'#2457ff')))
b=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 -62 324 324" width="324" height="324" role="img" aria-label="k2-toolkit"><defs><linearGradient id="k" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="200">{st}</linearGradient><clipPath id="c"><rect x="-4" width="324" height="200"/></clipPath></defs><g clip-path="url(#c)" fill="none" stroke="url(#k)" stroke-width="50"><path d="M25 0V200M44 116L126 0M66 82L130 206"/><path d="{P(two[:-1])}L290 175" stroke-linejoin="round"/></g></svg>'
open(OUT+'icon-small.svg','w',encoding='utf-8').write(b)
