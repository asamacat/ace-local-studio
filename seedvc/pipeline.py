"""Automated singing voice conversion pipeline: Demucs separation -> Seed-VC -> FFmpeg mix."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SEEDVC_DIR = Path(__file__).resolve().parent
SEEDVC_REPO = SEEDVC_DIR / "repo"


def _write_status(status_path: Path, state: dict) -> None:
    state["updated_at"] = time.time()
    status_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-1500:]
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd[:4])}\n{tail}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--song", required=True)
    ap.add_argument("--voice", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--steps", type=int, default=25)
    ap.add_argument("--semi-tone-shift", type=int, default=0)
    ap.add_argument("--auto-f0-adjust", type=str, default="true")
    ap.add_argument("--vocal-gain-db", type=float, default=1.0)
    ap.add_argument("--inst-gain-db", type=float, default=0.0)
    ap.add_argument("--device", type=str, default="auto", help="cuda / cpu / auto")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    status_path = out_dir / "status.json"
    t_start = time.time()

    state: dict = {
        "status": "running",
        "stage": "init",
        "message": "初期化中...",
        "song": str(Path(args.song).resolve()),
        "voice": str(Path(args.voice).resolve()),
        "started_at": t_start,
        "files": {},
    }
    _write_status(status_path, state)

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    py = sys.executable

    try:
        song_path = Path(args.song).resolve()
        voice_path = Path(args.voice).resolve()
        if not song_path.exists():
            raise FileNotFoundError(f"Song not found: {song_path}")
        if not voice_path.exists():
            raise FileNotFoundError(f"Voice sample not found: {voice_path}")

        device = args.device
        if device == "auto":
            import torch
            device = "cuda" if torch.cuda.is_available() else "cpu"

        state["stage"] = "prepare"
        state["message"] = "音声を前処理中 (FFmpeg)..."
        _write_status(status_path, state)

        ref_wav = out_dir / "ref_voice.wav"
        _run(["ffmpeg", "-y", "-i", str(voice_path), "-af", "silenceremove=start_periods=1:start_silence=0.1:start_threshold=-45dB", "-t", "12", "-ar", "44100", "-ac", "1", str(ref_wav)], env=env)
        song_wav = out_dir / "input_song.wav"
        _run(["ffmpeg", "-y", "-i", str(song_path), "-ar", "44100", "-ac", "2", str(song_wav)], env=env)

        state["stage"] = "separate"
        state["message"] = f"1/3 ボーカル分離中 (Demucs / {device})..."
        _write_status(status_path, state)
        t1 = time.time()

        demucs_out = out_dir / "demucs"
        demucs_env = env.copy()
        demucs_env.setdefault("SEEDVC_DISABLE_MIOPEN", "1")
        _run([py, "-m", "demucs.separate", "--two-stems=vocals", "-n", "htdemucs", "-d", device, "-o", str(demucs_out), str(song_wav)], env=demucs_env)
        stem_dir = demucs_out / "htdemucs" / song_wav.stem
        vocals_wav, no_vocals_wav = stem_dir / "vocals.wav", stem_dir / "no_vocals.wav"
        state["separate_sec"] = round(time.time() - t1, 1)

        state["stage"] = "convert"
        state["message"] = f"2/3 Seed-VC 歌声変換中 (steps={args.steps}, shift={args.semi_tone_shift})..."
        _write_status(status_path, state)
        t2 = time.time()

        vc_out = out_dir / "vc"
        vc_out.mkdir(exist_ok=True)
        auto_f0 = "True" if args.auto_f0_adjust.lower() in ("1", "true", "yes") else "False"
        _run(
            [
                py, str(SEEDVC_REPO / "inference.py"),
                "--source", str(vocals_wav),
                "--target", str(ref_wav),
                "--output", str(vc_out),
                "--diffusion-steps", str(args.steps),
                "--f0-condition", "True",
                "--auto-f0-adjust", auto_f0,
                "--semi-tone-shift", str(args.semi_tone_shift),
                "--fp16", "True" if device == "cuda" else "False",
            ],
            cwd=SEEDVC_REPO,
            env=env,
        )
        vc_wavs = sorted(vc_out.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not vc_wavs:
            raise FileNotFoundError(f"Seed-VC output not found in {vc_out}")
        converted_vocal = vc_wavs[0]
        state["convert_sec"] = round(time.time() - t2, 1)

        state["stage"] = "mix"
        state["message"] = "3/3 変換ボーカルと伴奏をミックス中..."
        _write_status(status_path, state)
        t3 = time.time()

        final_flac, final_mp3 = out_dir / "final_mix.flac", out_dir / "final_mix.mp3"
        vocals_orig_mp3, vocals_vc_mp3, inst_mp3 = out_dir / "vocals_orig.mp3", out_dir / "vocals_vc.mp3", out_dir / "instrumental.mp3"
        flt = (
            f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume={args.vocal_gain_db}dB[v];"
            f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={args.inst_gain_db}dB[i];"
            f"[v][i]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.98[out]"
        )
        _run(["ffmpeg", "-y", "-i", str(converted_vocal), "-i", str(no_vocals_wav), "-filter_complex", flt, "-map", "[out]", str(final_flac)], env=env)
        _run(["ffmpeg", "-y", "-i", str(final_flac), "-b:a", "192k", str(final_mp3)], env=env)
        _run(["ffmpeg", "-y", "-i", str(vocals_wav), "-b:a", "160k", str(vocals_orig_mp3)], env=env)
        _run(["ffmpeg", "-y", "-i", str(converted_vocal), "-b:a", "160k", str(vocals_vc_mp3)], env=env)
        _run(["ffmpeg", "-y", "-i", str(no_vocals_wav), "-b:a", "160k", str(inst_mp3)], env=env)

        state["mix_sec"] = round(time.time() - t3, 1)
        state["total_sec"] = round(time.time() - t_start, 1)
        state["status"] = "complete"
        state["stage"] = "done"
        state["message"] = f"完了 ({state['total_sec']}s)"
        state["files"] = {
            "final_mix_flac": final_flac.name,
            "final_mix_mp3": final_mp3.name,
            "vocals_vc_mp3": vocals_vc_mp3.name,
            "vocals_orig_mp3": vocals_orig_mp3.name,
            "instrumental_mp3": inst_mp3.name,
        }
        _write_status(status_path, state)
        print(json.dumps(state, ensure_ascii=False))
    except Exception as e:
        state["status"] = "failed"
        state["message"] = str(e)
        state["total_sec"] = round(time.time() - t_start, 1)
        _write_status(status_path, state)
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
