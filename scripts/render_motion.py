import json, math, os, subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W,H,FPS=720,1280,15
PREFIX=Path("output")
data=json.loads((PREFIX/"script-data.json").read_text(encoding="utf-8"))
timing=json.loads((PREFIX/"timing.json").read_text(encoding="utf-8"))
slides=data["slides"]; bounds=timing["scene_bounds"]; duration=timing["duration"]
frames=int(math.ceil(duration*FPS))
fontdir="/usr/share/fonts/truetype/dejavu"
def font(name,size): return ImageFont.truetype(f"{fontdir}/{name}",size)
FB=font("DejaVuSans-Bold.ttf",28); FH=font("DejaVuSans-Bold.ttf",57)
FBODY=font("DejaVuSans.ttf",29); FCODE=font("DejaVuSansMono.ttf",22); FSMALL=font("DejaVuSans-Bold.ttf",18)
def wrap(draw,text,f,maxw):
    words=text.split(); lines=[]; line=""
    for word in words:
        test=(line+" "+word).strip()
        if draw.textbbox((0,0),test,font=f)[2]<=maxw: line=test
        else:
            if line: lines.append(line)
            line=word
    if line: lines.append(line)
    return lines
def ease(x): return 1-(1-max(0,min(1,x)))**3
def render_frame(t,idx):
    scene=next((i for i in range(4) if bounds[i]<=t<bounds[i+1]),3)
    start,end=bounds[scene],bounds[scene+1]
    p=max(0,min(1,(t-start)/max(.1,end-start)))
    slide=slides[scene]
    im=Image.new("RGB",(W,H),(8,13,26)); d=ImageDraw.Draw(im)
    # Animated ambient grid and drifting light orbs.
    shift=int((t*22)%80)
    for x in range(-80+shift,W,80): d.line((x,0,x,H),fill=(15,29,49),width=1)
    for y in range(-80+shift,H,80): d.line((0,y,W,y),fill=(15,29,49),width=1)
    for j in range(5):
        x=int((j*173+(t*24*(j+1)))%(W+100))-50
        y=int(150+j*220+math.sin(t*.8+j)*35)
        d.ellipse((x-60,y-60,x+60,y+60),fill=(10,25,44))
    d.text((48,54),"DSAIN60SECONDS",font=FB,fill=(245,249,255))
    d.text((50,101),data["topic_label"].upper()[:38],font=FSMALL,fill=(65,195,255))
    # Progress line.
    d.rounded_rectangle((50,145,W-50,153),radius=4,fill=(30,47,70))
    d.rounded_rectangle((50,145,50+(W-100)*(t/max(duration,.1)),153),radius=4,fill=(38,190,255))
    # Scene title enters upward.
    yoff=int((1-ease(p/.28))*55)
    badge=slide["badge"]
    d.rounded_rectangle((48,230+yoff,330,274+yoff),radius=18,fill=(13,53,78),outline=(34,170,230),width=1)
    d.text((65,239+yoff),badge,font=FSMALL,fill=(104,218,255))
    y=330+yoff
    for line in wrap(d,slide["heading"],FH,620)[:3]:
        d.text((48,y),line,font=FH,fill=(250,252,255),stroke_width=0); y+=68
    y+=26
    for line in wrap(d,slide["body"],FBODY,610)[:5]:
        d.text((52,y),line,font=FBODY,fill=(194,211,229)); y+=43
    code=slide.get("code","").strip()
    if code:
        cy=max(y+34,760)
        d.rounded_rectangle((42,cy,W-42,min(H-285,cy+220)),radius=22,fill=(8,15,27),outline=(39,160,213),width=2)
        d.text((68,cy+18),"JAVA EXAMPLE",font=FSMALL,fill=(80,203,255))
        for k,line in enumerate(code.splitlines()[:4]):
            d.text((68,cy+58+k*37),line[:46],font=FCODE,fill=(157,225,255))
    # Bottom chapter marker and swipe-free CTA on final scene.
    labels=["PROBLEM","EXPLANATION","CODE","TAKEAWAY"]
    d.text((50,H-145),f"{scene+1:02d}  /  04     {labels[scene]}",font=FSMALL,fill=(117,145,177))
    if scene==3 and p>.52:
        alpha=ease((p-.52)/.25)
        d.rounded_rectangle((45,H-105,W-45,H-45),radius=20,fill=(12,51,76))
        d.text((70,H-88),"FOLLOW FOR PRACTICAL TECH IN 60 SECONDS",font=FSMALL,fill=(220,247,255))
    return im

raw=PREFIX/"frames"; raw.mkdir(exist_ok=True)
for i in range(frames):
    t=i/FPS
    scene=next((j for j in range(4) if bounds[j]<=t<bounds[j+1]),3)
    # Scene transition: short dark crossfade-like wipe via a moving panel.
    frame=render_frame(t,scene)
    local=(t-bounds[scene])/max(.1,bounds[scene+1]-bounds[scene])
    if local<.10 and scene>0:
        # A dark vertical wipe reveals the next scene from left to right.
        reveal=int(W*ease(local/.10))
        mask=Image.new("L",(W,H),0)
        md=ImageDraw.Draw(mask)
        md.rectangle((0,0,reveal,H),fill=255)
        overlay=Image.new("RGB",(W,H),(7,15,28))
        frame=Image.composite(frame,overlay,mask)
    frame.save(raw/f"{i:05d}.jpg",quality=88,optimize=True)
    if i%75==0: print(f"Rendered frame {i}/{frames}")
print(f"Rendered {frames} animated frames at {FPS} fps.")
