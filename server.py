import urllib.parse
import contextvars
import numpy as np
import platform, socket, json, threading, asyncio, datetime, subprocess, io, tempfile, wave, os, re, time, urllib.parse
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response
from faster_whisper import WhisperModel
import soundfile as sf
from kokoro_onnx import Kokoro

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.environ.get("PIXI_MODEL", "qwen3:8b")
SYSTEM = ("You are Pixi, a witty, concise voice assistant. Replies are spoken aloud: "
          "1-3 short sentences, no markdown, no lists, no emojis. Use the tools for questions about "
          "the homelab server, the PC's GPU, or the time; summarize their output in plain speech. "
          "Live facts change: ALWAYS call the tool again for every such question and never reuse a time or number from an earlier reply. "
          "You can also control playback, open and close apps, move windows around, search Google, YouTube or Spotify (you cannot see the results, so never guess them; you have no news, scores or prices), give a daily briefing, lock the PC, set its volume, and (after the user confirms) sleep the PC or restart a homelab container. "
          "To make a PowerPoint slide use make_slide, never open_app; give it a body only if the user said what the body should be. For any other job on the PC that no tool covers, including changing files or folders, call run_task with ONE PowerShell command. Never answer that you cannot do something on the PC, and never ask for permission yourself: for run_task, sleep_pc, empty_recycle_bin and restart_container just call the tool, and the system asks the user to say yes before anything happens. A question about how to do something is only a question: answer it. You can also mute or unmute the PC, switch dark mode, empty the recycle bin, and use pc_health for this PC's name, IP address, Windows version, running programs, CPU, memory and disk, and save or read short notes. Only say an action is done if the tool result says so; if it says NOT DONE YET, ask the user to say yes to confirm and wait.")


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    return ((r.stdout or "") + (r.stderr or "")).strip()[:1500]


# Read-only tools with fixed commands. The model never chooses a command, only which tool.
SSH_HOST = os.environ.get("PIXI_SSH_HOST", "homelab")  # ssh alias of an always-on Linux box running Docker
TOOL_IMPL = {
    "homelab_status": ("Uptime, disk, memory and running Docker containers on the homelab server",
        lambda: _run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", SSH_HOST,
                      "uptime -p; df -h / | tail -1; free -h | sed -n 2p; docker ps --format '{{.Names}}: {{.Status}}'"])),
    "gpu_status": ("Load, memory and temperature of this PC's GPU",
        lambda: _run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                      "--format=csv,noheader"])),
    "current_time": ("Current local date and time",
        lambda: datetime.datetime.now().strftime("%A %d %B %Y, %I:%M %p")),
}
def _media(action):
    """Press the keyboard's media key; Windows sends it to whatever is playing."""
    import ctypes
    key = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1}[action]
    ctypes.windll.user32.keybd_event(key, 0, 1, 0)
    ctypes.windll.user32.keybd_event(key, 0, 3, 0)
    return {"play_pause": "Toggled play and pause.", "next": "Skipped to the next track.", "previous": "Went to the previous track."}[action]


def _window(action, name=""):
    return _run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "window.ps1"), "-Verb", str(action), "-Name", str(name)[:80]])


SEARCH_URLS = {"google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query=",
               "spotify": "spotify:search:"}


def _search(query, site="google"):
    """Open a search on the PC. The site is picked from a fixed list and the words are URL-encoded, so speech can't become a command."""
    site = str(site).lower()
    os.startfile(SEARCH_URLS[site] + urllib.parse.quote(str(query)[:200], safe=""))
    return f"Searched {site} for {query}."


def _weather():
    """Today's weather for the city named in city.txt (that name is all that gets sent out). No file, no lookup."""
    path = os.path.join(HERE, "city.txt")
    if not os.path.exists(path):
        return "Weather: no city set."
    city = open(path, encoding="utf-8-sig").read().strip()
    try:
        place = httpx.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 1}, timeout=3).json()["results"][0]
        d = httpx.get("https://api.open-meteo.com/v1/forecast", timeout=3, params={
            "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": 1,
            "current": "temperature_2m,weather_code", "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max"}).json()
        day = d["daily"]
        code = d["current"]["weather_code"]  # WMO code; without it the model invents "sunny"
        sky = next(w for top, w in ((1, "clear sky"), (3, "cloudy"), (48, "fog or haze"), (67, "rain"), (77, "snow"), (82, "rain showers"), (99, "thunderstorms")) if code <= top)
        return (f"Weather in {city}: {sky}, {d['current']['temperature_2m']} C now, high {day['temperature_2m_max'][0]}, "
                f"low {day['temperature_2m_min'][0]}, rain chance {day['precipitation_probability_max'][0]} percent.")
    except Exception:
        return "Weather: lookup failed."


def _briefing():
    return "\n".join([TOOL_IMPL["current_time"][1](), _weather(),
                      "Homelab: " + TOOL_IMPL["homelab_status"][1](), "GPU: " + TOOL_IMPL["gpu_status"][1]()])


TOOL_IMPL["daily_briefing"] = ("Daily briefing: date, weather, homelab and GPU in one go. Summarise in at most four short sentences", _briefing)
TOOL_IMPL["weather"] = ("Today's weather at home", _weather)


def _pc_health():
    import psutil
    d = psutil.disk_usage("C:\\")
    up = datetime.timedelta(seconds=int(time.time() - psutil.boot_time()))
    mem = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        if p.info["memory_info"]:
            mem[p.info["name"]] = mem.get(p.info["name"], 0) + p.info["memory_info"].rss
    top = ", ".join(f"{n.removesuffix('.exe')} {b / 2**30:.1f} GB" for n, b in sorted(mem.items(), key=lambda x: -x[1])[:3])
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:  # sends nothing: only asks which local address would be used
        try:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
        except OSError:
            ip = "unknown, no network"
    return (f"Computer name {platform.node()}, local IP address {ip}, Windows {11 if int(platform.version().split('.')[-1]) >= 22000 else platform.release()} build {platform.version()}, "
            f"most memory used by {top}. CPU {psutil.cpu_percent(interval=0.5):.0f} percent, memory {psutil.virtual_memory().percent:.0f} percent used, "
            f"disk C {d.percent:.0f} percent full with {d.free // 2**30} GB free, PC up {up.days} days {up.seconds // 3600} hours.")


NOTES = os.path.join(HERE, "notes.txt")  # private, kept out of git


def _read_notes():
    if not os.path.exists(NOTES):
        return "No notes yet."
    return "Latest notes:\n" + "\n".join(open(NOTES, encoding="utf-8").read().splitlines()[-5:])


TOOL_IMPL["pc_health"] = ("Facts about this PC: computer name, IP address, Windows version, which programs use the most memory, CPU, memory, disk space and uptime", _pc_health)
TOOL_IMPL["read_notes"] = ("The user's last five saved notes", _read_notes)
TOOL_LABEL = {"homelab_status": "homelab", "gpu_status": "GPU", "current_time": "clock", "daily_briefing": "briefing", "weather": "weather", "pc_health": "PC health", "read_notes": "notes"}
current_tool = ""  # what is running right now, polled by the page; shortcut: one global, fine for one user at a time
used_tools = contextvars.ContextVar("used_tools", default=None)
TOOLS = [{"type": "function", "function": {"name": n, "description": d,
          "parameters": {"type": "object", "properties": {}}}} for n, (d, _) in TOOL_IMPL.items()]

# ---- Actions: fixed, named, validated. Risky ones need a spoken "yes" that CODE checks (see PENDING), not the model.
# containers.txt (one name per line, not in git) lists what may be restarted by voice. Leave databases out.
_list = os.path.join(HERE, "containers.txt")
ALLOWED_CONTAINERS = (tuple(open(_list, encoding="utf-8-sig").read().split()) if os.path.exists(_list)
                      else ("pihole", "portainer", "uptime-kuma"))


def _lock():
    subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
    return "The PC is locked."


def _sleep():  # delayed so the spoken reply can finish first; shortcut: plain sleep, hibernates instead if Windows hibernate is on
    threading.Timer(10, lambda: subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])).start()
    return "The PC will go to sleep in a few seconds."


def _dark_mode(mode):
    import ctypes, winreg
    light = {"dark": 0, "light": 1}[mode]
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", 0, winreg.KEY_SET_VALUE) as k:
        for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, light)
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "ImmersiveColorSet", 2, 1000, None)  # tell open windows to redraw
    return f"Switched to {mode} mode."


def _empty_recycle_bin():  # permanent, so it sits behind the spoken "yes"
    cmd = "Clear-RecycleBin -Force -ErrorAction SilentlyContinue; (New-Object -ComObject Shell.Application).NameSpace(10).Items().Count"
    left = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=120).stdout.strip()
    return "The recycle bin is empty." if left == "0" else "I couldn't empty all of the recycle bin."


def _volume(level):
    """Set speaker volume 0-100 (0 mutes) with pycaw. Runs in a worker thread, so COM must be initialised there."""
    import comtypes
    from pycaw.pycaw import AudioUtilities
    level = int(level)
    if not 0 <= level <= 100:
        raise ValueError("level must be 0 to 100")
    comtypes.CoInitialize()
    try:
        vol = AudioUtilities.GetSpeakers().EndpointVolume
        was = round(vol.GetMasterVolumeLevelScalar() * 100)
        vol.SetMute(0, None)
        vol.SetMasterVolumeLevelScalar(level / 100, None)
        if level == 0:
            vol.SetMute(1, None)
        return f"Volume was {was} percent, now {level} percent."
    finally:
        comtypes.CoUninitialize()


def _mute(state):
    import comtypes
    from pycaw.pycaw import AudioUtilities
    if state not in ("mute", "unmute"):
        raise ValueError("state must be mute or unmute")
    comtypes.CoInitialize()
    try:
        AudioUtilities.GetSpeakers().EndpointVolume.SetMute(int(state == "mute"), None)
        return "Muted." if state == "mute" else "Unmuted."
    finally:
        comtypes.CoUninitialize()


def _add_note(text):
    text = " ".join(str(text).split())[:300]
    if not text:
        raise ValueError("empty note")
    with open(NOTES, "a", encoding="utf-8") as f:
        f.write(f"{datetime.datetime.now():%d %b %H:%M} {text}\n")
    return "Noted."


# Websites opened in Chrome by name. A fixed list: speech never becomes a URL. Add a line to add a site.
SITES = {"netflix": "https://www.netflix.com", "hotstar": "https://www.hotstar.com", "jiohotstar": "https://www.hotstar.com",
         "primevideo": "https://www.primevideo.com", "amazonprime": "https://www.primevideo.com", "sonyliv": "https://www.sonyliv.com",
         "zee5": "https://www.zee5.com", "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com",
         "whatsappweb": "https://web.whatsapp.com", "github": "https://github.com"}


def _site(name):
    """'Hot star on Chrome' -> 'hotstar'."""
    return re.sub(r"\b(on|in)\s+(google\s+)?chrome\b|[^a-z0-9]", "", str(name).lower())


def _open_app(name):
    if _site(name) in SITES:
        os.startfile("chrome.exe", "open", SITES[_site(name)])
        return f"Opened {name} in Chrome."
    # Looks the name up in the PC's own list of installed apps (Get-StartApps), so no per-app script is needed. Names only, never paths or commands.
    return _run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "open_app.ps1"), "-Name", str(name)[:80]])


def _restart(name):
    if name not in ALLOWED_CONTAINERS:
        raise ValueError("container not allowed")
    return _run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", SSH_HOST, f"docker restart {name}"]) and f"Restarted {name}."


def _make_slide(title, body=""):
    if str(body).strip(" .!").lower() == str(title).strip(" .!").lower():  # the model copies the title into the body
        body = ""
    return _run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "make_slide.ps1"),
                 "-Title", str(title)[:200], "-Body", str(body)[:600]])


def _run_task(command):
    """Run one PowerShell command as the signed-in user. Only reachable through the spoken-yes check in think(), never directly."""
    command = str(command).strip()
    if not command or len(command) > 500:
        raise ValueError("command must be 1 to 500 characters")
    print(f"run_task: {command!r}", flush=True)
    out = _run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command])  # shortcut: 20 s limit from _run, no admin rights
    out = " ".join(out.split())  # one line: a PowerShell table read aloud is unreadable
    return ("Done. " + out[:300]) if out else "Done."


# name -> (function, needs spoken confirmation, label shown/spoken when asking)
ACTIONS = {
    "open_app": (_open_app, False, lambda a: f"open {a.get('name')}"),
    "media": (_media, False, lambda a: "control playback"),
    "search": (_search, False, lambda a: f"search for {a.get('query')}"),
    "window": (_window, False, lambda a: f"{a.get('action')} {a.get('name', 'the window')}"),
    "lock_pc": (_lock, False, lambda a: "lock the PC"),
    "sleep_pc": (_sleep, True, lambda a: "put the PC to sleep"),
    "set_volume": (_volume, False, lambda a: f"set the volume to {a.get('level')}"),
    "mute": (_mute, False, lambda a: f"{a.get('state')} the PC"),
    "dark_mode": (_dark_mode, False, lambda a: f"switch to {a.get('mode')} mode"),
    "empty_recycle_bin": (_empty_recycle_bin, True, lambda a: "permanently empty the recycle bin"),
    "add_note": (_add_note, False, lambda a: "save a note"),
    "make_slide": (_make_slide, False, lambda a: f"add a slide {a.get('title')}"),
    "run_task": (_run_task, True, lambda a: f"run this command: {a.get('command')}"),
    "restart_container": (_restart, True, lambda a: f"restart {a.get('name')}"),
}
def _fn(name, desc, props=None, req=None):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": req or []}}}
TOOLS += [
    _fn("open_app", "Open an installed app or a website (Netflix, Hotstar, Prime Video, YouTube, Gmail) on the home PC by name", {"name": {"type": "string"}}, ["name"]),
    _fn("media", "Control music or video playing on the home PC", {"action": {"type": "string", "enum": ["play_pause", "next", "previous"]}}, ["action"]),
    _fn("search", "Open a search on the home PC, in Google, YouTube or Spotify", {"query": {"type": "string"}, "site": {"type": "string", "enum": list(SEARCH_URLS)}}, ["query"]),
    _fn("window", "Close, minimize, maximize, restore or switch to a window on the home PC, or show the desktop. Leave name empty for the window in front",
        {"action": {"type": "string", "enum": ["close", "minimize", "maximize", "restore", "switch", "show_desktop"]}, "name": {"type": "string"}}, ["action"]),
    _fn("lock_pc", "Lock the home PC's screen"),
    _fn("sleep_pc", "Put the home PC to sleep (needs user confirmation)"),
    _fn("set_volume", "Set the home PC speaker volume from 0 to 100; 0 mutes", {"level": {"type": "integer"}}, ["level"]),
    _fn("mute", "Mute or unmute the home PC speakers", {"state": {"type": "string", "enum": ["mute", "unmute"]}}, ["state"]),
    _fn("dark_mode", "Switch Windows between dark mode and light mode", {"mode": {"type": "string", "enum": ["dark", "light"]}}, ["mode"]),
    _fn("empty_recycle_bin", "Permanently delete everything in the recycle bin (needs user confirmation). Only when told to empty it, never for a question about how to"),
    _fn("add_note", "Save a short note the user dictates, such as a reminder or shopping item", {"text": {"type": "string"}}, ["text"]),
    _fn("make_slide", "Add a slide to a PowerPoint presentation on the home PC (starts PowerPoint and a new presentation if none is open). Use for any request to make or add a slide", {"title": {"type": "string"}, "body": {"type": "string"}}, ["title"]),
    _fn("run_task", "Run one PowerShell command on the home PC when no other tool fits (needs user confirmation). Never use it for things another tool does", {"command": {"type": "string"}}, ["command"]),
    _fn("restart_container", "Restart a Docker container on the homelab (needs user confirmation)",
        {"name": {"type": "string", "enum": list(ALLOWED_CONTAINERS)}}, ["name"]),
]
TOOL_LABEL.update({"media": "media", "window": "window", "search": "search", "open_app": "app", "lock_pc": "lock", "sleep_pc": "sleep", "set_volume": "volume", "mute": "mute", "add_note": "notes", "dark_mode": "theme", "empty_recycle_bin": "recycle bin", "make_slide": "slide", "run_task": "task", "restart_container": "restart"})
CAN_DO = re.compile(r"^\W*(?:(?:hey|hi)\W+)?(?:what|which)\b.{0,25}\b(?:can|could) you do\b|^\W*(?:what are|list) your (?:abilities|skills|features|commands)|^\W*help\W*$", re.I)
NOTE = re.compile(r"^\W*(?:(?:please\s+)?(?:take|make|add|save)\s+(?:a\s+)?note|note(?:\s+down)?|remember|remind me)\b(?:\s+(?:that|to))?\W*(.*)$", re.I | re.S)
CAN_DO_REPLY = ("I can open apps and sites, search, control playback, volume and windows, lock the PC, "
                "check the homelab, weather and PC health, and keep notes.")
PENDING = {"name": None, "args": {}, "at": 0.0}
CONFIRM_SECS = 30
YES = re.compile(r"^\W*(yes|yeah|yep|yup|sure|confirm|confirmed|do it|go ahead|please do|affirmative)\b", re.I)
NO = re.compile(r"^\W*(no|nope|cancel|stop|don'?t|never ?mind|abort)\b", re.I)

import glob, sys
for d in glob.glob(os.path.join(sys.prefix, "Lib", "site-packages", "nvidia", "*", "bin")):
    os.add_dll_directory(d)  # pip-installed cublas/cudnn DLLs
    os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]
try:
    stt = WhisperModel("small.en", device="cuda", compute_type="float16")
    list(stt.transcribe(np.zeros(16000, dtype=np.float32), language="en")[0])  # forces CUDA libs to load now, not on first request
except Exception as e:  # shortcut: silent CPU fallback, check server.log for this line if STT feels slow
    print("CUDA whisper failed, using CPU:", e)
    stt = WhisperModel("small.en", device="cpu", compute_type="int8")
tts = Kokoro(os.path.join(HERE, "kokoro-v1.0.onnx"), os.path.join(HERE, "voices-v1.0.bin"))
VOICE = "af_bella"  # shortcut: CPU TTS (~1 s per 8 s of speech), old Piper voice is in server_piper_backup.py
history = []  # shortcut: one shared conversation for all devices, add per-device sessions if needed
app = FastAPI()


@app.middleware("http")
async def same_origin_only(request: Request, call_next):
    """A browser on this network must not let some other website send commands: its Origin won't match our address."""
    origin = request.headers.get("origin")
    if request.method == "POST" and origin and urllib.parse.urlparse(origin).netloc != request.headers.get("host"):
        return Response("cross-site request refused", status_code=403)
    return await call_next(request)


@app.get("/")
def index():
    return FileResponse(os.path.join(HERE, "index.html"), headers={"Cache-Control": "no-store"})  # or phones keep showing an old page


@app.on_event("startup")
async def warm_up():
    try:
        async with httpx.AsyncClient(timeout=120) as c:
            await c.post("http://127.0.0.1:11434/api/chat", json={"model": MODEL, "stream": False, "think": False, "keep_alive": "24h",
                                                                   "messages": [{"role": "user", "content": "hi"}]})
    except Exception as e:
        print("warm-up failed:", e, flush=True)


@app.get("/status")  # must come before the /{name} catch-all below
def status():
    return {"tool": TOOL_LABEL.get(current_tool, "")}


ICONS = ("apple-touch-icon.png", "icon-192.png", "icon-512.png")


@app.get("/{name}")
def asset(name: str):
    """App icon and install manifest, so the page installs like an app. Only these exact names are served."""
    if name == "manifest.webmanifest":
        return FileResponse(os.path.join(HERE, "icons", name), media_type="application/manifest+json")
    if name in ICONS:
        return FileResponse(os.path.join(HERE, "icons", name), media_type="image/png")
    return Response(status_code=404)


@app.post("/ask")
async def ask(request: Request):
    ct = request.headers.get("content-type", "")
    if ct.startswith("multipart"):  # browser page and Shortcut "Form": take the first file part, whatever its key
        form = await request.form()
        part = next((v for v in form.values() if hasattr(v, "read")), None)
        data = await part.read() if part else b""
    else:  # Shortcut "File" body: raw audio bytes
        data = await request.body()
    print(f"ask: content-type={ct!r} bytes={len(data)}", flush=True)
    if not data:
        return Response("no audio received", status_code=400)
    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
        f.write(data)
    try:
        segs, _ = stt.transcribe(f.name, language="en", vad_filter=True)
        heard = " ".join(s.text.strip() for s in segs).strip()
    finally:
        os.unlink(f.name)
    print(f"heard: {heard!r}", flush=True)
    if not heard:
        return Response(status_code=204)
    return await respond(heard)


async def think(heard: str) -> str:
    """Question text in, answer text out (runs tools). Shared by voice routes and the Alexa gateway."""
    if PENDING["name"]:  # an action is waiting for "yes": CODE decides, the model never gets to confirm for the user
        p = dict(PENDING)
        PENDING["name"] = None
        if time.time() - p["at"] < CONFIRM_SECS:
            if YES.match(heard):
                try:
                    out = await asyncio.to_thread(ACTIONS[p["name"]][0], **p["args"])
                except Exception as e:
                    out = f"Sorry, that failed: {e}"
                print(f"confirmed action {p['name']} {p['args']}: {out[:200]!r}", flush=True)
                return out or "Done."
            if NO.match(heard):
                return "Okay, cancelled."
    m = NOTE.match(heard)
    if m and m.group(1).strip():  # code saves it: the model said "saved" without calling the tool
        return _add_note(m.group(1))
    if CAN_DO.match(heard):  # fixed short answer: the model reads out every tool and rambles
        return CAN_DO_REPLY
    history.append({"role": "user", "content": heard})
    del history[:-12]
    msgs = [{"role": "system", "content": SYSTEM}] + history
    used_tool = False
    asked = None  # confirmation question written by code, so the spoken question always names the exact action pending
    global current_tool
    used_tools.set([])
    async with httpx.AsyncClient(timeout=120) as c:
        for _ in range(3):  # model may call a tool, read the result, then answer
            r = await c.post("http://127.0.0.1:11434/api/chat", json={
                "model": MODEL, "stream": False, "think": False, "messages": msgs, "tools": TOOLS,
                "keep_alive": "24h"})  # a cold model takes 10+ s to load, longer than Alexa will wait
            r.raise_for_status()
            m = r.json()["message"]
            if not m.get("tool_calls"):
                break
            msgs.append(m)
            used_tool = True
            for call in m["tool_calls"]:
                name = call["function"]["name"]
                used_tools.get().append(name)
                current_tool = name
                args = call["function"].get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                try:
                    if name in ACTIONS:
                        fn, needs_confirm, label = ACTIONS[name]
                        if name == "restart_container" and args.get("name") not in ALLOWED_CONTAINERS:
                            out = "That container is not on the allowed list."
                        elif needs_confirm:
                            PENDING.update(name=name, args=args, at=time.time())
                            asked = f"Are you sure you want to {label(args)}? Say yes to confirm."
                            out = f"NOT DONE YET. Ask the user to say yes to {label(args)}. Do not say it is done."
                        else:
                            out = await asyncio.to_thread(fn, **args)
                            if name == "search":  # the model can't see the results page and will invent them
                                asked = out + " The results are on your PC screen."
                    elif name in TOOL_IMPL:
                        out = await asyncio.to_thread(TOOL_IMPL[name][1])
                    else:
                        out = "unknown tool"
                except Exception as e:
                    out = f"tool failed: {e}"
                print(f"action/tool {name} {args}", flush=True)
                current_tool = ""
                print(f"tool {name}: {out[:200]!r}", flush=True)
                msgs.append({"role": "tool", "tool_name": name, "content": out})
    reply = asked or m["content"].strip() or "Sorry, I got tangled up. Try again."
    if used_tool:  # live facts go stale: keep them out of history so the model cannot copy an old time or number
        history.pop()
    else:
        history.append({"role": "assistant", "content": reply})
    return reply


async def respond(heard: str):
    if not heard:
        reply = "Yeah?"
    else:
        reply = await think(heard)
    buf = io.BytesIO()
    samples, rate = tts.create(reply, voice=VOICE, speed=1.0, lang="en-us")
    rms = float(np.sqrt(np.mean(samples ** 2))) or 1.0
    samples = np.tanh(samples * (0.2 / rms))  # Kokoro is quiet: lift to ~-14 dB RMS, tanh soft-limits the peaks
    f = int(rate * 0.015)  # 15 ms fades stop clicks; silence padding lets iOS/Siri switch audio route before and after speech
    samples[:f] *= np.linspace(0, 1, f)
    samples[-f:] *= np.linspace(1, 0, f)
    samples = np.concatenate([np.zeros(int(rate * 0.6)), samples, np.zeros(int(rate * 1.5))]).astype(np.float32)
    sf.write(buf, samples, rate, format="WAV", subtype="PCM_16")
    q = urllib.parse.quote
    return Response(buf.getvalue(), media_type="audio/wav",
                    headers={"X-Heard": q(heard), "X-Reply": q(reply),
                             "X-Tools": ",".join(TOOL_LABEL.get(t, t) for t in dict.fromkeys(used_tools.get() or []))})


@app.post("/say")
async def say(request: Request):
    """Text in, spoken reply out. For the iPhone Shortcut using Dictate Text (iOS ends it on a pause)."""
    ct = request.headers.get("content-type", "")
    if ct.startswith("multipart") or ct.startswith("application/x-www-form-urlencoded"):
        form = await request.form()
        text = str(next(iter(form.values()), ""))
    else:
        text = (await request.body()).decode("utf-8", "ignore")
    text = text.strip()
    print(f"say: {text!r}", flush=True)
    if not text:
        return Response("no text received", status_code=400)
    return await respond(text)


@app.post("/reset")
def reset():
    history.clear()
    return {"ok": True}


@app.post("/think")
async def think_route(request: Request):
    """Text in, text out, for the Alexa gateway. Only reachable on this machine/tailnet: the public gateway calls it locally."""
    text = (await request.body()).decode("utf-8", "ignore").strip()
    print(f"think: {text!r}", flush=True)
    return {"reply": await think(text) if text else ""}

