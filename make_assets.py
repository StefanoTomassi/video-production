#!/usr/bin/env python3
"""Genera i cartelli di apertura e chiusura e la miniatura YouTube.

Uso:
    python make_assets.py [--config config.json]

I file vengono scritti nella cartella assets/:
    title_card.png   (1920x1080, apertura del video)
    outro_card.png   (1920x1080, chiusura del video)
    thumbnail.png   (1280x720, miniatura YouTube)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import render_utils


def main():
    parser = argparse.ArgumentParser(description="Genera cartelli e miniatura")
    parser.add_argument("--config", default=str(Path(__file__).resolve().parent / "config.json"))
    args = parser.parse_args()

    config_path = Path(args.config).resolve()
    with open(config_path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    base_dir = config_path.parent
    assets = base_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    out = cfg["output"]
    size = (out["width"], out["height"])
    render_utils.render_card(assets / "title_card.png", cfg["cards"]["title"],
                              cfg["style"], size=size)
    render_utils.render_card(assets / "outro_card.png", cfg["cards"]["outro"],
                              cfg["style"], size=size)
    render_utils.render_thumbnail(assets / "thumbnail.png", cfg["thumbnail"],
                                  cfg["style"])
    print("Generati:")
    print(f"  {assets / 'title_card.png'}")
    print(f"  {assets / 'outro_card.png'}")
    print(f"  {assets / 'thumbnail.png'}")


if __name__ == "__main__":
    main()
