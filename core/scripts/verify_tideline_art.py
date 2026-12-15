"""Rebuild the two Tideline textures in memory and check their full and compact encodings."""

import argparse
import hashlib
import io
import math
from pathlib import Path
from random import Random

import cv2
import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree


def lagoon():
    r=np.random.default_rng(712123)
    W,H=2048,1440
    y,x=np.mgrid[:H,:W].astype('f')
    def rand(a=0,b=1):
        return r.uniform(a,b)
    def noise(size,aspect=.74):
        a=r.normal(size=(int(H/size/aspect)+2,int(W/size)+2)).astype('f')
        return cv2.resize(a,(W,H),interpolation=cv2.INTER_CUBIC)
    def clamp(a): return np.clip(a,0,1)
    def smooth(a):
        a=clamp(a)
        return a*a*(3-2*a)
    def shade(color,opacity):
        nonlocal img
        img+=((np.array(color,'f')-img)*clamp(opacity)[...,None])
    def caustics(scale):
        size=scale*.75
        points=np.mgrid[-4:H/size+5,-4:W/scale+5].astype('f').reshape(2,-1).T
        tree=cKDTree(points+r.uniform(-.52,.52,points.shape))
        warpedX=x/scale+.22*noise(scale*1.2)+.065*noise(scale*.44)+.015*noise(scale*.2)+.01*noise(scale*.09)
        warpedY=y/size+.18*noise(scale*1.2)+.05*noise(scale*.5)+.018*noise(scale*.22)+.006*noise(scale*.09)
        d=tree.query(np.stack([warpedY,warpedX],axis=-1),k=3,workers=4)[0].astype('f')
        return np.exp(-np.maximum((d[:,:,1]-d[:,:,0]+.16*d[:,:,2]-.075),0)*13)
    # A shallow lagoon, a shelf of limestone under the water and deeper central channel.
    v= .62 + .21*np.cos(x/380+y/420) - .39*y/H + .105*noise(312)+.055*noise(145)+.023*noise(40)
    v+= .3*np.exp(-((x-1710)/520)**2-((y-705)/800)**2)
    colors=[[10,68,104],[12,106,135],[12,143,164],[35,178,185],[79,206,199],[156,227,206],[233,246,210]]
    img=np.stack([np.interp(v,np.linspace(-.17,1.22,7),c) for c in zip(*colors)],axis=2).astype('f')
    # Inset patches of rock with sunlit angular faces.
    reef=np.zeros_like(v)
    for i in range(88):
        cx,cy=rand(-80,W+80),rand(-80,H+80)
        for j in range(r.integers(4,17)):
            xx,yy=rand(-140,140)+cx,rand(-90,90)+cy
            radius=rand(9,76)
            def poly(p,color):
                cv2.fillPoly(reef,[np.int32(p)],color)
            points=[(xx+np.cos(t)*rand(.63,1)*radius,yy+np.sin(t)*rand(.54,.82)*radius) for t in np.arange(0,6.27,np.pi/4)]
            poly([(u+radius*.24,v+radius*.29) for u,v in points],rand(-1,-.76))
            poly(points,rand(-.5,.4))
            poly([*points[3:7],(xx+radius*.3,yy-radius*.18)],rand(.3,1.2))
            poly([points[7],points[0],points[1],(xx,yy)],rand(-.62,.1))
    shift=noise(25,.35)*4+noise(7,.48)*1.65
    reef=cv2.remap(reef,x+shift,y+shift*.64,cv2.INTER_LINEAR)
    reef=cv2.GaussianBlur(reef,(11,11),2.55)
    shade([9,53,80],-reef*.4)
    shade([195,253,212],reef*clamp(.09+v*.34))
    n=noise(89,.36)
    for i in [137,65]:
        caustic=caustics(i)*clamp(.25+v*.68+n*.21)
        shade([202,255,229],caustic*.31)
    # Groups of hand-painted broken, long speculars on the surface.
    light=noise(300,.85)*.14+np.exp(-((x+y*.23-525)/400)**2)*.64
    strokes=noise(55,.225)*.65+noise(19,.33)*.28+noise(8,.5)*.08
    shade([12,93,120],smooth((-strokes-.59)*4)*.13)
    shade([187,248,238],smooth((strokes-.26)*1.25)*.16)
    shade([250,254,243],smooth((strokes-.93)*3)*(.07+light*.36))
    foam=noise(27,.20)*.74+noise(14,.27)*.27+noise(5,.34)*.16
    shade([249,254,245],smooth((foam-1.44+light*.36)*9)*(.19+light*.91))
    shade([255,247,202],np.exp(-((x-383)/561)**2-((y-34)/600)**2)*.35)
    img+=r.normal(size=v.shape).astype('f')[...,None]*1.34
    return Image.fromarray(np.uint8(np.clip(img,0,255)))


def pier():
    random = Random(644)
    rng=np.random.default_rng(870)
    rnd=random.uniform
    size=384
    n=size
    atlas=Image.new('RGB',(size*4,size*3))
    y,x=np.mgrid[:n,:n]
    def noise(a,b=1):
        return cv2.resize(rng.normal(size=(round(b*n/a),round(n/a))).astype('f'),(n,n),interpolation=cv2.INTER_CUBIC)
    def tint(a,t,amount):
        return a+(np.array(t)-a)*np.clip(amount,0,1)[...,None]
    def rivet(x,y,R):
        for r,color,d in [(R+2,'#fff2d0',2),(R,'#463e3a',0),(R*.73,'#c7b69e',-1),(R*.53,'#827971',1)]:
            draw.ellipse([x-r,y-r+d,x+r,y+r+d],color)
        if R>5:draw.line([x-R*.37,y+R*.27,x+R*.37,y-R*.27],'#3b3c3f',3)
    def vent(x,y,w,h):
        draw.rounded_rectangle((x,y,x+w,y+h),6,'#484846','#fff3d7',3)
        for i in range(x+5,x+w-6,10):
            draw.rectangle([i,y+3,i+4,y+h-3],'#918e82')
            draw.line([i,y+3,i,y+h-4],'#c1b695',2)
    def hatch(y0,h,x0=15,x1=369):
        draw.rectangle([x0,y0,x1,y0+h],'#40424a')
        for i in range(x0,x1-15,h*2):
            draw.polygon([i,y0+h,i+h,y0+h,i+2*h,y0,i+h,y0],'#ffc23f')
    def bevel(x0,y0,x1,y1,thick=5,bright='#fff7de',dark='#63584c'):
        draw.line([(x0,y1),(x0,y0),(x1,y0)],bright,thick)
        draw.line([(x0,y1),(x1,y1),(x1,y0)],dark,thick)
    def bracket(x,y,sx,sy):
        pts=[(x,y),(x+sx*56,y),(x+sx*56,y+sy*12),(x+sx*12,y+sy*56),(x,y+sy*56)]
        draw.polygon([(u+3,v+4) for u,v in pts],'#654534')
        draw.polygon(pts,'#857970')
        draw.line(pts,'#ebdfbd',3)
        rivet(x+sx*16,y+sy*16,8)
    for i in range(12):
        wood=i in range(4,8)
        img=Image.new('RGB',(n,n),'#5c574c' if wood else '#56575a')
        draw=ImageDraw.Draw(img)
        if wood:
            for j in range(4):
                xs=96*j
                color=random.choice(['#d5985d','#e6a968','#edb879','#dca363','#efa960','#d49455'])
                draw.rounded_rectangle([xs+4,2,xs+94,379],7,color)
                bevel(xs+5,10,xs+92,375,4,'#ffda94','#8f5539')
                a,b=rnd(xs+19,xs+73),rnd(50,330)
                for k in range(64):
                    xx=rnd(xs+12,xs+87)
                    d=rnd(.4,2.5)
                    h=rnd(20,340)
                    yy=rnd(-100,380)
                    pts=[]
                    for yy2 in range(max(9,int(yy)),min(374,int(yy+h)),6):
                        curve=math.sin(yy2/120)*d + (xx-a)*.42*math.exp(-((b-yy2)/48)**2-((a-xx)/17)**2)
                        pts.append((xx+curve,yy2))
                    if len(pts)>2:draw.line(pts,random.choice(['#e3a360','#cb8950','#f4c080','#fcd08e']),1)
                if j%2:draw.ellipse([a-5,b-18,a+5,b+18],None,'#a16941',2)
                for yy in [21,360]:rivet(xs+48,yy,5)
            for a,b in [(1,1),(1,-1),(-1,1),(-1,-1)]:bracket(6 if a>0 else 377,6 if b>0 else 377,a,b)
            if i==6:
                for j in [87,110]:
                    draw.line((0,j,384,j),'#fff2cb',13)
            if i==7:
                for k in [0,1]:draw.line((132,212-k*37,192,172-k*37,252,212-k*37),'#f9dfab',13)
        else:
            theme=['#d9d6c8','#e1dfcf','#d9d7cd','#d3d5c9','#8b9da2','#86a2ac','#b4bdba','#949ea2']
            draw.rounded_rectangle([3,3,380,380],12,theme[i if i<4 else i-4])
            bevel(6,6,376,375,6,'#fff7d8','#82837f')
            if i<=3:
                # Folded corners, retaining pins and expansion joints in the walkway
                for sx,sy in [(1,1),(1,-1),(-1,1),(-1,-1)]:
                    xx,yy=([16,369][sx<0],[16,369][sy<0])
                    draw.line([(xx,yy+27*sy),(xx,yy),(xx+sx*27,yy)],'#a4a398',3)
                    rivet(xx+sx*11,yy+sy*11,5)
                if i==2:vent(137,7,108,20)
                if i==1:
                    for _ in range(3):
                        a,b=rnd(15,369),rnd(20,362)
                        for j in range(2):
                            draw.line((a,b,a+10,b+3,a+35+j*6,b-18),'#c0baad',3)
                if i==3:
                    hatch(5,15,47,336)
                    hatch(364,15,47,336)
            else:
                for p in [24,358]:
                    for q in [24,358]:rivet(p,q,9)
                if i<10:
                    for u in range(2):
                        a=45+150*u
                        draw.rectangle([a,8,a+141,373],'#d6ceb4')
                        draw.rounded_rectangle([a+6,20,a+134,362],12,'#777975')
                        bevel(a+9,21,a+130,361,6,'#5b5d5c','#f0eed9')
                        for j in range(4):draw.rectangle([a+18+28*j,39,a+29+28*j,343],'#9d9e96')
                    hatch(15,25,39,330)
                    hatch(337,25,39,330)
                else:
                    for a in [0,90,180,270]:
                        draw.arc((40,40,344,344),a+6,a+84,'#59666e',14)
                        draw.arc((61,61,323,323),a+24,a+66,'#f5eed7',9)
                    for j in [23,342]:vent(135,j,113,21)
        arr=np.asarray(img,dtype=float)
        # Salt staining, surface grain, weathered paint and cuts catching light.
        arr+=((5 if wood else 4)*noise(68)+4*noise(21)+2*noise(6)+3*noise(2)+noise(1)*4)[...,None]
        if wood:arr+= (4*noise(27,8)+7*noise(93,20))[...,None]
        dirt=noise(24)+.5*noise(5)+.25*noise(1)
        arr=tint(arr,[118,85,54],(dirt-1.2)*.18)
        scratches=np.zeros((n,n),np.float32)
        for j in range(155):
            a,b=int(rnd(0,n)),int(rnd(0,n))
            cv2.line(scratches,(a,b),(a+int(rnd(0,27)),b-int(rnd(1,44))),rnd(-25,22),random.choice([1,2]))
        arr+=scratches[...,None]
        arr+=((245-x-y)*.039)[...,None]
        tile=Image.fromarray(np.uint8(np.clip(arr,0,255)))
        atlas.paste(tile,((i%4)*n,(i//4)*n))
    return atlas


def encode(image, quality):
    stream = io.BytesIO()
    image.save(stream, format="WEBP", quality=quality, method=6)
    return stream.getvalue()


def verify(path, expected):
    matches = path.read_bytes() == expected
    print("OK" if matches else "DIFFERENT", path.name, hashlib.sha256(expected).hexdigest())
    return matches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path, help="Game assets directory")
    parser.add_argument("--compact", type=Path, help="Optional component texture directory")
    args = parser.parse_args()
    ok = True
    for build, quality, size in [(lagoon, 90, (960, 675)), (pier, 91, (768, 576))]:
        name = build.__name__ + ".webp"
        full = encode(build(), quality)
        ok &= verify(args.assets / name, full)
        if args.compact:
            # Component versions are downsampled from the published WebP.
            with Image.open(io.BytesIO(full)) as image:
                small = image.resize(size, Image.Resampling.LANCZOS)
            ok &= verify(args.compact / ("tideline-" + name), encode(small, 78))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
