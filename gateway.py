"""Tiny public-facing gateway: the ONLY thing exposed to the internet (via Tailscale Funnel).
Serves /alexa and nothing else. Rejects any request that is not signed by Amazon for our skill."""
import asyncio, os, re
import httpx
from ask_sdk_core.serialize import DefaultSerializer
from ask_sdk_model import RequestEnvelope
from ask_sdk_webservice_support.verifier import RequestVerifier, TimestampVerifier
from fastapi import FastAPI, Request, Response

HERE = os.path.dirname(os.path.abspath(__file__))
ID_FILE = os.path.join(HERE, "alexa_skill_id.txt")
SKILL_ID = open(ID_FILE).read().strip() if os.path.exists(ID_FILE) else ""  # empty = reject everything
NOVERIFY = os.environ.get("PIXI_GATEWAY_TEST_NOVERIFY") == "1"  # tests only, never set on the live task
REPLY_TIMEOUT = 6.5  # Alexa gives up after ~8 s
# Intents with a carrier word: Alexa drops that word from the slot, so we put it back in front of the query.
PREFIX = {"AskIntent": "", "WhatIntent": "what ", "WhatsIntent": "what is ", "HowIntent": "how ", "WhoIntent": "who ",
          "WhyIntent": "why ", "CanIntent": "can ", "IsIntent": "is ", "DoIntent": "do "}

# Fixed phrases Alexa matches reliably; each maps to a canonical question for the brain.
FIXED = {"TimeIntent": "what time is it", "HomelabIntent": "how is the homelab doing", "GpuIntent": "how is the GPU doing",
         "LockIntent": "lock the PC", "SleepIntent": "put the PC to sleep", "MuteIntent": "set the volume to 0",
         "BriefingIntent": "give me my daily briefing", "PlayPauseIntent": "play or pause the media", "NextTrackIntent": "skip to the next track",
         "PreviousTrackIntent": "go to the previous track",
         "MinimizeWindowIntent": "minimize the window", "MaximizeWindowIntent": "maximize the window", "ShowDesktopIntent": "show the desktop"}
ACTION_VERBS = ("restart", "reboot", "open", "launch", "start", "lock", "sleep", "set", "put", "mute", "close", "play", "pause", "skip", "resume", "go", "give", "minimize", "maximize", "restore", "switch", "show", "search")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
ser = DefaultSerializer()


def slot_value(slot):
    """Prefer the id Alexa resolved from our custom word list (so 'pie hole' becomes 'pihole'); else what it heard."""
    if slot is None:
        return None
    try:
        r = slot.resolutions.resolutions_per_authority[0]
        if "ER_SUCCESS_MATCH" in str(r.status.code):
            return r.values[0].value.id
    except Exception:
        pass
    return slot.value


def speak(text, end=False):
    r = {"outputSpeech": {"type": "PlainText", "text": text}, "shouldEndSession": end}
    return {"version": "1.0", "response": r}


# Speech recognition mangles our jargon: fix the usual mishearings.
FIXES = [(re.compile(r"\bhome\s*(?:lab|level|love|lap|lib)s?\b", re.I), "homelab"),
         (re.compile(r"\bg\.?\s?p\.?\s?u\b|\bgee\s*pee\s*you\b|\bjeepee\s?you\b", re.I), "GPU")]


def clean(text):
    for pat, rep in FIXES:
        text = pat.sub(rep, text)
    return text


def canonical(text):
    # shortcut: keyword routing for short requests only; garbled word order ("how homelab is") otherwise makes the model skip the tool
    low = text.lower()
    if low.split() and low.split()[0] in ACTION_VERBS:
        return text  # real commands go through untouched
    if len(low.split()) <= 6:
        if "homelab" in low:
            return FIXED["HomelabIntent"]
        if "gpu" in low:
            return FIXED["GpuIntent"]
        if re.search(r"\btime\b", low):
            return FIXED["TimeIntent"]
    return text


async def ask_brain(text):
    text = canonical(clean(text))
    try:
        async with httpx.AsyncClient(timeout=REPLY_TIMEOUT) as c:
            r = await c.post("http://127.0.0.1:8000/think", content=text.encode())
            r.raise_for_status()
            return r.json()["reply"] or "I have nothing to say to that."
    except httpx.TimeoutException:
        return "That is taking a while. Ask me again in a moment."
    except Exception:
        return "Sorry, I can't reach my brain right now."


@app.post("/alexa")
async def alexa(request: Request):
    raw = (await request.body()).decode("utf-8", "ignore")
    try:
        env = ser.deserialize(raw, RequestEnvelope)
        app_id = env.context.system.application.application_id
        if not SKILL_ID or app_id != SKILL_ID:
            raise ValueError("wrong skill")
        if not NOVERIFY:
            await asyncio.to_thread(RequestVerifier().verify, dict(request.headers), raw, env)
            TimestampVerifier().verify(dict(request.headers), raw, env)
    except Exception as e:
        print(f"alexa rejected: {type(e).__name__}: {e}", flush=True)  # reason goes to our log only, the caller gets none
        return Response("bad request", status_code=400)
    req = env.request
    kind = req.object_type
    print(f"alexa {kind} {getattr(getattr(req, 'intent', None), 'name', '')}", flush=True)
    if kind == "LaunchRequest":
        return speak("Pixi here. What do you need?")
    if kind == "IntentRequest":
        name = req.intent.name
        if name in ("AMAZON.StopIntent", "AMAZON.CancelIntent"):
            return speak("Okay, bye.", end=True)
        if name == "AMAZON.HelpIntent":
            return speak("Ask me about the homelab, the GPU, the time, or anything else.")
        if name in ("AMAZON.YesIntent", "AMAZON.NoIntent"):  # answers to "are you sure?"
            return speak(await ask_brain("yes" if name == "AMAZON.YesIntent" else "no"))
        if name in ("RestartIntent", "OpenAppIntent", "CloseAppIntent", "MinimizeIntent", "MaximizeIntent", "RestoreIntent", "SwitchIntent", "GoogleIntent", "YouTubeIntent", "SpotifyIntent", "VolumeIntent"):
            slots = req.intent.slots or {}
            key = {"RestartIntent": "container", "OpenAppIntent": "app", "CloseAppIntent": "app", "MinimizeIntent": "app", "MaximizeIntent": "app", "RestoreIntent": "app", "SwitchIntent": "app", "GoogleIntent": "app", "YouTubeIntent": "app", "SpotifyIntent": "app", "VolumeIntent": "level"}[name]
            value = slot_value(slots.get(key))
            if not value:
                return speak("Say that again?")
            template = {"RestartIntent": "restart the {} container", "OpenAppIntent": "open {}", "CloseAppIntent": "close {}", "MinimizeIntent": "minimize {}", "MaximizeIntent": "maximize {}", "RestoreIntent": "restore {}", "SwitchIntent": "switch to {}", "GoogleIntent": "search google for {}", "YouTubeIntent": "search youtube for {}", "SpotifyIntent": "search spotify for {}", "VolumeIntent": "set the volume to {}"}[name]
            return speak(await ask_brain(template.format(value)))
        if name in FIXED:
            return speak(await ask_brain(FIXED[name]))
        if name in PREFIX:
            slot = (req.intent.slots or {}).get("query")
            query = (slot.value if slot else None) or ""
            if not query:
                return speak("Say that again?")
            return speak(await ask_brain(PREFIX[name] + query))
        return speak("Sorry, I did not catch that. Try asking it as a question.")
    return Response(status_code=200)  # SessionEndedRequest etc: no response allowed
