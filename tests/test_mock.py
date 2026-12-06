#!/usr/bin/env python3
"""Test di integrazione della pipeline con ffmpeg simulato.

Non richiede ffmpeg reale ne' file video: crea eseguibili fittizi che
registrano i comandi ricevuti e verifica che postprod.py:
  1. invochi un comando di elaborazione per ogni scena, con trim e overlay;
  2. costruisca il comando di montaggio con offset xfade e durata totale corretti;
  3. gestisca il fallback a tagli netti (transition.duration = 0);
  4. ometta l'audio se la traccia musicale manca;
  5. generi la versione web a 720p.

Esecuzione: python tests/test_mock.py
"""
from __future__ import annotations

import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PY = sys.executable

MOCK_FFMPEG = r'''
import os, sys, shlex
log = os.environ["MOCK_LOG"]
with open(log, "a", encoding="utf-8") as fh:
    fh.write(shlex.join(sys.argv[1:]) + "\n")
'''

MOCK_FFPROBE = r'''
import json, os, sys
media = sys.argv[-1]
key = os.path.splitext(os.path.basename(media))[0]
with open(os.environ["MOCK_DURS"], encoding="utf-8") as fh:
    durs = json.load(fh)
print(durs[key])
'''

FAILURES = []


def check(cond, msg):
    if cond:
        print(f"  OK   {msg}")
    else:
        print(f"  FAIL {msg}")
        FAILURES.append(msg)


def write_mocks(bindir: Path, mockdir: Path):
    (mockdir / "mock_ffmpeg.py").write_text(MOCK_FFMPEG, encoding="utf-8")
    (mockdir / "mock_ffprobe.py").write_text(MOCK_FFPROBE, encoding="utf-8")

    sh_ffmpeg = bindir / "ffmpeg"
    sh_ffmpeg.write_text(
        f'#!/bin/sh\nexec "{PY}" "{mockdir}/mock_ffmpeg.py" "$@"\n', encoding="utf-8"
    )
    sh_ffprobe = bindir / "ffprobe"
    sh_ffprobe.write_text(
        f'#!/bin/sh\nexec "{PY}" "{mockdir}/mock_ffprobe.py" "$@"\n', encoding="utf-8"
    )
    for f in (sh_ffmpeg, sh_ffprobe):
        f.chmod(f.stat().st_mode | stat.S_IEXEC)

    (bindir / "ffmpeg.bat").write_text(
        f'@"{PY}" "{mockdir}\\mock_ffmpeg.py" %*\n', encoding="utf-8"
    )
    (bindir / "ffprobe.bat").write_text(
        f'@"{PY}" "{mockdir}\\mock_ffprobe.py" %*\n', encoding="utf-8"
    )


def run_scenario(name, config, scene_durations, with_music):
    print(f"\n--- Scenario: {name} ---")
    tmp = Path(tempfile.mkdtemp(prefix="hive_pp_"))
    bindir = tmp / "bin"
    mockdir = tmp / "mocks"
    bindir.mkdir()
    mockdir.mkdir()
    write_mocks(bindir, mockdir)

    cfg_path = tmp / "config.json"
    cfg_path.write_text(json.dumps(config), encoding="utf-8")

    for scene in config["scenes"]:
        raw = tmp / scene["file"]
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(b"mock")
    if with_music:
        music = tmp / config["music"]["file"]
        music.parent.mkdir(parents=True, exist_ok=True)
        music.write_bytes(b"mock")

    (tmp / "durs.json").write_text(json.dumps(scene_durations), encoding="utf-8")

    env = dict(os.environ)
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    env["MOCK_LOG"] = str(tmp / "ffmpeg_calls.log")
    env["MOCK_DURS"] = str(tmp / "durs.json")

    proc = subprocess.run(
        [PY, str(ROOT / "postprod.py"), "--config", str(cfg_path), "--keep-work"],
        env=env, capture_output=True, text=True, timeout=120,
    )
    check(proc.returncode == 0, f"postprod.py termina con codice 0 (stderr: {proc.stderr.strip()[:300]})")
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr)
        return None

    calls = []
    for line in (tmp / "ffmpeg_calls.log").read_text(encoding="utf-8").splitlines():
        calls.append(shlex.split(line))

    overlay_pngs = sorted((tmp / "assets" / "overlays").glob("*.png"))
    expected_overlays = sum(len(s.get("overlays", [])) for s in config["scenes"])
    check(len(overlay_pngs) == expected_overlays,
          f"sovrimpressioni generate: {len(overlay_pngs)} (attese {expected_overlays})")
    for png in overlay_pngs:
        check(png.stat().st_size > 500, f"{png.name} non vuota")

    return {"tmp": tmp, "calls": calls, "config": config,
            "durations": scene_durations}


def analyze_common(res):
    calls = res["calls"]
    cfg = res["config"]
    scene_ids = [s["id"] for s in cfg["scenes"]]

    scene_calls = [c for c in calls if any(c[-1].endswith(f"{sid}.mp4") for sid in scene_ids)
                   and "-an" in c]
    check(len(scene_calls) == len(scene_ids),
          f"passaggio 1: {len(scene_calls)} comandi scena (attesi {len(scene_ids)})")

    for c, scene in zip(scene_calls, cfg["scenes"]):
        take = scene["take"]
        check("-ss" in c and "-t" in c, f"{scene['id']}: trim -ss/-t presente")
        idx = c.index("-ss")
        check(float(c[idx + 1]) == take["start"]
              and abs(float(c[c.index("-t") + 1]) - (take["end"] - take["start"])) < 1e-9,
              f"{scene['id']}: valori del trim corretti")
        fc = c[c.index("-filter_complex") + 1]
        check("scale=1920:1080" in fc and "fps=30" in fc and "format=yuv420p" in fc,
              f"{scene['id']}: normalizzazione a 1080p/30fps presente")
        check(fc.count("overlay=x=") == len(scene["overlays"]),
              f"{scene['id']}: {len(scene['overlays'])} sovrimpressioni applicate")
        for ov in scene["overlays"]:
            check(f"between(t,{ov['start']:.3f},{ov['end']:.3f})" in fc,
                  f"{scene['id']}: timing sovrimpressione '{ov['text'][:30]}' presente")

    web_calls = [c for c in calls if "-b:v" in c and "600k" in c]
    check(len(web_calls) == 1, "passaggio 3: un comando di esportazione web")
    if web_calls:
        check("scale=1280:720" in web_calls[0], "esportazione web a 720p")

    return scene_calls


def expected_total(cfg, durations):
    seg = ([cfg["cards"]["title"]["duration"]]
           + [durations[s["id"]] for s in cfg["scenes"]]
           + [cfg["cards"]["outro"]["duration"]])
    total = sum(seg)
    fade = cfg["transition"]["duration"]
    if fade and len(seg) > 1:
        total -= (len(seg) - 1) * fade
    return total, seg, fade


def analyze_xfade(res):
    calls = res["calls"]
    cfg = res["config"]
    scene_ids = [s["id"] for s in cfg["scenes"]]
    final = [c for c in calls if "-movflags" in c and "+faststart" in c
             and not any(c[-1].endswith(f"{sid}.mp4") for sid in scene_ids)
             and "-t" in c]
    check(len(final) == 1, "passaggio 2: un comando di montaggio finale")
    if not final:
        return
    c = final[0]
    total, seg, fade = expected_total(cfg, res["durations"])
    t_values = [float(c[i + 1]) for i in range(len(c) - 1) if c[i] == "-t"]
    check(any(abs(v - total) < 0.05 for v in t_values),
          f"durata totale {total:.2f} presente tra i valori -t {t_values}")
    fc = c[c.index("-filter_complex") + 1]
    n_xfade = fc.count("xfade=transition=fade")
    n_seg = len(seg)
    check(n_xfade == n_seg - 1, f"xfade: {n_xfade} transizioni (attese {n_seg - 1})")

    offsets, acc = [], 0.0
    for i in range(n_seg - 1):
        acc += seg[i]
        offsets.append(acc - (i + 1) * fade)
    for off in offsets:
        check(f"offset={off:.3f}" in fc, f"offset xfade {off:.3f} presente")

    if cfg["music"]["enabled"]:
        check("afade=t=in" in fc and "afade=t=out" in fc and "apad" in fc,
              "audio: fade in/out e padding presenti")
        check("-shortest" in c and "-c:a" in c, "audio: codec aac e -shortest")
    else:
        check("afade" not in fc and "-c:a" not in c, "audio assente come richiesto")


def analyze_concat(res):
    calls = res["calls"]
    final = []
    for c in calls:
        if "-filter_complex" in c and "-movflags" in c:
            fc = c[c.index("-filter_complex") + 1]
            if "concat=n=" in fc:
                final.append(c)
    check(len(final) == 1, "fallback: un comando di montaggio con concat")
    if not final:
        return
    fc = final[0][final[0].index("-filter_complex") + 1]
    check("concat=n=6:v=1:a=0" in fc, "concat su 6 segmenti")
    check("xfade" not in fc, "nessuna transizione xfade con duration = 0")


def main():
    with open(ROOT / "config.json", encoding="utf-8") as fh:
        base_cfg = json.load(fh)

    durations = {"crash_replay": 14.0, "data_extraction": 18.0,
                 "restraint_systems": 30.0, "doe_exploration": 15.0}

    res1 = run_scenario("completo con musica", base_cfg, durations, with_music=True)
    if res1:
        analyze_common(res1)
        analyze_xfade(res1)

    cfg2 = json.loads(json.dumps(base_cfg))
    cfg2["transition"]["duration"] = 0
    cfg2["music"]["enabled"] = False
    res2 = run_scenario("senza musica, tagli netti", cfg2, durations, with_music=False)
    if res2:
        analyze_common(res2)
        analyze_concat(res2)

    print()
    if FAILURES:
        print(f"ESITO: {len(FAILURES)} verifiche fallite")
        for f in FAILURES:
            print(f"  - {f}")
        sys.exit(1)
    print("ESITO: tutti i test superati")


if __name__ == "__main__":
    main()
