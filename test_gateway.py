from fastapi.testclient import TestClient
import gateway

gateway.SKILL_ID = "amzn1.ask.skill.test"
c = TestClient(gateway.app)

def env(req, app_id=gateway.SKILL_ID):
    return {"version": "1.0", "session": {"new": True, "sessionId": "s", "application": {"applicationId": app_id}, "user": {"userId": "u"}},
            "context": {"System": {"application": {"applicationId": app_id}, "user": {"userId": "u"}, "device": {"deviceId": "d"}}},
            "request": {"requestId": "r", "timestamp": "2026-12-20T10:00:00Z", "locale": "en-US", **req}}

def intent(name, q=None):
    slots = {"query": {"name": "query", "value": q}} if q else {}
    return env({"type": "IntentRequest", "intent": {"name": name, "slots": slots}})

# 1-2: rejected when skill id is wrong, or when Amazon's signature is missing (verification ON)
gateway.NOVERIFY = False
assert c.post("/alexa", json=intent("AMAZON.StopIntent")).status_code == 400
bad = env({"type": "LaunchRequest"}, app_id="amzn1.ask.skill.someone-else")
gateway.NOVERIFY = True
assert c.post("/alexa", json=bad).status_code == 400
gateway.NOVERIFY = False
assert c.post("/alexa", json=env({"type": "LaunchRequest"})).status_code == 400  # right id, no signature
assert c.get("/").status_code == 404 and c.post("/ask").status_code == 404      # nothing else exposed

# 3-6: behaviour (signature check skipped, this is test-only)
gateway.NOVERIFY = True
r = c.post("/alexa", json=env({"type": "LaunchRequest"})).json()
assert "what do you need" in r["response"]["outputSpeech"]["text"].lower() and not r["response"]["shouldEndSession"]
r = c.post("/alexa", json=intent("AMAZON.StopIntent")).json()
assert r["response"]["shouldEndSession"] is True
assert c.post("/alexa", json=env({"type": "SessionEndedRequest", "reason": "USER_INITIATED"})).status_code == 200
r = c.post("/alexa", json=intent("WhatIntent", "is two plus two")).json()
print("what is two plus two ->", r["response"]["outputSpeech"]["text"])
assert "4" in r["response"]["outputSpeech"]["text"] or "four" in r["response"]["outputSpeech"]["text"].lower()
r = c.post("/alexa", json=intent("AskIntent", "check the GPU")).json()
print("check the GPU ->", r["response"]["outputSpeech"]["text"])
print("ALL PASSED")
r = c.post("/alexa", json=intent("TimeIntent")).json()
print("TimeIntent ->", r["response"]["outputSpeech"]["text"])
assert any(ch.isdigit() for ch in r["response"]["outputSpeech"]["text"])
print("FIXED INTENT OK")
assert gateway.clean("how home level is") == "how homelab is" and gateway.clean("how is the home lab doing") == "how is the homelab doing"
assert gateway.clean("check the g p u") == "check the GPU" and gateway.clean("what time is it") == "what time is it"
print("CLEAN OK")

# action intents (SearchQuery-free): restart asks first, then YesIntent confirms nothing risky is run by this test
def slotted(name, **slots):
    s = {k: {"name": k, "value": v} for k, v in slots.items()}
    return env({"type": "IntentRequest", "intent": {"name": name, "slots": s}})
r = c.post("/alexa", json=slotted("RestartIntent", container="diun")).json()["response"]["outputSpeech"]["text"]
print("restart ->", r); assert "diun" in r and "sure" in r.lower()
r = c.post("/alexa", json=intent("AMAZON.NoIntent")).json()["response"]["outputSpeech"]["text"]
print("no ->", r); assert "cancel" in r.lower()
r = c.post("/alexa", json=slotted("OpenAppIntent", app="notepad")).json()["response"]["outputSpeech"]["text"]
print("open ->", r); assert "notepad" in r.lower()
r = c.post("/alexa", json=intent("SleepIntent")).json()["response"]["outputSpeech"]["text"]
print("sleep ->", r); assert "sure" in r.lower()
r = c.post("/alexa", json=intent("AMAZON.NoIntent")).json()["response"]["outputSpeech"]["text"]
print("no ->", r)
print("ACTION INTENTS OK")

for n, expect in (("BriefingIntent", "homelab"), ("PlayPauseIntent", ""), ("PlayPauseIntent", "")):
    r = c.post("/alexa", json=intent(n)).json()["response"]["outputSpeech"]["text"]
    print(n, "->", r); assert expect.lower() in r.lower()
r = c.post("/alexa", json=slotted("OpenAppIntent", app="notepad")).json()["response"]["outputSpeech"]["text"]
import time; time.sleep(4)
r = c.post("/alexa", json=slotted("CloseAppIntent", app="notepad")).json()["response"]["outputSpeech"]["text"]
print("close ->", r)
print("NEW INTENTS OK")

for name, app, want in (("OpenAppIntent","notepad","open"), ("MaximizeIntent","notepad","maximiz"), ("MinimizeIntent","notepad","minimiz"), ("SwitchIntent","notepad","switch"), ("CloseAppIntent","notepad","clos")):
    r = c.post("/alexa", json=slotted(name, app=app)).json()["response"]["outputSpeech"]["text"]
    print(name, "->", r); assert want in r.lower(); time.sleep(3)
print("WINDOW INTENTS OK")
