# Pixi

A voice assistant that runs on your own PC. Tap a button on a web page on your phone or computer and speak, or talk
to it through an Alexa skill. Speech recognition (faster-whisper), the language model (Ollama, `qwen3:8b`) and the voice
(Kokoro) all run locally.

## What it can do
- Answer questions; report GPU, home server status, time and weather; give a daily briefing
- Switch dark mode, and empty the recycle bin (asks first)
- Report PC details (name, IP address, Windows version, CPU, memory, disk), mute and unmute, and keep short notes (in `notes.txt`, never committed)
- Add a slide to a PowerPoint presentation (needs PowerPoint installed)
- Open apps and a fixed list of websites; search Google, YouTube and Spotify
- Minimize, maximize, switch and close windows; volume and media keys
- Lock or sleep the PC, restart Docker containers on a home server (both sleep and restart ask first)
- Anything else: run one PowerShell command written by the model, only after you say "yes"

## How it stays safe
- Actions are a fixed, named list, and the model picks one. The exception is `run_task`, where the model writes a
  PowerShell command that runs as your Windows user. It is read back to you first, so say "yes" only if you
  understand it. Remove `run_task` from `ACTIONS` and `TOOLS` in `server.py` if you don't want this.
- Sleep, restarts, emptying the recycle bin and `run_task` need a spoken "yes" that the code checks, not the model.
- The web page has **no login**. It listens on localhost only; reach it from your other devices through a private
  network such as Tailscale Serve. Never expose port 8000 to the internet.
- The only public part is the Alexa gateway (port 8001, `/alexa`). It checks Amazon's signature and your skill ID.

## Setup (Windows, NVIDIA GPU)
1. Install Python 3.11 and Ollama, then `ollama pull qwen3:8b`.
2. `py -3.11 -m venv venv`, then `venv\Scripts\pip install -r requirements.txt`.
3. Put `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the
   [kokoro-onnx releases](https://github.com/thewh1teagle/kokoro-onnx/releases) in this folder.
4. Run `powershell -ExecutionPolicy Bypass -File install.ps1`.
5. Open `http://localhost:8000`. For phones: `tailscale serve --bg --https=8443 8000`
   (browsers only allow the microphone over HTTPS).

Optional files, never committed:

| File | Contents |
|---|---|
| `city.txt` | City for the weather. Only this name is sent, to Open-Meteo. |
| `containers.txt` | Containers that may be restarted, one per line |
| `alexa_skill_id.txt` | Your skill ID |

The home server is reached with `ssh homelab`; set `PIXI_SSH_HOST` to use another alias.

## Alexa (optional)
Create a custom skill, paste `alexa_model.json` into the JSON editor (invocation "pixie bot") and build. Expose
the gateway with `tailscale funnel --bg 8001`, set the skill endpoint to `https://<your-host>/alexa`, and put the
skill ID in `alexa_skill_id.txt`. `venv\Scripts\python test_gateway.py` runs the gateway tests (they really do
open and close Notepad).

## Wake the PC (optional)
`homelab/` holds a one-button page for an always-on Linux box. Set `PC_MAC` in `wakepc.service`. The PC usually
needs a network cable and Wake-on-LAN enabled in the BIOS. Not tested with a real wake yet.
