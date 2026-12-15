"""ACE Local Studio — Lightweight Web UI & REST API Server.

Zero third-party dependencies (Python standard library only, ~15-20 MB RAM).
Integrates:
  - ACE Music V1 Flash (song generation & SheetSage2 arrange covers)
  - LRCLIB / Whisper lyrics fetching & [verse]/[chorus] auto-tagging
  - Demucs + Seed-VC zero-shot singing voice conversion pipeline
"""

from __future__ import annotations

import json
import mimetypes
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
UI_DIR = Path(__file__).resolve().parent
if str(UI_DIR) not in sys.path:
    sys.path.insert(0, str(UI_DIR))
import lyrics_helper  # noqa: E402


def _load_config() -> dict:
    cfg_path = ROOT_DIR / "config.json"
    if cfg_path.exists():
        try:
            return json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


CFG = _load_config()


def _cfg(key: str, env_key: str, default: str) -> str:
    return os.environ.get(env_key) or str(CFG.get(key) or default)


ENGINE_URL = _cfg("engine_url", "ACEMUSIC_ENGINE_URL", "http://127.0.0.1:23765").rstrip("/")
UI_HOST = _cfg("ui_host", "ACEMUSIC_UI_HOST", "127.0.0.1")
UI_PORT = int(_cfg("ui_port", "ACEMUSIC_UI_PORT", "23766"))
VOICES_ROOT = Path(_cfg("voices_root", "ACEMUSIC_VOICES_ROOT", str(ROOT_DIR / "voices")))
MODELS_DIR = Path(_cfg("models_dir", "ACEMUSIC_MODELS_DIR", str(ROOT_DIR / "models")))
SONGS_DIR = Path(_cfg("songs_dir", "ACEMUSIC_SONGS_DIR", str(ROOT_DIR / "songs")))
VC_OUTPUTS = Path(_cfg("vc_outputs_dir", "ACEMUSIC_VC_OUTPUTS_DIR", str(ROOT_DIR / "vc_outputs")))
VC_UPLOADS = VC_OUTPUTS / "_uploads"

ACE_EXE = Path(_cfg("acemusic_exe", "ACEMUSIC_EXE", str(ROOT_DIR / "bin" / ("acemusic.exe" if sys.platform == "win32" else "acemusic"))))
ACE_PY = Path(_cfg("acemusic_python", "ACEMUSIC_PYTHON", str(ROOT_DIR / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python"))))
SEEDVC_PY = Path(_cfg("seedvc_python", "ACEMUSIC_SEEDVC_PYTHON", str(ROOT_DIR / "seedvc" / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python"))))
SEEDVC_PIPELINE = ROOT_DIR / "seedvc" / "pipeline.py"


def _engine_request(method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None, timeout: float = 30.0):
    url = f"{ENGINE_URL}{path}"
    req_headers = {"User-Agent": "ACE-Local-Studio/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
    except Exception as e:
        payload = json.dumps({"error": f"エンジンに接続できません ({e})"}, ensure_ascii=False).encode("utf-8")
        return 503, {"Content-Type": "application/json; charset=utf-8"}, payload


def _start_engine_background() -> dict:
    st, _, _ = _engine_request("GET", "/api/info", timeout=1.5)
    if st == 200:
        return {"ok": True, "message": "ACE Music エンジンは既に起動しています"}
    exe = str(ACE_EXE) if ACE_EXE.exists() else "acemusic"
    env = os.environ.copy()
    if ACE_PY.exists():
        env["ACEMUSIC_PYTHON"] = str(ACE_PY)
    # Apply optional extra environment variables from config.json (e.g. ROCm tuning)
    for k, v in (CFG.get("engine_env") or {}).items():
        env[str(k)] = str(v)
    log_path = ROOT_DIR / "engine_ui.log"
    log_f = open(log_path, "ab")
    creationflags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if sys.platform == "win32" else 0
    port = urllib.parse.urlsplit(ENGINE_URL).port or 23765
    subprocess.Popen(
        [exe, "serve", "--models", str(MODELS_DIR), "--out", str(SONGS_DIR), "--port", str(port)],
        cwd=str(ROOT_DIR),
        env=env,
        stdout=log_f,
        stderr=log_f,
        creationflags=creationflags,
    )
    return {"ok": True, "message": "ACE Music エンジンを起動しました"}


def _stop_engine() -> dict:
    status, _, _ = _engine_request("POST", "/api/shutdown", b"{}", {"Content-Type": "application/json"}, timeout=5.0)
    if status in (200, 202):
        return {"ok": True, "message": "エンジンの終了をリクエストしました"}
    return {"ok": False, "message": "エンジンは既に停止しているか応答がありません"}


def _get_custom_status() -> dict:
    status, _, raw = _engine_request("GET", "/api/info", timeout=2.5)
    engine_running = status == 200
    info = {}
    if engine_running:
        try:
            info = json.loads(raw.decode("utf-8"))
        except Exception:
            info = {}
    return {
        "ui_version": "1.0-studio",
        "engine_url": ENGINE_URL,
        "engine_running": engine_running,
        "readiness": info.get("readiness", "stopped" if not engine_running else "unknown"),
        "busy": info.get("busy", False),
        "seedvc_ready": SEEDVC_PY.exists() and SEEDVC_PIPELINE.exists(),
        "voices_root": str(VOICES_ROOT),
        "info": info,
    }


def _scan_voices() -> dict:
    actors = []
    if VOICES_ROOT.exists():
        for d in sorted(VOICES_ROOT.iterdir(), key=lambda p: p.name):
            if not d.is_dir():
                continue
            samples = [
                {"name": f.name, "path": str(f)}
                for f in sorted(d.iterdir(), key=lambda p: p.name)
                if f.is_file() and f.suffix.lower() in (".mp3", ".wav", ".flac", ".m4a", ".ogg")
            ]
            if samples:
                actors.append({"name": d.name, "samples": samples})
        root_samples = [
            {"name": f.name, "path": str(f)}
            for f in sorted(VOICES_ROOT.iterdir(), key=lambda p: p.name)
            if f.is_file() and f.suffix.lower() in (".mp3", ".wav", ".flac", ".m4a", ".ogg")
        ]
        if root_samples:
            actors.insert(0, {"name": "(Root)", "samples": root_samples})
    return {"voices_root": str(VOICES_ROOT), "actors": actors}


def _list_vc_jobs() -> list[dict]:
    if not VC_OUTPUTS.exists():
        return []
    jobs = []
    for d in sorted(VC_OUTPUTS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not d.is_dir() or d.name.startswith("_"):
            continue
        st_file = d / "status.json"
        if st_file.exists():
            try:
                data = json.loads(st_file.read_text(encoding="utf-8"))
                data["id"] = d.name
                jobs.append(data)
            except Exception:
                pass
    return jobs[:30]


def _start_vc_job(req: dict) -> tuple[int, dict]:
    if not SEEDVC_PY.exists() or not SEEDVC_PIPELINE.exists():
        return 503, {"error": "Seed-VC 環境がセットアップされていません"}

    voice_path = (req.get("voice_path") or "").strip()
    if not voice_path or not Path(voice_path).exists():
        return 400, {"error": "有効な声サンプル (voice_path) を選択してください"}

    VC_OUTPUTS.mkdir(parents=True, exist_ok=True)
    job_id = time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
    job_dir = VC_OUTPUTS / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    song_path = (req.get("song_path") or "").strip()
    session_id = (req.get("song_session_id") or "").strip()
    if session_id and not song_path:
        code, _, audio_bytes = _engine_request("GET", f"/api/sessions/{session_id}/flac", timeout=60.0)
        if code != 200 or not audio_bytes:
            return 400, {"error": f"ACE Music から曲 (ID: {session_id}) を取得できませんでした (HTTP {code})"}
        dst = job_dir / f"source_{session_id[:8]}.flac"
        dst.write_bytes(audio_bytes)
        song_path = str(dst)

    if not song_path or not Path(song_path).exists():
        return 400, {"error": "変換元の曲を指定してください"}

    if req.get("stop_engine_first", False):
        _stop_engine()
        time.sleep(1.5)

    init_state = {
        "id": job_id,
        "status": "running",
        "stage": "starting",
        "message": "声変換プロセスを起動中...",
        "song": song_path,
        "voice": voice_path,
        "voice_name": Path(voice_path).name,
        "song_name": req.get("song_label") or Path(song_path).name,
        "started_at": time.time(),
        "files": {},
    }
    (job_dir / "status.json").write_text(json.dumps(init_state, ensure_ascii=False, indent=2), encoding="utf-8")

    cmd = [
        str(SEEDVC_PY),
        str(SEEDVC_PIPELINE),
        "--song", song_path,
        "--voice", voice_path,
        "--out-dir", str(job_dir),
        "--steps", str(int(req.get("steps", 25))),
        "--semi-tone-shift", str(int(req.get("semi_tone_shift", 0))),
        "--auto-f0-adjust", "true" if req.get("auto_f0_adjust", True) else "false",
        "--vocal-gain-db", str(float(req.get("vocal_gain_db", 1.0))),
        "--inst-gain-db", str(float(req.get("inst_gain_db", 0.0))),
    ]
    env = os.environ.copy()
    for k, v in (CFG.get("seedvc_env") or {}).items():
        env[str(k)] = str(v)
    creationflags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if sys.platform == "win32" else 0
    log_f = open(job_dir / "pipeline.log", "wb")
    subprocess.Popen(cmd, cwd=str(ROOT_DIR), env=env, stdout=log_f, stderr=log_f, creationflags=creationflags)
    return 202, init_state


class StudioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        pass

    def _send_json(self, code: int, obj: object) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _send_bytes(self, code: int, content_type: str, data: bytes, extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        if extra_headers:
            for k, v in extra_headers.items():
                if k.lower() not in ("content-length", "content-type", "transfer-encoding", "connection", "access-control-allow-origin"):
                    self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, file_path: Path) -> None:
        if not file_path.exists() or not file_path.is_file():
            self._send_json(404, {"error": "File not found"})
            return
        ct = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        self._send_bytes(200, ct, file_path.read_bytes())

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Filename, X-Workspace")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            self._send_file(UI_DIR / "index.html")
            return

        if path == "/api/custom/status":
            self._send_json(200, _get_custom_status())
            return

        if path == "/examples.json":
            code, _, body = _engine_request("GET", "/examples.json", timeout=15.0)
            if code == 200:
                try:
                    items = json.loads(body.decode("utf-8"))
                    allowed = set(CFG.get("example_languages") or ["ja", "en", "instrumental"])
                    filtered = [x for x in items if (x.get("language") or "").lower() in allowed]
                    self._send_json(200, filtered)
                    return
                except Exception:
                    pass
            self._send_bytes(code, "application/json; charset=utf-8", body)
            return

        if path == "/api/vc/voices":
            self._send_json(200, _scan_voices())
            return

        if path == "/api/vc/voice-audio":
            raw_p = (qs.get("path") or [""])[0]
            try:
                target = Path(raw_p).resolve()
                if VOICES_ROOT.resolve() not in target.parents:
                    self._send_json(403, {"error": "Access denied"})
                    return
                self._send_file(target)
            except Exception:
                self._send_json(400, {"error": "Invalid path"})
            return

        if path == "/api/vc/jobs":
            self._send_json(200, {"jobs": _list_vc_jobs()})
            return

        if path.startswith("/api/vc/jobs/"):
            parts = path[len("/api/vc/jobs/"):].split("/")
            job_id = parts[0]
            job_dir = (VC_OUTPUTS / job_id).resolve()
            if VC_OUTPUTS.resolve() not in job_dir.parents or not job_dir.exists():
                self._send_json(404, {"error": "Job not found"})
                return
            if len(parts) == 1:
                st = job_dir / "status.json"
                if not st.exists():
                    self._send_json(404, {"error": "Status not found"})
                    return
                data = json.loads(st.read_text(encoding="utf-8"))
                data["id"] = job_id
                self._send_json(200, data)
                return
            if len(parts) == 3 and parts[1] == "file":
                self._send_file(job_dir / Path(parts[2]).name)
                return

        if path.startswith("/api/"):
            code, hdrs, body = _engine_request("GET", self.path, timeout=60.0)
            ct = hdrs.get("Content-Type") or hdrs.get("content-type") or "application/octet-stream"
            self._send_bytes(code, ct, body, hdrs)
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw_body = self.rfile.read(length) if length > 0 else b""

        if path == "/api/custom/engine/start":
            self._send_json(202, _start_engine_background())
            return

        if path == "/api/custom/engine/stop":
            self._send_json(200, _stop_engine())
            return

        if path == "/api/lyrics/search":
            req_json = json.loads(raw_body.decode("utf-8") or "{}")
            query = (req_json.get("query") or "").strip()
            duration = req_json.get("duration")
            sid = (req_json.get("session_id") or "").strip()
            if sid and (not query or not duration):
                sess_file = SONGS_DIR / "versions" / sid / "session.json"
                if sess_file.exists():
                    try:
                        sdata = json.loads(sess_file.read_text(encoding="utf-8"))
                        if not query:
                            query = (sdata.get("options") or {}).get("upload") or (sdata.get("song") or {}).get("title") or ""
                        if not duration and sdata.get("samples"):
                            duration = float(sdata["samples"]) / 48000.0
                    except Exception:
                        pass
            if not query:
                self._send_json(400, {"error": "検索する曲名を入力するか、曲を選択してください"})
                return
            try:
                hits = lyrics_helper.search_lrclib(query, duration=duration, limit=8)
                self._send_json(200, {"query": lyrics_helper.clean_track_query(query), "results": hits})
            except Exception as e:
                self._send_json(502, {"error": f"歌詞DB検索に失敗しました: {e}"})
            return

        if path == "/api/lyrics/autotag":
            req_json = json.loads(raw_body.decode("utf-8") or "{}")
            self._send_json(200, {"lyrics_tagged": lyrics_helper.auto_tag_lyrics(req_json.get("lyrics") or "")})
            return

        if path == "/api/lyrics/transcribe":
            req_json = json.loads(raw_body.decode("utf-8") or "{}")
            sid = (req_json.get("session_id") or "").strip()
            if not sid:
                self._send_json(400, {"error": "曲 (session_id) を選択してください"})
                return
            code, _, audio_bytes = _engine_request("GET", f"/api/sessions/{sid}/flac", timeout=60.0)
            if code != 200 or not audio_bytes:
                self._send_json(400, {"error": f"音声を取得できませんでした (HTTP {code})"})
                return
            tmp_dir = VC_OUTPUTS / "_tmp_asr"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp_audio = tmp_dir / f"{sid[:8]}.flac"
            tmp_audio.write_bytes(audio_bytes)
            try:
                res = lyrics_helper.transcribe_whisper(tmp_audio, language=req_json.get("language") or "japanese", python_exe=SEEDVC_PY)
                self._send_json(200, res)
            except Exception as e:
                self._send_json(500, {"error": f"文字起こしに失敗しました: {e}"})
            return

        if path == "/api/vc/upload-song":
            VC_UPLOADS.mkdir(parents=True, exist_ok=True)
            raw_name = urllib.parse.unquote(self.headers.get("X-Filename") or "uploaded.mp3")
            ext = Path(raw_name).suffix.lower()
            if ext not in (".mp3", ".wav", ".flac", ".m4a", ".ogg"):
                ext = ".mp3"
            dst = VC_UPLOADS / f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}{ext}"
            dst.write_bytes(raw_body)
            self._send_json(200, {"ok": True, "path": str(dst), "name": raw_name})
            return

        if path == "/api/vc/run":
            req_json = json.loads(raw_body.decode("utf-8") or "{}")
            code, res = _start_vc_job(req_json)
            self._send_json(code, res)
            return

        if path == "/api/v1/generate":
            req_json = json.loads(raw_body.decode("utf-8") or "{}")
            payload = {"caption": req_json.get("caption") or req_json.get("prompt") or "", "lyrics": req_json.get("lyrics", "")}
            if not payload["caption"]:
                self._send_json(400, {"error": "caption は必須です"})
                return
            for k in ("duration", "seed", "abc", "bpm", "keyscale", "timesignature", "streaming"):
                if k in req_json and req_json[k] not in (None, ""):
                    payload[k] = req_json[k]
            wait = bool(req_json.get("wait", False))
            code, _, resp_bytes = _engine_request("POST", "/api/sessions", json.dumps(payload, ensure_ascii=False).encode("utf-8"), {"Content-Type": "application/json"}, timeout=30.0)
            if code not in (200, 201, 202):
                self._send_bytes(code, "application/json; charset=utf-8", resp_bytes)
                return
            created = json.loads(resp_bytes.decode("utf-8"))
            sid = created.get("id")
            if wait and sid:
                deadline = time.time() + float(req_json.get("timeout", 600))
                while time.time() < deadline:
                    sc, _, sb = _engine_request("GET", f"/api/sessions/{sid}", timeout=10.0)
                    if sc == 200:
                        created = json.loads(sb.decode("utf-8"))
                        if created.get("status") in ("complete", "failed", "stopped"):
                            break
                    time.sleep(2.0)
            created["audio_urls"] = {ext: f"http://{UI_HOST}:{UI_PORT}/api/sessions/{sid}/{ext}" for ext in ("flac", "mp3", "wav")}
            self._send_json(200 if not wait or created.get("status") == "complete" else 500, created)
            return

        if path.startswith("/api/"):
            fwd_headers = {h: self.headers.get(h) for h in ("Content-Type", "X-Filename", "X-Workspace") if self.headers.get(h)}
            code, hdrs, body = _engine_request("POST", self.path, raw_body, fwd_headers, timeout=300.0)
            ct = hdrs.get("Content-Type") or hdrs.get("content-type") or "application/json; charset=utf-8"
            self._send_bytes(code, ct, body, hdrs)
            return

        self._send_json(404, {"error": "Not found"})


def main() -> None:
    server = ThreadingHTTPServer((UI_HOST, UI_PORT), StudioHandler)
    print(f"ACE Local Studio running at http://{UI_HOST}:{UI_PORT} (engine: {ENGINE_URL})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
