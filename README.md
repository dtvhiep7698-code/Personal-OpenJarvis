# Jarvis-VI — a private, Vietnamese-speaking AI assistant that runs on your own PC

![Jarvis HUD](docs/hud.jpg)

Jarvis-VI turns [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) into a voice assistant that speaks Vietnamese. It runs on a normal Windows gaming PC. The language model runs **locally on the GPU**, so your conversations, email and notes never go to a cloud AI. Jarvis can listen, talk back, read your inbox, manage your calendar, set real alarms, remember things about you, and greet you each morning with a spoken briefing.

> Vietnamese summary: Trợ lý AI nói tiếng Việt, chạy trên máy tính cá nhân (mô hình AI chạy cục bộ trên card đồ họa). Jarvis nghe và nói, đọc email, xem và thêm lịch Google, đặt báo thức thật, ghi nhớ thông tin, đọc bản tin buổi sáng và trả lời qua Zalo.

## Features

| Area | What it does |
|---|---|
| **Voice** | Free Microsoft Edge neural voices by default (pick one per language in the HUD), ElevenLabs optional. Speech-to-text with faster-whisper (CPU int8). When the ElevenLabs quota runs out it falls back automatically to free Microsoft Edge neural voices. Picks the headset mic automatically, including when it is plugged in after startup. |
| **Languages** | Vietnamese, English and Spanish. In AUTO mode Jarvis answers in the language you speak or type, and VI / EN / ES buttons force a language for speech recognition, replies and voice. |
| **Sci-fi HUD** | A local web interface (FastAPI + Canvas) with an animated core that reacts to the voice, live CPU/GPU/VRAM/RAM readouts, voice input and tool-call badges. Long answers are spoken sentence by sentence, so speech starts in about 2 s. Opens with **Ctrl+Alt+J**. |
| **Floating orb** | Minimising the HUD leaves an animated, transparent, always-on-top orb in the screen corner. It reacts while Jarvis thinks or speaks. Click to bring Jarvis back, drag to move, right-click to hide. |
| **Email** | Summarises unread mail from several Gmail inboxes over IMAP. Read-only: messages stay unread. |
| **Google Calendar** | Lists upcoming events and adds new ones (OAuth 2.0, scoped to calendar events only). |
| **Alarms & reminders** | Real alarms with repeat rules, backed by Windows Task Scheduler. They wake the PC from sleep, survive restarts and ring with sound plus a spoken message. |
| **Morning briefing** | At 07:00 it gathers weather, calendar, to-dos, email and news, has the local model write a 170-word spoken summary, then reads it aloud and sends it to Zalo. |
| **Memory** | Long-term facts about the user ("my mother's birthday is 5 March") are injected into later conversations. |
| **Notes & to-dos** | "Ghi lại: mua sữa", "Hôm nay tôi cần làm gì?" |
| **Live information** | Weather (Open-Meteo), exchange rates, Vietnamese news (Google News RSS), web search. |
| **Desktop control** | Opens installed apps (including Store apps) and websites, and searches YouTube or Google. |
| **Zalo** | Chat with Jarvis from your phone through a Zalo Bot (Zalo Bot Platform API). Only the paired Zalo account gets answers. An optional free Cloudflare Worker + D1 relay keeps messages sent while the PC is off or asleep, replies that Jarvis is offline, and hands them over when the PC wakes. |

## Architecture

```mermaid
flowchart LR
  subgraph PC["Windows PC (all local)"]
    HUD["Jarvis HUD<br/>FastAPI + Canvas<br/>Ctrl+Alt+J"]
    CLI["Voice console<br/>jarvis chat --voice"]
    TG["Zalo bridge"]
    BR["Morning briefing<br/>(Task Scheduler 07:00)"]
    OJ["OpenJarvis agent<br/>(orchestrator, tool calling)"]
    LM["LM Studio<br/>Gemma 4 E4B on RTX 2060"]
    ORB["Floating orb<br/>Win32 layered window"]
    MCP["Jarvis-VI MCP server<br/>18 tools"]
    STT["faster-whisper<br/>(vi, VAD, filters)"]
    TS["Windows Task Scheduler<br/>alarms / reminders"]
  end
  HUD --> STT
  HUD -. state .-> ORB
  HUD --> OJ
  CLI --> STT
  CLI --> OJ
  TG --> OJ
  BR --> LM
  OJ <--> LM
  OJ <-- "JSON-RPC over stdio" --> MCP
  MCP --> TS
  MCP --> EXT["Gmail IMAP · Google Calendar API · Open-Meteo<br/>Google News · FX rates"]
  OJ --> TTS["ElevenLabs TTS<br/>(fallback: Edge neural voices)"]
```

- **Agent:** OpenJarvis's `orchestrator` agent does the tool calling, with a Vietnamese system prompt.
- **Tools:** a self-written [MCP](https://modelcontextprotocol.io) server ([`addons/reminders/server.py`](addons/reminders/server.py)) exposes 18 tools: weather, news, email, calendar, alarms, notes, memory, app launcher and more. It has no dependencies beyond OpenJarvis and speaks newline-delimited JSON-RPC.
- **Background jobs:** these use Windows Task Scheduler, so alarms and the briefing work even when Jarvis is closed.

## Engineering notes

These are problems that came up while building the project, and how each was solved:

- **6 GB of VRAM:** Gemma 4 E4B fills the RTX 2060, so speech recognition runs on the CPU (int8). The launcher loads the model only if it is not already resident, which avoids duplicate copies.
- **Whisper hallucinations on silence:** Whisper produced phantom YouTube outros ("Hãy subscribe cho kênh…"). The fix adds VAD filtering, `condition_on_previous_text=False`, a vocabulary prompt, and a segment filter on `no_speech_prob` / `avg_logprob` plus known phrases. Silence and noise now transcribe to an empty string.
- **Model "thinking" tokens:** Gemma spent its token budget reasoning silently. An import hook in `sitecustomize` makes every LM Studio request send `reasoning_effort: "none"`, which cut a typical tool-using answer from about 25 s to 12-15 s.
- **Tool calls written as text:** without thinking, the small model sometimes replied `news(limit=3)` instead of calling the tool. [`jarvis_ask.py`](addons/jarvis_ask.py) detects this, retries once with a nudge, and only then falls back to thinking mode.
- **TTS quota and latency:** ElevenLabs failures are caught inside the TTS backend and answered by Edge neural voices, with the voice picked by detected language. The HUD splits replies into sentences and fetches the next one while the current one plays.
- **Floating orb without extra dependencies:** the orb is a per-pixel-alpha Win32 layered window driven through `ctypes`, with frames rendered by Pillow and NumPy (supersampled, premultiplied BGRA), so its glow blends over any background.
- **Parallel briefing:** weather, calendar, email, to-dos and news are fetched concurrently, taking 2.8 s instead of about 15 s.
- **Hot-plugged headset:** the default input was a silent virtual Steam mic. A `sitecustomize` hook re-scans audio devices before every recording and prefers the configured headset.
- **Model refused to use the internet:** a small model would claim it was "offline". Dedicated tools (exchange rates, news) and explicit prompt rules made tool use reliable.
- **Reliability over memory:** the model used to "remember" reminders only in conversation. Alarms are now OS scheduled tasks with `WakeToRun`, persisted in JSON and listable or cancellable by voice.
- **Security:** credentials are entered through hidden prompts, never in chat. Google access is limited to calendar scopes. The HUD binds to `127.0.0.1`. The Zalo bot answers a single paired chat id, and secrets stay out of the repo (see `.gitignore`).

## Tech stack

Python 3.12 · OpenJarvis · LM Studio (Gemma 4 E4B) · faster-whisper · ElevenLabs · edge-tts · FastAPI · Win32 API (ctypes) · Pillow/NumPy · HTML5 Canvas / Web Audio / MediaRecorder · Model Context Protocol · Gmail IMAP · Google Calendar API (OAuth 2.0) · Zalo Bot API · Windows Task Scheduler · PowerShell

## Install

Requirements: Windows 10/11, Git, [LM Studio](https://lmstudio.ai) with `google/gemma-4-e4b` (about 6 GB of VRAM, or a strong integrated GPU), and an ElevenLabs API key.

```powershell
git clone https://github.com/dtvhiep7698-code/Personal-OpenJarvis.git
cd Personal-OpenJarvis
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Then connect accounts (each script asks for secrets with hidden input):

```powershell
& "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\connect_gmail.py"
& "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\connect_calendar.py"
& "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\connect_zalo.py"
```

**Second machine (laptop):** run the same installer. If the laptop has no strong GPU, set `engine.lmstudio.host` in `~/.openjarvis/config.toml` to the PC's address (`http://<pc-ip>:1234`) and turn on *Serve on local network* in LM Studio.

## Usage

| Shortcut | Opens |
|---|---|
| **Ctrl+Alt+J** | Jarvis HUD (type, or press **Ctrl+Space** to talk; **Esc** stops speech) |
| **Ctrl+Alt+V** | Voice console |

Try asking: *"Bản tin hôm nay"*, *"Tuần này tôi có lịch gì?"*, *"Đặt báo thức 6 giờ 30 các ngày trong tuần"*, *"Tóm tắt email chưa đọc"*, *"Hãy nhớ rằng sinh nhật mẹ tôi là 5/3"*, *"Mở YouTube tìm nhạc lofi"*.

## Repository layout

```
addons/
  reminders/server.py   MCP tool server (18 tools)
  reminders/alarm.py    alarm ringer (sound, popup, speech)
  reminders/fire.py     reminder notification + speech
  ui/server.py          HUD backend (chat, STT, TTS, system status)
  ui/index.html         HUD front end (Canvas animation, voice input, language switch)
  ui/orb.py             floating orb (Win32 layered window)
  jarvis_ask.py         shared ask helper with tool-call retry
  briefing.py           morning briefing
  zalo_bot.py           Zalo bridge (Zalo Bot Platform, long polling)
  relay/                Cloudflare Worker + D1 schema for the offline Zalo mailbox
  connect_relay.py      deploys the relay with Wrangler and points Zalo's webhook at it
  connect_*.py          account setup with hidden credential prompts
patches/sitecustomize.py  no-thinking speed patch, TTS fallback, mic auto-selection, Whisper fixes
config/config.example.toml
start-jarvis.ps1        launcher (voice | chat | ui)
install.ps1             one-command install
```

## Credits

Built on [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) (Apache-2.0). The add-ons in this repository are MIT-licensed. This is an independent hobby project, not affiliated with any film or comic franchise.
