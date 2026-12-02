# BARROT-A2A-WORKER - GPT <-> Barrot-Agent bridge
# V3-OK | main: b251f30d
# Rule: M1 cannot trigger M5. Worker only routes, never executes M5 alone.
import json, os, time
QUEUE = "docs/a2a-queue.json"
def load():
    return json.load(open(QUEUE)) if os.path.exists(QUEUE) else []
def save(q): json.dump(q, open(QUEUE,"w"), indent=2)
def send(frm, to, mission, msg):
    q = load()
    q.append({"from":frm,"to":to,"mission":mission,"msg":msg,"ts":time.time(),"status":"queued"})
    save(q)
    return f"A2A-OK: {frm} -> {to} [{mission}] queued"
print(send("GPT","Barrot-Agent","M1","A2A handshake - V3 live"))
print(f"QUEUE: {len(load())} message(s)")
