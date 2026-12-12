import asyncio, json, os, subprocess
from pathlib import Path
import edge_tts

async def main():
    data=json.loads(Path("output/script-data.json").read_text(encoding="utf-8"))
    voice=os.getenv("TTS_VOICE","en-IN-PrabhatNeural")
    audio=Path("output/voice.mp3")
    communicate=edge_tts.Communicate(data["narration"],voice,rate="+4%")
    events=[]
    with audio.open("wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"]=="audio": f.write(chunk["data"])
            elif chunk["type"]=="WordBoundary":
                st=chunk["offset"]/10_000_000
                du=chunk["duration"]/10_000_000
                events.append({"text":chunk["text"].strip(),"start":st,"end":st+max(du,.07)})
    if not audio.exists() or audio.stat().st_size<1000: raise SystemExit("TTS audio is empty.")
    duration=float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(audio)],text=True).strip())
    if not events:
        tokens=data["narration"].split(); step=duration/len(tokens)
        events=[{"text":w,"start":i*step,"end":(i+1)*step} for i,w in enumerate(tokens)]
    def ass_time(t):
        cs=max(0,round(t*100))
        return f"{cs//360000}:{(cs%360000)//6000:02d}:{(cs%6000)//100:02d}.{cs%100:02d}"
    def esc(s): return s.replace("\\","\\\\").replace("{","\\{").replace("}","\\}")
    groups=[]; buf=[]; chars=0
    for e in events:
        if buf and (len(buf)>=4 or chars+len(e["text"])+1>30):
            groups.append(buf); buf=[]; chars=0
        buf.append(e); chars+=len(e["text"])+1
    if buf: groups.append(buf)
    header="""[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,38,&H00FFFFFF,&H0000D7FF,&H00101828,&H90000000,-1,0,0,0,100,100,1,0,1,4,2,2,50,50,205,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines=[]
    for i,g in enumerate(groups):
        end=g[-1]["end"]+.12
        if i+1<len(groups): end=min(end,groups[i+1][0]["start"])
        else: end=min(duration,end)
        if end>g[0]["start"]:
            lines.append(f"Dialogue: 0,{ass_time(g[0]['start'])},{ass_time(end)},Default,,0,0,0,,{esc(' '.join(x['text'] for x in g))}")
    Path("output/captions.ass").write_text(header+"\n".join(lines)+"\n",encoding="utf-8")
    counts=[len(p.split()) for p in data["paragraphs"]]
    bounds=[0.0]; cum=0
    for count in counts[:-1]:
        cum+=count
        idx=min(len(events)-1,round(cum/max(sum(counts),1)*len(events)))
        bounds.append(events[idx]["start"])
    bounds.append(duration)
    for i in range(1,len(bounds)-1): bounds[i]=max(bounds[i],bounds[i-1]+.4)
    bounds[-1]=duration
    data["scene_bounds"]=bounds
    Path("output/script-data.json").write_text(json.dumps(data,indent=2),encoding="utf-8")
    Path("output/timing.json").write_text(json.dumps({"duration":duration,"scene_bounds":bounds},indent=2),encoding="utf-8")
    print(f"Voice={voice}; audio={duration:.2f}s; captions={len(lines)}")
asyncio.run(main())
