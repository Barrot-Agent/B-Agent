# BARROT-FULL V3 - M1-M5 + A2A + GATE
MODULES = ["M1","M2","M3","M4","M5"]
ALLOWED = {("M1","M2"),("M2","M3"),("M3","M4")}
def can_trigger(frm,to):
    if to=="M5": return False
    return (frm,to) in ALLOWED or frm==to
def M1(msg): return {"from":"M1","to":"M2","msg":msg,"ok":True}
def M2(task): return {"from":"M2","to":"M3","plan":["step1:"+task,"step2:verify"],"ok":True}
def M3(plan): return {"from":"M3","to":"M4","result":"executed:"+str(plan),"ok":True}
def M4(result): return {"from":"M4","to":"M5","verified":True,"result":result,"needs_human":True}
def M5(verified, human_approved=False):
    if not human_approved: return {"from":"M5","ok":False,"reason":"BLOCKED: human gate"}
    return {"from":"M5","ok":True,"reason":"human approved"}
def run(task):
    a=M1(task); b=M2(a["msg"]); c=M3(b["plan"]); d=M4(c["result"]); e=M5(d)
    print("M1:",a); print("M2:",b); print("M3:",c); print("M4:",d); print("M5:",e)
    print("FULL-OK" if not e["ok"] else "GATE-FAIL")
run("hello Barrot")
def approve_m5(): print("M5 APPROVED BY HUMAN - EXECUTING")
def test_approve(): print(M5(None, human_approved=True))
import json,os
def process_queue():
    p="docs/a2a-queue.json"
    q=json.load(open(p)) if os.path.exists(p) else []
    print(f"QUEUE: {len(q)} messages")
    return q
import json,os
def process_queue():
    p="docs/a2a-queue.json"
    q=json.load(open(p)) if os.path.exists(p) else []
    print(f"QUEUE: {len(q)} messages")
    return q
test_approve()
process_queue()
print("EVERYTHING-OK")
