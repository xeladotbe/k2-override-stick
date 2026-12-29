"""Writes docs/images/dynamic-bed-mesh.svg."""
from common import *
S=15.; HOLD,FADE,BACK=.80,.90,.94        # printing until HOLD, picture stands until FADE, then the start again
SC=54/0.137; TOP=float(cour[-1]); KT4=f'0;{HOLD};{FADE};{BACK};1'
def proj(cx,cy,x,y,h): return cx+(x-y)*94, cy+(x+y)*47-h*SC
def mix(a,b,t):
    a,b=[[int(c[i:i+2],16) for i in(1,3,5)] for c in(a,b)]; return '#%02x%02x%02x'%tuple(round(p+(q-p)*min(max(t,0),1)) for p,q in zip(a,b))
A='<animate attributeName="%s" dur="'+r(S)+'s" repeatCount="indefinite" keyTimes="%s" values="%s"%s/>'
def an(attr,a,b): return A%(attr,KT4,';'.join([a,b,b,a,a]),'')
LAY='#f4f1ea'; RND=np.random.RandomState(7)
LINES,XE,YE=26,.88,.86; ys=np.linspace(-YE,YE,LINES)
def pt(cx,cy,x,y,m,dz=0): return ','.join(map(r,proj(cx,cy,x,y,m*TOP*P(x,y)+dz/SC)))
W,H=860,446; o=[]
o.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t s"><title id="t">Dynamic bed mesh</title><desc id="s">Two printers print a first layer over the whole bed while they warm up. On the left the mesh stays as it was measured, the nozzle gets too close and the layer gets ripples and tears. On the right the mesh moves along and the layer stays closed.</desc>')
o.append(f'<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#16202e"/><stop offset="1" stop-color="{BG}"/></linearGradient><linearGradient id="br" x1="0" x2="1"><stop offset="0" stop-color="#ffd08f"/><stop offset=".5" stop-color="{OR}"/><stop offset="1" stop-color="#b9561a"/></linearGradient><radialGradient id="hot"><stop offset="0" stop-color="#ff3b3b"/><stop offset="1" stop-color="#ff3b3b" stop-opacity="0"/></radialGradient><radialGradient id="ok"><stop offset="0" stop-color="#7dffb0" stop-opacity=".8"/><stop offset="1" stop-color="#7dffb0" stop-opacity="0"/></radialGradient></defs>')
o.append(f'<rect width="{W}" height="{H}" rx="14" fill="url(#bg)"/><path d="M430 70V352" stroke="#fff" stroke-opacity=".08"/>')
G=np.linspace(-1,1,9)
def panel(cx,follow):
    cy=222; b=[]
    for i,j in sorted(((i,j) for i in range(8) for j in range(8)),key=sum):
        q=[(i,j),(i+1,j),(i+1,j+1),(i,j+1)]; v=[' '.join(pt(cx,cy,G[p],G[w],m) for p,w in q) for m in(0,1)]; sh=(i+j)%2*.12
        c0,c1=mix('#27364a','#314257',sh*4),mix('#5b3a33','#684238',sh*4)
        b.append(f'<polygon points="{v[0]}" fill="{c0}">{an("points",*v)}{an("fill",c0,c1)}</polygon>')
    lay=[]; hw=YE/(LINES-1); M=10 if follow else 34; e=np.linspace(-XE,XE,M+1)
    def bad(x,y):                                  # how far the bed is above the old mesh when the line is printed, 0..1
        n=(y+YE)/(2*YE)*(LINES-1); return 0 if follow else min(max(((n+.5)/LINES*P(x,y)-.15)/.5,0),1)
    ph=lambda x,y:12.5*x+8.5*y+1.1*math.sin(3.1*y+1)+.7*math.sin(4.3*x)
    wv=lambda x,y:math.sin(ph(x,y))
    hole=lambda x,y:.5+.25*(math.sin(7.3*x+1.7*math.sin(5*y))+math.sin(8.9*y+2.1*math.sin(4*x)+1))
    for n,y in enumerate(ys):
        t0,t1=HOLD*n/LINES,HOLD*(n+1)/LINES; fw=n%2==0
        for k in range(M):
            xa,xb=e[k],e[k+1]; xm=(xa+xb)/2; at=t0+(t1-t0)*((k if fw else M-1-k)+.5)/M; q=bad(xm,y)
            if not follow and q*hole(xm,y)>.53: continue             # torn off
            z=lambda x,yy:1+2.6*bad(x,yy)*wv(x,yy)
            C=[(xa,y-hw),(xb,y-hw),(xb,y+hw),(xa,y+hw)]; v=['M'+'L'.join(pt(cx,cy,x,yy,m,z(x,yy)) for x,yy in C)+'Z' for m in(0,1)]
            base=mix('#efe9dc','#dfd8c9',n%2); g0=math.cos(ph(xm,y))*q  # slope of the ripple: light and shade
            c=mix(base,'#ffffff',g0*.9) if g0>0 else mix(base,'#6e6153',-g0*.8)
            lay.append(f'<path d="{v[0]}" fill="{c}" stroke="{c}" stroke-width=".5" opacity="0">{an("d",*v)}'+A%('opacity',f'0;{at:.4g};{BACK};1','0;1;0;0',' calcMode="discrete"')+'</path>')
    b.append('<g fill="none" stroke-linejoin="round">'+''.join(lay)+A%('opacity',f'0;{FADE};{BACK};1','1;1;0;0','')+'</g>')
    for ax in(0,1):
        for a in range(9):
            L=[(c,a) if ax==0 else (a,c) for c in range(9)]; f=lambda m:' '.join(pt(cx,cy,G[p],G[w],m if follow else 0,1.5) for p,w in L)
            b.append(f'<polyline points="{f(0)}" fill="none" stroke="{CY}" stroke-width="{1.8 if a in(0,8) else 1}" stroke-opacity="{.95 if a in(0,8) else .38}" stroke-linejoin="round">'+(an('points',f(0),f(1)) if follow else '')+'</polyline>')
    K=6; tk=[];pos=[];gl=[]
    for n,y in enumerate(ys):
        for k in range(K+1):
            f=k/K; x=(-XE+2*XE*f)*(1 if n%2==0 else -1); t=HOLD*(n+(.04+.92*f))/LINES; p=t/HOLD
            bad=min(max((p*P(x,y)-.16)/.55,0),1); X,Y=map(float,pt(cx,cy,x,y,p,1 if follow else 1-4*bad).split(',')); tk.append(t); pos.append((X,Y)); gl.append(.5 if follow else bad)
    X,Y=pos[-1]; tk=[0]+tk+[FADE,BACK,1]; s0=pos[0]; pos=[s0]+pos+[(X,Y-34),(s0[0],s0[1]-34),s0]; gl=[gl[0]]+gl+[0,0,0]
    kt=';'.join('%.4g'%q for q in tk)
    b.append(f'<g transform="translate({r(s0[0])},{r(s0[1])})"><animateTransform attributeName="transform" type="translate" dur="{r(S)}s" repeatCount="indefinite" keyTimes="{kt}" values="{";".join(r(a)+","+r(c) for a,c in pos)}"/>'
      f'<circle r="{12 if follow else 20}" fill="url(#{"ok" if follow else "hot"})" opacity="{gl[0]:.2g}">'+A%('opacity',kt,';'.join('%.2g'%q for q in gl),'')+'</circle>'
      '<path d="M-3 0L-13 -17H13L3 0Z" fill="url(#br)" stroke="#0f1722" stroke-width="1"/><rect x="-15" y="-27" width="30" height="10" rx="1.5" fill="url(#br)" stroke="#0f1722" stroke-width="1"/><rect x="-10" y="-46" width="20" height="19" rx="2" fill="#aab6c4" stroke="#0f1722" stroke-width="1"/></g>')
    return ''.join(b)
o+= [panel(215,False),panel(645,True)]
def text(x,y,t,size,fill,w=400,inner='',extra=''): return f'<text x="{x}" y="{y}" {F} font-size="{size}" font-weight="{w}" fill="{fill}" text-anchor="middle"{extra}>{t}{inner}</text>'
o+=[text(215,38,'Fixed mesh',20,FG,600),text(645,38,'Dynamic bed mesh',20,CY,600),text(215,60,'measured once, but the printer keeps warming up',13.5,'#9fb0c3'),text(645,60,'the mesh moves along while the printer warms up',13.5,'#9fb0c3')]
fade=A%('opacity',f'0;.7;.78;{FADE};{BACK};1','0;0;1;1;0;0','')
o+=[text(215,352,'nozzle too close: ripples, torn spots',14,'#ff8f86',600,fade,' opacity="0"'),text(645,352,'even, closed first layer',14,'#86efac',600,fade,' opacity="0"')]
o.append(f'<rect x="130" y="384" width="600" height="5" rx="2.5" fill="#fff" fill-opacity=".12"/><rect x="130" y="384" width="0" height="5" rx="2.5" fill="{OR}">{an("width","0","600")}</rect>')
o.append(text(430,374,'First layer at 50 °C, cold start',12.5,'#9fb0c3')); L=12
for i in range(L):
    a=HOLD*i/(L-1); e=BACK if i==L-1 else HOLD*(i+1)/(L-1); m=END*i/(L-1)
    k,v=(f'0;{a:.4g};{e:.4g};1','0;1;0;0') if i else (f'0;{e:.4g};{BACK};1','1;0;1;1')
    o.append(text(430,412,f'{m:.0f} min: middle +{rise(m):.2f} mm',14.5,FG,600,A%('opacity',k,v,' calcMode="discrete"'),f' opacity="{int(i==0)}"'))
o.append(text(430,432,'Illustration. Movement measured between nozzle and bed on a K2 Plus, smoothed, height strongly exaggerated',10.5,'#74869a')); o.append('</svg>')
open(OUT+'dynamic-bed-mesh.svg','w',encoding='utf-8').write(''.join(o))
