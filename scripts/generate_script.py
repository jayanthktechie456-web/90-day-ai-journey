import json, os, re, sys, time
from pathlib import Path
import requests

MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
TOPIC = os.getenv("TOPIC", "").strip()
topics = json.loads(Path("config/topics.json").read_text(encoding="utf-8"))
day = int(os.getenv("GITHUB_RUN_NUMBER", "1"))
topic = TOPIC or topics[(day - 1) % len(topics)]

schema = {
 "type":"object","required":["topic_label","narration","slides"],
 "properties":{
  "topic_label":{"type":"string"},
  "narration":{"type":"string"},
  "slides":{"type":"array","minItems":4,"maxItems":4,"items":{
   "type":"object","required":["badge","heading","body","code"],
   "properties":{"badge":{"type":"string"},"heading":{"type":"string"},"body":{"type":"string"},"code":{"type":"string"}},
   "additionalProperties":False}}
 },
 "additionalProperties":False
}
badges=["01 / THE PROBLEM","02 / HOW IT WORKS","03 / CODE EXAMPLE","04 / TAKEAWAY"]
prompt=f"""Create a technically accurate, engaging 30-second YouTube Short for Indian junior software developers.
Topic: {topic}
Return JSON only matching the supplied schema.
Narration: 65-78 spoken words, exactly four paragraphs separated by a blank line.
P1: surprising hook + relatable problem. P2: clear explanation. P3: practical example. P4: takeaway + a natural reason to follow DSAIN60SECONDS.
Use simple spoken English, not textbook language. No greeting, intro, fake metrics, fluff or unsupported claims.
Slides: exactly four, in this order, badges exactly {badges}.
Each slide: heading 1-30 chars, body 1-85 chars. Slide 3 code is a short valid Java snippet (2-3 lines, <=100 chars); other code fields empty.
One concept only. Narration paragraph and slide at the same position must match.
Make the first sentence create curiosity. Avoid generic 'like and subscribe' phrasing; use 'Follow DSAIN60SECONDS for practical Java and system design in 60 seconds' or a concise natural variation.
"""
s=requests.Session()
last=""
for attempt in range(1,6):
 try:
  r=s.post("http://127.0.0.1:11434/api/generate",json={
   "model":MODEL,"prompt":prompt,"format":schema,"stream":False,
   "options":{"temperature":0.25,"top_p":0.85,"num_ctx":4096,"num_predict":1600}
  },timeout=360)
  r.raise_for_status()
  obj=json.loads(r.json()["response"])
  narration=obj["narration"].strip()
  paragraphs=[p.strip() for p in re.split(r"\n\s*\n",narration) if p.strip()]
  slides=obj["slides"]
  words=len(narration.split())
  errors=[]
  if not 65<=words<=78: errors.append(f"word count {words}, expected 65-78")
  if len(paragraphs)!=4: errors.append(f"paragraph count {len(paragraphs)}, expected 4")
  if len(slides)!=4: errors.append("must have exactly four slides")
  if len(slides)==4:
   for i,sl in enumerate(slides):
    if sl.get("badge")!=badges[i]: errors.append(f"wrong badge at slide {i+1}")
    if not 1<=len(sl.get("heading",""))<=30: errors.append(f"bad heading length at slide {i+1}")
    if not 1<=len(sl.get("body",""))<=85: errors.append(f"bad body length at slide {i+1}")
    if i==2 and not sl.get("code","").strip(): errors.append("slide 3 needs Java code")
    if i!=2 and sl.get("code","").strip(): errors.append("only slide 3 can contain code")
  if not errors:
   obj["narration"]="\n\n".join(paragraphs)
   obj["paragraphs"]=paragraphs
   obj["selected_topic"]=topic
   Path("output/script-data.json").write_text(json.dumps(obj,indent=2),encoding="utf-8")
   Path("output/script.txt").write_text(obj["narration"]+"\n",encoding="utf-8")
   print(f"Validated {words} words across four paragraphs for: {topic}")
   sys.exit(0)
  last="; ".join(errors)
  print(f"Attempt {attempt} validation failed: {last}")
  prompt += f"\nPrevious output failed: {last}. Regenerate the entire JSON, correcting every issue."
 except Exception as e:
  last=str(e); print(f"Attempt {attempt} failed: {last}")
  prompt += "\nRegenerate valid JSON only. Check all constraints carefully."
 time.sleep(attempt)
raise SystemExit(f"Qwen could not create a valid script after five attempts: {last}")
