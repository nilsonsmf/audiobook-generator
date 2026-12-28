#!/usr/bin/env python3
"""Adaptador mínimo do Kokoro ONNX para arquivos de texto e WAV."""

from __future__ import annotations

import argparse
from importlib.metadata import version
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro


SUPPORTED_LANGUAGES = ("cmn", "en-gb", "en-us", "fr-fr", "it", "ja", "pt-br")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sintetiza texto com Kokoro ONNX")
    parser.add_argument("input", nargs="?", type=Path, help="Arquivo de texto UTF-8")
    parser.add_argument("output", nargs="?", type=Path, help="Arquivo WAV de saída")
    parser.add_argument("--voice", default="pf_dora")
    parser.add_argument("--lang", default="pt-br", choices=SUPPORTED_LANGUAGES)
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--voices", required=True, type=Path)
    parser.add_argument("--help-languages", action="store_true")
    parser.add_argument("--help-voices", action="store_true")
    parser.add_argument("--version", action="store_true")
    args = parser.parse_args()

    if args.version:
        print(f"kokoro-onnx version {version('kokoro-onnx')}")
        raise SystemExit(0)
    if args.help_languages:
        print("\n".join(SUPPORTED_LANGUAGES))
        raise SystemExit(0)
    if args.help_voices:
        voices = np.load(args.voices)
        print("\n".join(sorted(voices.keys())))
        raise SystemExit(0)
    if args.input is None or args.output is None:
        parser.error("input e output são obrigatórios para sintetizar áudio")
    return args


def main() -> int:
    args = parse_args()
    text = args.input.read_text(encoding="utf-8").strip()
    if not text:
        raise SystemExit(f"Arquivo de entrada vazio: {args.input}")

    engine = Kokoro(str(args.model), str(args.voices))
    audio, sample_rate = engine.create(
        text,
        voice=args.voice,
        speed=args.speed,
        lang=args.lang,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(args.output, audio, sample_rate)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
