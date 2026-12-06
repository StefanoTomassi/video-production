#!/usr/bin/env python3
"""Montaggio del video dimostrativo di HIVE tramite ffmpeg.

Pipeline in tre passaggi:
  1. per ogni scena: ritaglio (take), normalizzazione a 1920x1080 a 30 fps e
     sovrimpressioni testuali con dissolvenza;
  2. concatenazione con transizioni xfade del cartello iniziale, delle scene e
     del cartello finale, con traccia musicale (fade in/out e volume);
  3. esportazione web a 720p per il README GitHub.

Uso:
    python postprod.py [--config config.json] [--dry-run] [--keep-work]
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import render_utils  # noqa: E402


def die(msg):
    raise SystemExit(f"ERRORE: {msg}")


def load_config(path: Path) -> dict:
    if not path.is_file():
        die(f"file di configurazione non trovato: {path}")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except json.JSONDecodeError as exc:
        die(f"config non valido ({path}): {exc}")


def resolve(base: Path, value) -> Path:
    p = Path(value)
    return p if p.is_absolute() else base / p


def run_tool(cmd, dry, label):
    printable = " ".join(str(c) for c in cmd)
    if len(printable) > 500:
        printable = printable[:500] + " ...[troncato]"
    print(f"\n[{label}] {printable}")
    if dry:
        return
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-15:]
        die(f"{label} ha fallito. Ultime righe di stderr:\n" + "\n".join(tail))


def probe_duration(ffprobe, media: Path) -> float:
    cmd = [
        str(ffprobe), "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", str(media),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        die(f"ffprobe ha fallito su {media}: {(proc.stderr or '').strip()}")
    return float(proc.stdout.strip())


def take_duration(scene) -> float | None:
    take = scene.get("take")
    if take:
        return float(take["end"]) - float(take["start"])
    return None


# ---------------------------------------------------------------- Passaggio 1

def build_scene_command(cfg, base_dir, scene, overlay_dir, work_dir, ffmpeg):
    out_cfg = cfg["output"]
    w, h, fps = out_cfg["width"], out_cfg["height"], out_cfg["fps"]
    fade = float(cfg["transition"].get("overlay_fade", 0.5))
    style = cfg["style"]

    src = resolve(base_dir, scene["file"])
    inputs = []
    take = scene.get("take")
    if take:
        inputs += ["-ss", str(take["start"]), "-t", str(take["end"] - take["start"])]
    inputs += ["-i", str(src)]

    overlays = scene.get("overlays", [])
    for i, ov in enumerate(overlays):
        png = overlay_dir / f"{scene['id']}_{i:02d}.png"
        render_utils.render_overlay(png, ov["text"], style)
        inputs += ["-loop", "1", "-i", str(png)]

    parts = [
        f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p[base]"
    ]
    prev = "base"
    ov_cfg = style["overlay"]
    x = int(ov_cfg["margin_x"])
    y_expr = f"main_h-overlay_h-{int(ov_cfg['margin_bottom'])}"
    for i, ov in enumerate(overlays):
        st, en = float(ov["start"]), float(ov["end"])
        f_in = min(fade, max(st, 0.05))
        f_out = min(fade, max(en - st - f_in, 0.05))
        parts.append(
            f"[{i + 1}:v]format=rgba,"
            f"fade=t=in:st={st:.3f}:d={f_in:.3f}:alpha=1,"
            f"fade=t=out:st={en - f_out:.3f}:d={f_out:.3f}:alpha=1[ov{i}]"
        )
        nxt = f"v{i}"
        parts.append(
            f"[{prev}][ov{i}]overlay=x={x}:y={y_expr}:"
            f"enable='between(t,{st:.3f},{en:.3f})'[{nxt}]"
        )
        prev = nxt

    out = work_dir / f"{scene['id']}.mp4"
    cmd = [
        str(ffmpeg), "-y", *inputs,
        "-filter_complex", ";".join(parts),
        "-map", f"[{prev}]", "-an",
        "-c:v", "libx264", "-preset", out_cfg["preset"], "-crf", str(out_cfg["crf"]),
        str(out),
    ]
    return cmd, out


# ---------------------------------------------------------------- Passaggio 2

def build_final_command(cfg, base_dir, segments, ffmpeg, output_file):
    out_cfg = cfg["output"]
    w, h, fps = out_cfg["width"], out_cfg["height"], out_cfg["fps"]
    trans = cfg["transition"]
    fade = float(trans.get("duration") or 0)
    ttype = trans.get("type", "fade")
    n = len(segments)

    inputs, chains = [], []
    for idx, seg in enumerate(segments):
        if seg["kind"] == "card":
            inputs += [
                "-loop", "1", "-framerate", str(fps),
                "-t", f"{seg['duration']:.3f}", "-i", str(seg["path"]),
            ]
            chains.append(
                f"[{idx}:v]scale={w}:{h},setsar=1,fps={fps},format=yuv420p[c{idx}]"
            )
        else:
            inputs += ["-i", str(seg["path"])]
            chains.append(f"[{idx}:v]setsar=1,fps={fps},format=yuv420p[c{idx}]")

    if fade > 0 and n > 1:
        offsets, acc = [], 0.0
        for i in range(n - 1):
            acc += segments[i]["duration"]
            offsets.append(acc - (i + 1) * fade)
        prev = "c0"
        for i in range(1, n):
            nxt = f"x{i}"
            chains.append(
                f"[{prev}][c{i}]xfade=transition={ttype}:"
                f"duration={fade:.3f}:offset={offsets[i - 1]:.3f}[{nxt}]"
            )
            prev = nxt
        vout = prev
    else:
        refs = "".join(f"[c{i}]" for i in range(n))
        chains.append(f"{refs}concat=n={n}:v=1:a=0[vout]")
        vout = "vout"

    total = sum(seg["duration"] for seg in segments)
    if fade > 0 and n > 1:
        total -= (n - 1) * fade

    maps = ["-map", f"[{vout}]"]
    has_audio = False
    music = cfg.get("music", {})
    if music.get("enabled", True):
        mpath = resolve(base_dir, music.get("file", "assets/music.mp3"))
        if mpath.is_file():
            inputs += ["-i", str(mpath)]
            vol = music.get("volume", 0.25)
            fi = float(music.get("fade_in", 2.0))
            fo = float(music.get("fade_out", 3.0))
            chains.append(
                f"[{n}:a]atrim=0:{total:.3f},volume={vol},"
                f"afade=t=in:st=0:d={fi:.3f},"
                f"afade=t=out:st={max(total - fo, 0.0):.3f}:d={fo:.3f},apad[a]"
            )
            maps += ["-map", "[a]"]
            has_audio = True
        else:
            print(f"AVVISO: traccia musicale non trovata ({mpath}): il video sara' muto.")

    cmd = [
        str(ffmpeg), "-y", *inputs,
        "-filter_complex", ";".join(chains), *maps,
        "-c:v", "libx264", "-preset", out_cfg["preset"], "-crf", str(out_cfg["crf"]),
        "-t", f"{total:.3f}", "-movflags", "+faststart",
    ]
    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd.append(str(output_file))
    return cmd, total


# ---------------------------------------------------------------- Passaggio 3

def build_web_command(cfg, ffmpeg, main_file, web_file):
    web = cfg["web"]
    return [
        str(ffmpeg), "-y", "-i", str(main_file),
        "-vf", f"scale={web['width']}:{web['height']}",
        "-c:v", "libx264", "-preset", "medium",
        "-b:v", web["video_bitrate"], "-maxrate", web["max_bitrate"],
        "-bufsize", web["bufsize"],
        "-c:a", "aac", "-b:a", web["audio_bitrate"],
        "-movflags", "+faststart", str(web_file),
    ]


# --------------------------------------------------------------------- Main

def main():
    parser = argparse.ArgumentParser(description="Montaggio del video dimostrativo di HIVE")
    parser.add_argument("--config", default=str(SCRIPT_DIR / "config.json"),
                        help="percorso del file di configurazione JSON")
    parser.add_argument("--dry-run", action="store_true",
                        help="stampa i comandi ffmpeg senza eseguirli")
    parser.add_argument("--keep-work", action="store_true",
                        help="non eliminare la cartella work/ al termine")
    args = parser.parse_args()

    config_path = Path(args.config).resolve()
    cfg = load_config(config_path)
    base_dir = config_path.parent

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        die(
            "ffmpeg/ffprobe non trovati nel PATH. Su Windows:\n"
            "  winget install --id=Gyan.FFmpeg -e\n"
            "quindi chiudere e riaprire il terminale."
        )

    assets_dir = base_dir / "assets"
    overlay_dir = assets_dir / "overlays"
    work_dir = base_dir / "work"
    out_dir = resolve(base_dir, cfg["output"]["dir"])
    main_file = out_dir / cfg["output"]["main_file"]
    web_file = out_dir / cfg["output"]["web_file"]
    for d in (assets_dir, overlay_dir, work_dir, out_dir):
        d.mkdir(parents=True, exist_ok=True)

    # Cartelli di apertura e chiusura (rigenerati a ogni esecuzione).
    cards = cfg["cards"]
    title_png = assets_dir / "title_card.png"
    outro_png = assets_dir / "outro_card.png"
    render_utils.render_card(title_png, cards["title"], cfg["style"],
                             size=(cfg["output"]["width"], cfg["output"]["height"]))
    render_utils.render_card(outro_png, cards["outro"], cfg["style"],
                             size=(cfg["output"]["width"], cfg["output"]["height"]))
    print(f"Cartelli generati in {assets_dir}")

    scenes = cfg["scenes"]

    # Controllo dei file grezzi.
    missing = [resolve(base_dir, s["file"]) for s in scenes
               if not resolve(base_dir, s["file"]).is_file()]
    if missing:
        msg = "file mancanti:\n  " + "\n  ".join(str(m) for m in missing)
        if args.dry_run:
            print(f"AVVISO ({msg})")
        else:
            die(msg)

    # Passaggio 1: una clip elaborata per ogni scena.
    print(f"\n=== Passaggio 1: elaborazione di {len(scenes)} scene ===")
    for scene in scenes:
        cmd, _ = build_scene_command(cfg, base_dir, scene, overlay_dir, work_dir, ffmpeg)
        run_tool(cmd, args.dry_run, f"scena {scene['id']}")

    # Durate reali (o stimate in dry-run).
    durations = []
    for scene in scenes:
        work_file = work_dir / f"{scene['id']}.mp4"
        if args.dry_run:
            est = take_duration(scene)
            if est is None:
                print(f"AVVISO: durata di {scene['id']} sconosciuta in dry-run, uso 60 s")
                est = 60.0
            durations.append(est)
        else:
            durations.append(probe_duration(ffprobe, work_file))

    segments = (
        [{"kind": "card", "path": title_png,
          "duration": float(cards["title"]["duration"])}]
        + [{"kind": "scene", "path": work_dir / f"{s['id']}.mp4", "duration": d}
           for s, d in zip(scenes, durations)]
        + [{"kind": "card", "path": outro_png,
            "duration": float(cards["outro"]["duration"])}]
    )

    print("\n=== Sequenza finale ===")
    for seg in segments:
        print(f"  {seg['kind']:5s} {seg['duration']:7.2f} s  {Path(seg['path']).name}")

    # Passaggio 2: montaggio con transizioni e musica.
    print("\n=== Passaggio 2: montaggio finale ===")
    cmd, total = build_final_command(cfg, base_dir, segments, ffmpeg, main_file)
    print(f"Durata totale prevista: {total:.2f} s")
    run_tool(cmd, args.dry_run, "montaggio")

    # Passaggio 3: versione web 720p.
    print("\n=== Passaggio 3: versione web 720p ===")
    run_tool(build_web_command(cfg, ffmpeg, main_file, web_file), args.dry_run, "web")

    if not args.keep_work and not args.dry_run:
        shutil.rmtree(work_dir, ignore_errors=True)
        print("\nCartella temporanea work/ rimossa (usa --keep-work per conservarla).")

    print("\nCompletato:")
    print(f"  video principale : {main_file}")
    print(f"  versione web 720p: {web_file}")


if __name__ == "__main__":
    main()
