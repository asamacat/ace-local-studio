# ACE Local Studio

A lightweight, dependency-free local audio workbench that integrates **ACE Music V1 Flash** (song generation), **SheetSage2** (automatic cover transcription), **LRCLIB / Whisper** (lyrics fetching & `[verse]`/`[chorus]` auto-tagging), and **Demucs + Seed-VC** (zero-shot singing voice conversion) into a single responsive web UI, REST API, and stdio MCP server.

**ACE Music V1 Flash（作曲）＋ SheetSage2（自動採譜カバー）＋ 歌詞DB／自動タグ整形 ＋ Demucs & Seed-VC（ゼロショット歌声変換）** を、1つの軽量なローカルスタジオ（PC・スマホ対応 Web UI / REST API / MCP サーバー）に統合したツールです。

---

## Features / 主な機能

- **Zero-dependency Web UI & REST API (`studio/server.py`)**: Runs on Python's standard library (~15–20 MB RAM).
- **Responsive Hardware/DAW-inspired UI (`studio/index.html`)**:
  - Desktop: Left track sidebar + unified console + persistent bottom audio player.
  - Mobile: One-handed bottom navigation (`01 Create / 02 Cover / 03 Voice / 04 Library`) + mini player.
  - Light (hardware matte) & Dark (DAW matte) theme switcher.
- **01 Create**: ACE Music V1 Flash generation with language-filtered (`ja` / `en` / `instrumental`) random prompts & preset library.
- **02 Arrange Cover**: Upload any `.mp3`/`.wav`/`.flac` or pick a library song -> auto-transcribe via `SheetSage2` -> re-arrange with any style/voice text prompt.
  - Built-in **LRCLIB lyrics search** + **Whisper fallback** + automatic `[verse]` / `[pre-chorus]` / `[chorus]` / `[bridge]` / `[outro]` tagging.
- **03 Voice Conversion**: Automated `Demucs (htdemucs)` vocal separation -> `Seed-VC` (`--f0-condition True`) singing voice conversion -> `FFmpeg` remix. Auto-scans your local voice samples folder.
- **MCP Server (`studio/mcp_server.py`)**: Zero-dependency JSON-RPC 2.0 stdio MCP server for AI agents (Antigravity, Claude Desktop, Cursor, etc.).

---

## Quick Start / 使い方

### 1. Prerequisites
- Python 3.10+ (standard library only for the studio UI & MCP server)
- [ACE Music V1 Flash](https://github.com/ACE-Music/ACE-Music-V1-Flash) installed and runnable (`acemusic serve --port 23765`)
- `ffmpeg` in `PATH`
- *(Optional for Arrange Cover)* [SheetSage2](https://huggingface.co/m-a-p/SheetSage2) + `MERT-v2-FullSong`
- *(Optional for Voice Conversion)* [Seed-VC](https://github.com/Plachtaa/seed-vc) + `demucs` in `seedvc/.venv`

### 2. Configure
```bash
cp config.example.json config.json
```
Edit `config.json` to set `voices_root`, `models_dir`, `songs_dir`, or `ui_host` (`0.0.0.0` for LAN / mobile / Tailscale access).

### 3. Run
```bash
python studio/server.py
```
Open `http://127.0.0.1:23766` in your browser.
On Windows, you can also run `.\start_studio.ps1` to launch the studio in a lightweight, extension-free Edge app window.

---

## REST API (`http://127.0.0.1:23766`)
- `GET /api/custom/status` — Engine & studio readiness
- `POST /api/custom/engine/start` / `stop` — Start/stop ACE Music engine to free VRAM/RAM
- `POST /api/v1/generate` — Generate a song (`wait: true` supported)
- `POST /api/lyrics/search` / `autotag` / `transcribe` — Lyrics DB search, auto-tagging, Whisper ASR
- `GET /api/vc/voices` / `POST /api/vc/run` / `GET /api/vc/jobs` — Voice conversion pipeline
- All native ACE Music `/api/*` endpoints are transparently proxied.

## MCP Configuration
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

## Bonus: Windows + AMD Radeon (ROCm) Notes
If you run on Windows with an AMD Radeon GPU (e.g., RX 9060 XT / RDNA 4), see [docs/rocm-windows.md](docs/rocm-windows.md) and `patches/` for optimization shims and benchmarks.

## License
MIT License (applies to this studio's code only). Upstream models and engines (`ACE Music V1 Flash`, `SheetSage2`, `Seed-VC`, `Demucs`) remain under their respective licenses.
