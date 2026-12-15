"""LRCLIB lyrics search + Whisper transcription + automatic [verse]/[chorus] section tagging."""

from __future__ import annotations

import json
import re
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent


def clean_track_query(raw: str) -> str:
    s = Path(raw).stem if re.search(r"\.(mp3|wav|flac|m4a|ogg)$", raw, re.I) else raw
    s = re.sub(r"^\s*\d{1,3}[\s._\-]+", "", s)
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s or raw.strip()


def _norm(text: str) -> str:
    return re.sub(r"[\s　、。,.!?！？「」『』()（）\-~〜・]+", "", text).lower()


def _bigrams(s: str) -> set[str]:
    if len(s) < 2:
        return {s} if s else set()
    return {s[i : i + 2] for i in range(len(s) - 1)}


def _similarity(a: str, b: str) -> float:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    if na == nb or na in nb or nb in na:
        return 1.0
    ba, bb = _bigrams(na), _bigrams(nb)
    return len(ba & bb) / len(ba | bb) if (ba and bb) else 0.0


def _blocks_from_lrc(synced_lrc: str) -> list[list[str]]:
    entries: list[tuple[float, str]] = []
    pat = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)")
    for line in synced_lrc.splitlines():
        m = pat.match(line.strip())
        if not m:
            continue
        sec = int(m.group(1)) * 60 + float(m.group(2))
        txt = m.group(3).strip()
        if txt:
            entries.append((sec, txt))
    if not entries:
        return []
    blocks: list[list[str]] = [[entries[0][1]]]
    for i in range(1, len(entries)):
        if entries[i][0] - entries[i - 1][0] >= 5.0 or len(blocks[-1]) >= 8:
            blocks.append([entries[i][1]])
        else:
            blocks[-1].append(entries[i][1])
    return blocks


def _blocks_from_plain(plain: str) -> list[list[str]]:
    blocks: list[list[str]] = []
    cur: list[str] = []
    for ln in (ln.strip() for ln in plain.replace("\r\n", "\n").split("\n")):
        if not ln:
            if cur:
                blocks.append(cur)
                cur = []
        else:
            cur.append(ln)
    if cur:
        blocks.append(cur)
    if len(blocks) == 1 and len(blocks[0]) > 6:
        lines = blocks[0]
        blocks = [lines[i : i + 4] for i in range(0, len(lines), 4)]
    return blocks


def auto_tag_lyrics(plain: str, synced_lrc: str | None = None) -> str:
    text = (plain or "").strip()
    if not text and not synced_lrc:
        return ""
    if re.search(r"^\s*\[(verse|chorus|pre-chorus|bridge|intro|outro)\b", text, re.I | re.M):
        return text

    blocks = _blocks_from_plain(text) if text else []
    if len(blocks) <= 2 and synced_lrc:
        lrc_blocks = _blocks_from_lrc(synced_lrc)
        if len(lrc_blocks) > len(blocks):
            blocks = lrc_blocks

    n = len(blocks)
    if n == 0:
        return text
    if n == 1:
        return "[verse]\n" + "\n".join(blocks[0])

    joined = ["\n".join(b) for b in blocks]
    repeat_counts = [sum(1 for j in range(n) if i != j and _similarity(joined[i], joined[j]) >= 0.42) for i in range(n)]
    is_chorus = [c >= 1 for c in repeat_counts]
    if all(is_chorus):
        mx = max(repeat_counts)
        is_chorus = [c == mx for c in repeat_counts]

    tags = [""] * n
    if any(is_chorus):
        first_c = is_chorus.index(True)
        last_c = n - 1 - is_chorus[::-1].index(True)
        verse_num = 1
        for i in range(n):
            if is_chorus[i]:
                tags[i] = "[chorus]"
            elif i < first_c:
                if i == first_c - 1 and first_c >= 2:
                    tags[i] = "[pre-chorus]"
                else:
                    tags[i] = f"[verse {verse_num}]"
                    verse_num += 1
            elif i > last_c:
                tags[i] = "[outro]" if len(blocks[i]) <= 4 else "[bridge]"
            else:
                if i == last_c - 1 and i >= int(n * 0.55):
                    tags[i] = "[bridge]"
                elif i + 1 < n and is_chorus[i + 1] and i > first_c + 1 and not is_chorus[i - 1]:
                    tags[i] = "[pre-chorus]"
                else:
                    tags[i] = f"[verse {verse_num}]"
                    verse_num += 1
    else:
        for i in range(n):
            ratio = i / max(1, n - 1)
            if i == 0:
                tags[i] = "[verse 1]"
            elif i == n - 1 and len(blocks[i]) <= 3:
                tags[i] = "[outro]"
            elif 0.25 <= ratio <= 0.45 or 0.72 <= ratio <= 0.95:
                tags[i] = "[chorus]"
            elif 0.55 <= ratio < 0.72:
                tags[i] = "[bridge]"
            else:
                tags[i] = "[verse 2]" if i > 1 else "[pre-chorus]"

    return "\n\n".join(f"{tags[i]}\n{joined[i]}" for i in range(n))


def search_lrclib(query: str, duration: float | None = None, limit: int = 5) -> list[dict[str, Any]]:
    q = clean_track_query(query)
    if not q:
        return []
    url = "https://lrclib.net/api/search?q=" + urllib.parse.quote(q)
    req = urllib.request.Request(url, headers={"User-Agent": "ACE-Local-Studio/1.0"})
    with urllib.request.urlopen(req, timeout=10.0) as r:
        items = json.loads(r.read().decode("utf-8"))

    results = []
    for it in items:
        plain = (it.get("plainLyrics") or "").strip()
        synced = (it.get("syncedLyrics") or "").strip()
        if not plain and not synced:
            continue
        dur = it.get("duration")
        diff = abs(float(dur) - float(duration)) if (dur and duration) else 9999.0
        results.append(
            {
                "id": it.get("id"),
                "track": it.get("trackName") or "",
                "artist": it.get("artistName") or "",
                "album": it.get("albumName") or "",
                "duration": dur,
                "duration_diff": round(diff, 1) if diff < 9999 else None,
                "lyrics_tagged": auto_tag_lyrics(plain, synced or None),
                "lyrics_plain": plain,
            }
        )
    if duration:
        results.sort(key=lambda x: x["duration_diff"] if x["duration_diff"] is not None else 9999.0)
    return results[:limit]


def transcribe_whisper(audio_path: Path, language: str = "japanese", python_exe: Path | None = None) -> dict[str, Any]:
    py = python_exe or (ROOT_DIR / "seedvc" / ".venv" / "Scripts" / "python.exe")
    if not py.exists():
        raise RuntimeError(f"Whisper Python environment not found: {py}")
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    script = r'''
import json, sys, librosa
from transformers import pipeline

audio_path, lang = sys.argv[1], sys.argv[2]
y, _ = librosa.load(audio_path, sr=16000, mono=True)
asr = pipeline("automatic-speech-recognition", model="openai/whisper-small", device="cpu", chunk_length_s=30, stride_length_s=5)
res = asr({"array": y, "sampling_rate": 16000}, return_timestamps=True, generate_kwargs={"language": lang, "task": "transcribe"})
chunks = [{"start": (c.get("timestamp") or (0,0))[0] or 0.0, "text": (c.get("text") or "").strip()} for c in (res.get("chunks") or []) if (c.get("text") or "").strip()]
print(json.dumps({"text": res.get("text", ""), "chunks": chunks}, ensure_ascii=False))
'''
    proc = subprocess.run([str(py), "-c", script, str(audio_path), language], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout)[-1000:])
    out_lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    data = json.loads(out_lines[-1])
    chunks = data.get("chunks") or []
    if chunks:
        synced = "\n".join(f"[{int(float(c['start'])//60):02d}:{float(c['start'])%60:05.2f}]{c['text']}" for c in chunks)
        plain = "\n".join(c["text"] for c in chunks)
        tagged = auto_tag_lyrics(plain, synced)
    else:
        plain = (data.get("text") or "").strip()
        tagged = auto_tag_lyrics(plain)
    return {"lyrics_tagged": tagged, "lyrics_plain": plain, "source": "whisper-small (cpu)"}
