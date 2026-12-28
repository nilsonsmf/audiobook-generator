"""Sintetiza um episódio em um único processo com Chatterbox Multilingual PT-BR."""
import json
from pathlib import Path
import sys

import numpy as np
import soundfile as sf
import torch
from safetensors.torch import load_file
from chatterbox.mtl_tts import (
    ChatterboxMultilingualTTS, Conditionals, MTLTokenizer,
    S3Gen, T3, T3Config, VoiceEncoder,
)


def main():
    manifest, weights_dir, device = sys.argv[1:]
    weights = Path(weights_dir)
    blocks = json.loads(Path(manifest).read_text(encoding="utf-8"))
    torch.set_num_threads(4)
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("GPU indisponível no PyTorch. Confira o runtime ou use CHATTERBOX_DEVICE=cpu.")

    voice_encoder = VoiceEncoder()
    voice_encoder.load_state_dict(torch.load(weights / "ve.pt", map_location="cpu", weights_only=True))
    text_model = T3(T3Config.multilingual())
    text_model.load_state_dict(load_file(weights / "t3_pt_br.safetensors"))
    decoder = S3Gen()
    missing, unexpected = decoder.load_state_dict(load_file(weights / "s3gen_v3.safetensors"), strict=False)
    # A biblioteca inicializa estes dois buffers a partir da configuração do tokenizador.
    if unexpected or set(missing) - {"tokenizer._mel_filters", "tokenizer.window"}:
        raise RuntimeError(f"Checkpoint incompatível: faltam {missing}, sobram {unexpected}")
    tts = ChatterboxMultilingualTTS(
        text_model.to(device).eval(), decoder.to(device).eval(), voice_encoder.to(device).eval(),
        MTLTokenizer(str(weights / "grapheme_mtl_merged_expanded_v1.json")), device,
        conds=Conditionals.load(weights / "conds.pt", map_location="cpu").to(device),
    )
    text_inference = text_model.inference

    def infer(*args, **kwargs):
        with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=device == "cuda"):
            return text_inference(*args, **kwargs)

    text_model.inference = infer
    for index, block in enumerate(blocks, 1):
        print(f"Ep{block['episode']:02d}: sintetizando bloco {index}/{len(blocks)}", flush=True)
        text = Path(block["text"]).read_text(encoding="utf-8")
        for attempt in range(3):
            torch.manual_seed(2026 + index + attempt * 1000)
            audio = tts.generate(text, language_id="pt", temperature=0.65, exaggeration=0.45)
            samples = audio.flatten().numpy()
            seconds = len(samples) / tts.sr
            minimum = max(0.4, len(text.split()) * 0.14)
            if minimum <= seconds < 39.8 and np.isfinite(samples).all() and np.max(np.abs(samples)) > 0.003:
                sf.write(block["wav"], samples, tts.sr)
                break
        else:
            raise RuntimeError(f"O bloco {index} ficou incompleto, silencioso ou atingiu o limite do modelo.")


if __name__ == "__main__":
    main()
