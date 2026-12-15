"""ACE Local Studio — Lightweight stdio MCP Server (JSON-RPC 2.0, zero external dependencies)."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ENGINE_URL = os.environ.get("ACEMUSIC_ENGINE_URL", "http://127.0.0.1:23765").rstrip("/")
UI_URL = os.environ.get("ACEMUSIC_UI_URL", "http://127.0.0.1:23766").rstrip("/")
SERVER_INFO = {"name": "ace-local-studio", "version": "1.0.0"}

TOOLS = [
    {"name": "acemusic_status", "description": "Check ACE Music engine and studio status.", "inputSchema": {"type": "object", "properties": {}}},
    {
        "name": "acemusic_control_service",
        "description": "Start or stop the ACE Music engine (stop frees GPU/RAM).",
        "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["start", "stop"]}}, "required": ["action"]},
    },
    {
        "name": "acemusic_generate",
        "description": "Generate a song from style caption and optional lyrics.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "caption": {"type": "string"},
                "lyrics": {"type": "string", "default": ""},
                "duration": {"type": "number", "default": 30},
                "seed": {"type": "integer"},
                "abc": {"type": "boolean", "default": False},
                "wait": {"type": "boolean", "default": True},
                "save_path": {"type": "string"},
            },
            "required": ["caption"],
        },
    },
    {"name": "acemusic_list_songs", "description": "List generated songs in the library.", "inputSchema": {"type": "object", "properties": {"query": {"type": "string", "default": ""}}}},
    {"name": "acemusic_download_song", "description": "Save a generated song (.flac/.mp3/.wav) to disk.", "inputSchema": {"type": "object", "properties": {"session_id": {"type": "string"}, "save_path": {"type": "string"}}, "required": ["session_id", "save_path"]}},
    {"name": "acemusic_list_voices", "description": "List voice samples available for Seed-VC conversion.", "inputSchema": {"type": "object", "properties": {}}},
    {
        "name": "acemusic_voice_convert",
        "description": "Run Demucs vocal separation -> Seed-VC singing voice conversion -> FFmpeg mix.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "song_session_id": {"type": "string"},
                "song_path": {"type": "string"},
                "voice_path": {"type": "string"},
                "steps": {"type": "integer", "default": 25},
                "semi_tone_shift": {"type": "integer", "default": 0},
                "auto_f0_adjust": {"type": "boolean", "default": True},
                "wait": {"type": "boolean", "default": True},
            },
            "required": ["voice_path"],
        },
    },
]


def _http_json(base: str, method: str, path: str, body: dict | None = None, timeout: float = 30.0) -> tuple[int, Any]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"User-Agent": "ACE-Local-Studio-MCP/1.0"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode("utf-8"))
        except Exception:
            return e.code, {"error": raw.decode("utf-8", errors="replace")}
    except Exception as e:
        return 503, {"error": str(e)}


def _download_audio(session_id: str, save_path: str) -> dict:
    dst = Path(save_path)
    ext = dst.suffix.lower().lstrip(".")
    if ext not in ("flac", "mp3", "wav"):
        ext = "flac"
        dst = dst.with_suffix(".flac")
    dst.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(f"{ENGINE_URL}/api/sessions/{session_id}/{ext}", headers={"User-Agent": "ACE-Local-Studio-MCP/1.0"})
    with urllib.request.urlopen(req, timeout=60.0) as r:
        dst.write_bytes(r.read())
    return {"saved": str(dst), "bytes": dst.stat().st_size, "format": ext}


def _call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "acemusic_status":
        _, data = _http_json(UI_URL, "GET", "/api/custom/status", timeout=5.0)
        return data
    if name == "acemusic_control_service":
        action = args["action"]
        _, data = _http_json(UI_URL, "POST", f"/api/custom/engine/{action}", {}, timeout=10.0)
        return data
    if name == "acemusic_generate":
        payload = {k: args[k] for k in ("caption", "lyrics", "duration", "seed", "abc", "wait") if k in args}
        code, data = _http_json(UI_URL, "POST", "/api/v1/generate", payload, timeout=620.0)
        if code == 200 and data.get("status") == "complete" and args.get("save_path"):
            data["file"] = _download_audio(data["id"], args["save_path"])
        return data
    if name == "acemusic_list_songs":
        _, data = _http_json(ENGINE_URL, "GET", f"/api/sessions?sort=newest&q={args.get('query', '')}", timeout=10.0)
        return data
    if name == "acemusic_download_song":
        return _download_audio(args["session_id"], args["save_path"])
    if name == "acemusic_list_voices":
        _, data = _http_json(UI_URL, "GET", "/api/vc/voices", timeout=10.0)
        return data
    if name == "acemusic_voice_convert":
        payload = {
            "song_session_id": args.get("song_session_id"),
            "song_path": args.get("song_path"),
            "voice_path": args["voice_path"],
            "steps": args.get("steps", 25),
            "semi_tone_shift": args.get("semi_tone_shift", 0),
            "auto_f0_adjust": args.get("auto_f0_adjust", True),
            "stop_engine_first": True,
        }
        code, job = _http_json(UI_URL, "POST", "/api/vc/run", payload, timeout=30.0)
        jid = job.get("id")
        if code not in (200, 202) or not args.get("wait", True) or not jid:
            return job
        deadline = time.time() + 600.0
        state = job
        while time.time() < deadline:
            sc, st = _http_json(UI_URL, "GET", f"/api/vc/jobs/{jid}", timeout=10.0)
            if sc == 200:
                state = st
                if state.get("status") in ("complete", "failed"):
                    break
            time.sleep(3.0)
        return state
    return {"error": f"Unknown tool: {name}"}


def _write(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        method, req_id, params = req.get("method"), req.get("id"), req.get("params") or {}
        if method == "initialize":
            _write({"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": params.get("protocolVersion", "2024-11-05"), "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO}})
        elif method == "notifications/initialized":
            continue
        elif method == "ping":
            _write({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            _write({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            try:
                out = _call_tool(params.get("name", ""), params.get("arguments") or {})
                _write({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}], "isError": isinstance(out, dict) and "error" in out}})
            except Exception as e:
                _write({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True}})
        elif req_id is not None:
            _write({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})


if __name__ == "__main__":
    main()
