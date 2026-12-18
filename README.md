# Jarvis-VI — a private, Vietnamese-speaking AI assistant that runs on your own PC

![Jarvis HUD](docs/hud.jpg)

Jarvis-VI turns [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) into a voice assistant that speaks Vietnamese. It runs on a normal Windows gaming PC. The language model runs **locally on the GPU**, so your conversations, email and notes never go to a cloud AI. Jarvis can listen, talk back, read your inbox, manage your calendar, set real alarms, remember things about you, and greet you each morning with a spoken briefing.

> Vietnamese summary: Trợ lý AI nói tiếng Việt, chạy trên máy tính cá nhân (mô hình AI chạy cục bộ trên card đồ họa). Jarvis nghe và nói, đọc email, xem và thêm lịch Google, đặt báo thức thật, ghi nhớ thông tin, đọc bản tin buổi sáng và trả lời qua Telegram.

## Features

| Area | What it does |
|---|---|
| **Voice** | Speech-to-text with faster-whisper (Vietnamese, CPU int8) and natural speech with ElevenLabs. Picks the headset mic automatically, including when it is plugged in after startup. |
| **Sci-fi HUD** | A local web interface (FastAPI + Canvas) with an animated core that reacts to the voice, live CPU/GPU/VRAM/RAM readouts, voice input and tool-call badges. Opens with **Ctrl+Alt+J**. |
| **Email** | Summarises unread mail from several Gmail inboxes over IMAP. Read-only: messages stay unread. |
| **Google Calendar** | Lists upcoming events and adds new ones (OAuth 2.0, scoped to calendar events only). |
| **Alarms & reminders** | Real alarms with repeat rules, backed by Windows Task Scheduler. They wake the PC from sleep, survive restarts and ring with sound plus a spoken message. |
| **Morning briefing** | At 07:00 it gathers weather, calendar, to-dos, email and news, has the local model write a 170-word spoken summary, then reads it aloud and sends it to Telegram. |
| **Memory** | Long-term facts about the user ("my mother's birthday is 5 March") are injected into later conversations. |
| **Notes & to-dos** | "Ghi lại: mua sữa", "Hôm nay tôi cần làm gì?" |
| **Live information** | Weather (Open-Meteo), exchange rates, Vietnamese news (Google News RSS), web search. |
| **Desktop control** | Opens installed apps (including Store apps) and websites, and searches YouTube or Google. |
| **Telegram** | Chat with Jarvis from your phone. Only the paired account gets answers. |

## Architecture

```mermaid
flowchart LR
  subgraph PC["Windows PC (all local)"]
    HUD["Jarvis HUD<br/>FastAPI + Canvas<br/>Ctrl+Alt+J"]
    CLI["Voice console<br/>jarvis chat --voice"]
    TG["Telegram bridge"]
    BR["Morning briefing<br/>(Task Scheduler 07:00)"]
    OJ["OpenJarvis agent<br/>(orchestrator, tool calling)"]
    LM["LM Studio<br/>Gemma 4 E4B on RTX 2060"]
    MCP["Jarvis-VI MCP server<br/>18 tools"]
    STT["faster-whisper<br/>(vi, VAD, filters)"]
    TS["Windows Task Scheduler<br/>alarms / reminders"]
  end
  HUD --> STT
  HUD --> OJ
  CLI --> STT
  CLI --> OJ
  TG --> OJ
  BR --> LM
  OJ <--> LM
  OJ <-- "JSON-RPC over stdio" --> MCP
  MCP --> TS
  MCP --> EXT["Gmail IMAP · Google Calendar API · Open-Meteo<br/>Google News · FX rates"]
  OJ --> TTS["ElevenLabs TTS"]
```

- **Agent:** OpenJarvis's `orchestrator` agent does the tool calling, with a Vietnamese system prompt.
- **Tools:** a self-written [MCP](https://modelcontextprotocol.io) server ([`addons/reminders/server.py`](addons/reminders/server.py)) exposes 18 tools: weather, news, email, calendar, alarms, notes, memory, app launcher and more. It has no dependencies beyond OpenJarvis and speaks newline-delimited JSON-RPC.
- **Background jobs:** these use Windows Task Scheduler, so alarms and the briefing work even when Jarvis is closed.

## Engineering notes

These are problems that came up while building the project, and how each was solved:

- **6 GB of VRAM:** Gemma 4 E4B fills the RTX 2060, so speech recognition runs on the CPU (int8). The launcher loads the model only if it is not already resident, which avoids duplicate copies.
- **Whisper hallucinations on silence:** Whisper produced phantom YouTube outros ("Hãy subscribe cho kênh…"). The fix adds VAD filtering, `condition_on_previous_text=False`, a vocabulary prompt, and a segment filter on `no_speech_prob` / `avg_logprob` plus known phrases. Silence and noise now transcribe to an empty string.
- **Model "thinking" tokens:** Gemma spent its whole token budget reasoning, so replies came back empty. Batch jobs now send `reasoning_effort: "none"`, which cut a reply from 30 s of hidden reasoning to about 2 s.
- **Hot-plugged headset:** the default input was a silent virtual Steam mic. A `sitecustomize` hook re-scans audio devices before every recording and prefers the configured headset.
- **Model refused to use the internet:** a small model would claim it was "offline". Dedicated tools (exchange rates, news) and explicit prompt rules made tool use reliable.
- **Reliability over memory:** the model used to "remember" reminders only in conversation. Alarms are now OS scheduled tasks with `WakeToRun`, persisted in JSON and listable or cancellable by voice.
- **Security:** credentials are entered through hidden prompts, never in chat. Google access is limited to calendar scopes. The HUD binds to `127.0.0.1`. The Telegram bot answers a single paired chat id, and secrets stay out of the repo (see `.gitignore`).

## Tech stack

Python 3.12 · OpenJarvis · LM Studio (Gemma 4 E4B) · faster-whisper · ElevenLabs · FastAPI · HTML5 Canvas / Web Audio / MediaRecorder · Model Context Protocol · Gmail IMAP · Google Calendar API (OAuth 2.0) · Telegram Bot API · Windows Task Scheduler · PowerShell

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
& "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\connect_telegram.py"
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
  ui/index.html         HUD front end (Canvas animation, voice input)
  briefing.py           morning briefing
  telegram_bot.py       Telegram bridge
  connect_*.py          account setup with hidden credential prompts
patches/sitecustomize.py  mic auto-selection and Whisper accuracy fixes
config/config.example.toml
start-jarvis.ps1        launcher (voice | chat | ui)
install.ps1             one-command install
```

## Credits

Built on [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) (Apache-2.0). The add-ons in this repository are MIT-licensed. This is an independent hobby project, not affiliated with any film or comic franchise.
