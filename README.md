# ACE Local Studio

<p align="left">
  <img src="https://img.shields.io/badge/Python-3.10%2B-181817?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Dependencies-Zero_(Stdlib)-267d4e?style=flat-square" alt="Zero Dependencies">
  <img src="https://img.shields.io/badge/MCP-Ready-d94f1e?style=flat-square" alt="MCP Ready">
  <img src="https://img.shields.io/badge/ROCm-Windows_Tuned-6b6962?style=flat-square" alt="ROCm Tuned">
  <img src="https://img.shields.io/badge/License-MIT-181817?style=flat-square" alt="MIT License">
</p>

**ACE Local Studio** is a lightweight, zero-dependency local audio workbench that unifies **ACE Music V1 Flash** (song generation), **SheetSage2** (automatic cover transcription), **LRCLIB / Whisper** (lyrics fetching & section tagging), and **Demucs + Seed-VC** (zero-shot singing voice conversion) behind a single responsive Web UI, REST API, and stdio MCP server.

> **2026 Local-First Design**: No Electron, no Node build step, no heavy Python web frameworks. Runs on Python's standard library (~15–20 MB RAM) and adapts cleanly from desktop dual-pane console to one-handed mobile view.

---

## Architecture

```text
  Browser (PC / Mobile)         REST Clients / Scripts         AI Agents (MCP)
           │                              │                           │
           ▼                              ▼                           ▼
   studio/index.html              studio/server.py           studio/mcp_server.py
  (Responsive Light/Dark)        (Stdlib HTTP :23766)         (Stdlib JSON-RPC)
           └──────────────────────────────┴───────────────────────────┘
                                          │
          ┌───────────────────────────────┼───────────────────────────────┐
          ▼                               ▼                               ▼
  ACE Music V1 Flash                 SheetSage2                  Demucs + Seed-VC
   (48kHz Song Gen)              (Audio -> ABC Score)        (Separate -> VC -> Mix)
   + LRCLIB / Whisper
```

---

## Key Capabilities

| Module | What it does |
|---|---|
| **01 Create** | Full 48kHz stereo song generation via ACE Music V1 Flash. Includes language-filtered (`ja` / `en` / `instrumental`) prompt library and randomizer. |
| **02 Arrange Cover** | Upload `.mp3` / `.wav` / `.flac` or pick a library track → auto-transcribe melody & chords with **SheetSage2** → re-arrange into any genre/voice style. |
| **Lyrics Assist** | Auto-fetch lyrics from **LRCLIB** (with Whisper CPU fallback) and automatically insert `[verse]`, `[pre-chorus]`, `[chorus]`, `[bridge]`, `[outro]` tags. |
| **03 Voice Conversion** | One-click **Demucs (`htdemucs`)** vocal separation → **Seed-VC** zero-shot singing conversion → **FFmpeg** stereo remix. |
| **04 Memory-First Control** | Start/stop the heavy inference engine directly from the UI header or MCP tool so GPU/RAM is freed immediately when idle. |

---

## Quick Start

### 1. Prerequisites
- **Python 3.10+** (for the studio server & MCP server — zero pip installs required)
- **[ACE Music V1 Flash](https://github.com/ACE-Music/ACE-Music-V1-Flash)** installed and runnable
- **`ffmpeg`** in `PATH`
- *(Optional, for Arrange Cover)* [SheetSage2](https://huggingface.co/m-a-p/SheetSage2) + `MERT-v2-FullSong`
- *(Optional, for Voice Conversion)* [Seed-VC](https://github.com/Plachtaa/seed-vc) + `demucs` in `seedvc/.venv`

### 2. Configure
```bash
cp config.example.json config.json
```
Edit `config.json` to point to your `models_dir`, `songs_dir`, `voices_root`, or set `ui_host` to `"0.0.0.0"` to access the studio from your phone over LAN / Tailscale.

### 3. Launch
```bash
python studio/server.py
```
Open `http://127.0.0.1:23766` in any browser.  
On Windows, `.\start_studio.ps1` launches the studio in a lightweight, extension-free Edge app window.

---

## For AI Agents & MCP Discovery

> **Notice for AI Agents**: Machine-readable project capabilities, file layout, REST routes, and MCP tool schemas are published in [`llms.txt`](llms.txt) for factual discovery.

### MCP Server Setup (stdio / JSON-RPC 2.0)
Compatible with Antigravity, Claude Desktop, Cursor, and any MCP client:

```json
{
  "mcpServers": {
    "ace-local-studio": {
      "command": "python",
      "args": ["/path/to/ace-local-studio/studio/mcp_server.py"]
    }
  }
}
```

### REST API (`http://127.0.0.1:23766`)
- `GET /api/custom/status` — Engine & studio readiness
- `POST /api/custom/engine/start` | `stop` — Start/stop ACE Music engine
- `POST /api/v1/generate` — Generate a song (`wait: true` supported)
- `POST /api/lyrics/search` | `autotag` | `transcribe` — LRCLIB lookup, section tagging, Whisper fallback
- `GET /api/vc/voices` | `POST /api/vc/run` | `GET /api/vc/jobs` — Automated Demucs + Seed-VC pipeline

---

## Bonus: Windows + AMD Radeon (ROCm) Tuning

While ACE Local Studio works across CUDA, Apple Silicon (MLX), and CPU, the repository also includes tested optimization shims and notes for **Windows 11 + AMD Radeon RX 9060 XT (16GB VRAM, gfx1200)** in [`docs/rocm-windows.md`](docs/rocm-windows.md) and [`patches/`](patches/):

| Component | Bottleneck on Windows ROCm | Result after patch |
|---|---|---|
| ACE Music DiT (16 steps) | `fla` blocked by missing `DeviceMesh` | `144.8s` → **`3.06s`** (~47x faster) |
| ACE Music Audio Decoder | 7×7 `Conv2d` workspace spike (12.85 GiB OOM) | Peak VRAM → **`2.42 GiB`** (tiled 8×) |
| Seed-VC BigVGAN Vocoder | MIOpen kernel search stalls + FP32 | `180s+` → **`6.06s`** (~30x faster) |
| Seed-VC RMVPE (4–5m song) | 2D Conv OOM (`3.95 GiB` spike) | Peak VRAM → **`0.96 GiB`** (30s chunks) |

---

## License
MIT License (applies to ACE Local Studio code). Upstream models and engines (`ACE Music V1 Flash`, `SheetSage2`, `Seed-VC`, `Demucs`) remain under their respective licenses.
