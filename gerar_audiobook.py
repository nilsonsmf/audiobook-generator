#!/usr/bin/env python3
"""Gera audiobooks narrativos a partir de temas do vault Obsidian.

Fluxo:
1. Lê o projeto/fontes/pesquisa do tema em Audiobooks/<Tema>/.
2. Usa Codex CLI para propor capítulos de ~30 min, com profundidade configurável.
3. Usa Codex CLI para criar roteiro documental e texto final de cada episódio.
4. Usa Chatterbox PT-BR ou Kokoro local para sintetizar WAV por blocos.
5. Usa ffmpeg para concatenar/normalizar e gerar <tema>-EpNN.mp3.

Exemplo:
    python3 tools/audiobook-generator/gerar_audiobook.py "história romana" --detalhe 6

Use --tts kokoro para o sintetizador alternativo, configurável em KOKORO_COMMAND.
Use --dry-run para validar Codex/arquivos sem gerar áudio.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import shlex
import subprocess
import sys
import tempfile
import textwrap
import unicodedata
import wave
from datetime import date
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any


SCRIPT_VAULT = Path(__file__).resolve().parents[2]
DEFAULT_VAULT_DIR = SCRIPT_VAULT if (SCRIPT_VAULT / "Audiobooks").is_dir() else Path.cwd()
DEFAULT_CODEX_BIN = shutil.which("codex") or "codex"
DEFAULT_CODEX_MODEL = "gpt-5.5"
# A voz pf_dora, medida em episódios documentais em português, narra perto de
# 177–180 palavras por minuto. Usar 180 evita que a meta de 30 min produza
# episódios de apenas 18–24 min.
DEFAULT_WORDS_PER_MINUTE = 180
DEFAULT_TARGET_MINUTES = 30
DEFAULT_KOKORO_BIN = Path(__file__).resolve().with_name("kokoro-tts-local")
DEFAULT_KOKORO_COMMAND = (
    f"{shlex.quote(str(DEFAULT_KOKORO_BIN))} $input $output --lang pt-br --voice $voice"
)

TTS_ENGINES = ("chatterbox", "kokoro")
DEFAULT_CHATTERBOX_DIR = Path.home() / ".local/share/audiobook-generator/chatterbox-ab"

THEME_FILES = (
    "00 - Projeto.md",
    "01 - Fontes.md",
    "02 - Pesquisa.md",
    "03 - Estrutura.md",
    "04 - Roteiro.md",
    "05 - Audiobook.md",
    "06 - Pendências.md",
)


@dataclass(frozen=True)
class Config:
    vault_dir: Path
    topic: str
    detail: int
    target_minutes: int
    voice: str
    codex_bin: str
    codex_model: str
    codex_timeout: int
    tts: str
    kokoro_command: str
    dry_run: bool
    check_only: bool
    only_episode: int | None
    force: bool
    force_episodes: bool
    normalize_existing: bool


@dataclass(frozen=True)
class Paths:
    theme_dir: Path
    build_dir: Path
    text_dir: Path
    wav_dir: Path
    audio_dir: Path
    plan_json: Path
    structure_md: Path
    script_md: Path
    audiobook_md: Path
    pending_md: Path


def slugify(value: str) -> str:
    value = value.strip().lower()
    replacements = str.maketrans("áàâãäéèêëíìîïóòôõöúùûüçñ", "aaaaaeeeeiiiiooooouuuucn")
    value = value.translate(replacements)
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or "tema"


def normalize_topic(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip())


def safe_filename_component(value: str) -> str:
    """Preserva um título legível sem caracteres problemáticos no nome do arquivo."""
    value = unicodedata.normalize("NFC", value)
    value = value.replace("—", "-").replace("–", "-")
    value = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "-", value)
    value = re.sub(r"\s+", " ", value).strip(" .-")
    return value or "Sem título"


def find_theme_dir(vault_dir: Path, topic: str, *, create: bool = True) -> Path:
    audiobooks_dir = vault_dir / "Audiobooks"
    if not audiobooks_dir.is_dir():
        raise SystemExit(f"Pasta Audiobooks não encontrada: {audiobooks_dir}")

    normalized = normalize_topic(topic).casefold()
    for candidate in audiobooks_dir.iterdir():
        if candidate.is_dir() and candidate.name.casefold() == normalized:
            return candidate

    # Fallback tolerante a acentos/hífens.
    topic_slug = slugify(topic)
    for candidate in audiobooks_dir.iterdir():
        if candidate.is_dir() and slugify(candidate.name) == topic_slug:
            return candidate

    # Cria pasta nova com capitalização simples quando a ideia ainda não existir.
    if not topic or topic in {".", ".."} or any(c in topic for c in "/\\"):
        raise ValueError("Tema inválido: informe um nome simples, sem separadores de caminho")
    title = " ".join(part.capitalize() for part in normalize_topic(topic).split(" "))
    theme_dir = audiobooks_dir / title
    if not create:
        return theme_dir
    theme_dir.mkdir(parents=True, exist_ok=True)
    for filename in THEME_FILES:
        path = theme_dir / filename
        if not path.exists():
            title_without_number = filename[5:-3]
            path.write_text(
                f"# {title} — {title_without_number}\n\n"
                f"Backlinks: [[Audiobooks/_index]]\n\n"
                "Conteúdo a desenvolver.\n",
                encoding="utf-8",
            )
    return theme_dir


def build_paths(theme_dir: Path) -> Paths:
    build_dir = theme_dir / "build"
    return Paths(
        theme_dir=theme_dir,
        build_dir=build_dir,
        text_dir=build_dir / "texto",
        wav_dir=build_dir / "wav",
        audio_dir=theme_dir / "Audio",
        plan_json=build_dir / "plano-capitulos.json",
        structure_md=theme_dir / "03 - Estrutura.md",
        script_md=theme_dir / "04 - Roteiro.md",
        audiobook_md=theme_dir / "05 - Audiobook.md",
        pending_md=theme_dir / "06 - Pendências.md",
    )


def read_theme_context(paths: Paths) -> str:
    chunks: list[str] = []
    for filename in THEME_FILES[:3]:
        path = paths.theme_dir / filename
        if path.exists():
            chunks.append(f"\n\n# ARQUIVO: {filename}\n\n{path.read_text(encoding='utf-8')}")
    return "".join(chunks).strip()


def require_tool(binary: str, label: str) -> None:
    if Path(binary).is_file() or shutil.which(binary):
        return
    raise SystemExit(f"{label} não encontrado: {binary}")


def run(command: list[str], *, input_text: str | None = None, timeout: int = 300, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        input=input_text,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        cwd=str(cwd) if cwd else None,
        check=False,
    )


def codex_environment() -> dict[str, str]:
    allowed = ("HOME", "PATH", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR", "CODEX_HOME")
    return {name: os.environ[name] for name in allowed if os.environ.get(name)}


def call_codex_json(config: Config, prompt: str, input_data: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    require_tool(config.codex_bin, "Codex CLI")
    with tempfile.TemporaryDirectory(prefix="audiobook-codex-") as temp:
        temp_dir = Path(temp)
        schema_path = temp_dir / "schema.json"
        output_path = temp_dir / "output.json"
        schema_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
        command = [
            config.codex_bin,
            "exec",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--ignore-user-config",
            "--ignore-rules",
            "--color",
            "never",
            "--model",
            config.codex_model,
            "--output-schema",
            str(schema_path),
            "--output-last-message",
            str(output_path),
            "--cd",
            str(temp_dir),
            prompt,
        ]
        result = subprocess.run(
            command,
            input=json.dumps(input_data, ensure_ascii=False),
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=codex_environment(),
            timeout=config.codex_timeout,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Codex falhou: {result.stderr[-2000:]}")
        if not output_path.exists():
            raise RuntimeError("Codex não produziu JSON estruturado")
        return json.loads(output_path.read_text(encoding="utf-8"))


def plan_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["topic", "target_minutes", "detail", "episodes"],
        "properties": {
            "topic": {"type": "string"},
            "target_minutes": {"type": "integer"},
            "detail": {"type": "integer"},
            "episodes": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["number", "title", "objective", "estimated_minutes", "main_ideas", "previous_connection", "next_hook"],
                    "properties": {
                        "number": {"type": "integer"},
                        "title": {"type": "string"},
                        "objective": {"type": "string"},
                        "estimated_minutes": {"type": "integer"},
                        "main_ideas": {"type": "array", "items": {"type": "string"}},
                        "previous_connection": {"type": "string"},
                        "next_hook": {"type": "string"},
                    },
                },
            },
        },
    }


def episode_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["episode", "title", "documentary_script", "narration_text"],
        "properties": {
            "episode": {"type": "integer"},
            "title": {"type": "string"},
            "documentary_script": {"type": "string"},
            "narration_text": {"type": "string"},
        },
    }


def validate_plan(plan: dict[str, Any]) -> None:
    episodes = plan.get("episodes")
    if not isinstance(episodes, list) or not episodes:
        raise ValueError("Plano sem episódios")
    numbers = [ep.get("number") for ep in episodes]
    if any(type(n) is not int or n < 1 for n in numbers) or len(set(numbers)) != len(numbers):
        raise ValueError("O plano contém números de episódio inválidos ou duplicados")


def create_chapter_plan(config: Config, paths: Paths, context: str) -> dict[str, Any]:
    if paths.plan_json.exists() and not config.force:
        data = json.loads(paths.plan_json.read_text(encoding="utf-8"))
        validate_plan(data)
        return data

    prompt = textwrap.dedent(
        """
        Você é pesquisador, editor e produtor de audiobooks documentais em português do Brasil.
        Crie um plano de capítulos para um audiobook de alta qualidade, estilo documentário narrativo
        BBC/Veritasium/Kurzgesagt/podcast narrativo.

        Regras obrigatórias:
        - Cada episódio deve mirar a duração solicitada em minutos.
        - A quantidade de episódios deve variar conforme a abrangência do tema e o nível de detalhe.
        - detalhe=0 significa direto ao ponto: poucos episódios, só o essencial.
        - detalhe=9 significa muitos detalhes secundários úteis: contexto histórico, curiosidades, analogias e debates.
        - Nunca invente fontes específicas; se as fontes estiverem vazias, planeje capítulos e marque necessidades de pesquisa no conteúdo.
        - Cada capítulo precisa ter objetivo, ideias principais, conexão com o anterior e gancho para o próximo.
        - Retorne somente JSON no schema solicitado.

        Os dados do projeto vêm no stdin em JSON.
        """
    ).strip()
    data = call_codex_json(
        config,
        prompt,
        {
            "topic": config.topic,
            "detail": config.detail,
            "target_minutes": config.target_minutes,
            "context": context,
        },
        plan_schema(),
    )
    validate_plan(data)
    atomic_write(paths.plan_json, json.dumps(data, ensure_ascii=False, indent=2))
    return data


def write_generated_block(path: Path, block_id: str, content: str) -> None:
    """Preserva todo conteúdo fora do bloco gerenciado pela engine."""
    start = f"<!-- audiobook-generator:{block_id}:start -->"
    end = f"<!-- audiobook-generator:{block_id}:end -->"
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    block = f"{start}\n{content.rstrip()}\n{end}"
    if start in old or end in old:
        if old.count(start) != 1 or old.count(end) != 1 or old.index(start) > old.index(end):
            raise ValueError(f"Marcadores inválidos em {path}; conteúdo preservado")
        before, rest = old.split(start, 1)
        _, after = rest.split(end, 1)
        updated = before + block + after
    else:
        updated = old.rstrip() + ("\n\n" if old.strip() else "") + block + "\n"
    atomic_write(path, updated)


def atomic_write(path: Path, content: str) -> None:
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def render_structure(plan: dict[str, Any], paths: Paths) -> None:
    lines = [
        f"# {paths.theme_dir.name} — Estrutura",
        "",
        f"Backlinks: [[Audiobooks/{paths.theme_dir.name}/00 - Projeto]], [[Audiobooks/{paths.theme_dir.name}/02 - Pesquisa]], [[Audiobooks/_index]]",
        "",
        "Índice completo do audiobook gerado para capítulos de aproximadamente "
        f"{plan.get('target_minutes')} minutos.",
        "",
    ]
    for ep in plan["episodes"]:
        lines.extend(
            [
                f"## Capítulo {ep['number']} — {ep['title']}",
                "",
                f"- Objetivo: {ep['objective']}",
                f"- Duração estimada: {ep['estimated_minutes']} min",
                "- Principais ideias:",
            ]
        )
        lines.extend(f"  - {idea}" for idea in ep.get("main_ideas", []))
        lines.extend(
            [
                f"- Conexão com o capítulo anterior: {ep['previous_connection']}",
                f"- Gancho para o próximo: {ep['next_hook']}",
                "",
            ]
        )
    write_generated_block(paths.structure_md, "estrutura", "\n".join(lines))


def generate_episode_text(config: Config, paths: Paths, context: str, plan: dict[str, Any], episode: dict[str, Any]) -> dict[str, Any]:
    ep_num = int(episode["number"])
    text_path = paths.text_dir / f"Ep{ep_num:02d}.json"
    draft_path = paths.text_dir / f"Ep{ep_num:02d}.draft.json"
    if text_path.exists() and not (config.force or config.force_episodes or config.normalize_existing):
        print(f"Ep{ep_num:02d}: texto existente", flush=True)
        return json.loads(text_path.read_text(encoding="utf-8"))

    target_words = config.target_minutes * DEFAULT_WORDS_PER_MINUTE
    prompt = textwrap.dedent(
        """
        Você é roteirista documental e narrador-professor em português do Brasil.
        Gere o roteiro técnico e o texto final de narração para UM episódio de audiobook.

        Regras do roteiro/documentário:
        - Criar gancho inicial, contexto, história, explicação gradual, exemplos, curiosidades, resumo e gancho final.
        - Responder "por que isso é importante?" antes de aprofundar conceitos.
        - Separar consenso, incerteza e interpretações quando houver divergência.
        - Se faltarem fontes no material, não invente citações; escreva de forma cautelosa e indique lacunas no roteiro.

        Regras do texto de narração:
        - Escrever para ser ouvido, nunca como artigo.
        - Linguagem natural, frases curtas, ritmo agradável.
        - Evitar listas explícitas.
        - Explicar conceitos antes dos termos técnicos.
        - Usar exemplos, analogias e transições suaves.
        - Mirar a quantidade de palavras pedida, sem sacrificar fluidez.
        - O texto de narração deve ter no mínimo 95% da quantidade pedida.
        - Retornar somente JSON no schema solicitado.
        """
    ).strip()
    if draft_path.exists() and not (config.force or config.force_episodes):
        result = json.loads(draft_path.read_text(encoding="utf-8"))
    elif config.normalize_existing and text_path.exists():
        result = json.loads(text_path.read_text(encoding="utf-8"))
    else:
        result = call_codex_json(
            config,
            prompt,
            {
                "topic": config.topic,
                "detail": config.detail,
                "target_minutes": config.target_minutes,
                "target_words": target_words,
                "episode": episode,
                "full_plan": plan,
                "context": context,
            },
            episode_schema(),
        )
        atomic_write(draft_path, json.dumps(result, ensure_ascii=False, indent=2))
    minimum_words = int(target_words * 0.95)
    # O piso é estrito para impedir episódios curtos. A margem superior aceita
    # episódios de até ~36 minutos, preferíveis a sucessivas reescritas integrais.
    maximum_words = int(target_words * 1.20)
    for attempt in range(1, 4):
        actual_words = len(re.findall(r"\b[\wÀ-ÿ'-]+\b", result["narration_text"]))
        if minimum_words <= actual_words <= maximum_words:
            break
        print(f"Ep{ep_num:02d}: ajustando texto ({attempt}/3)", flush=True)
        normalization_prompt = textwrap.dedent(
            """
            Você é editor de audiobook documental em português do Brasil.
            Ajuste o episódio fornecido à faixa de palavras solicitada.

            Regras obrigatórias:
            - Preserve o título, os fatos, o arco narrativo e o tom do texto recebido.
            - Se estiver curto, integre conteúdo ao longo do episódio; não acrescente um apêndice desconexo.
            - Se estiver longo, elimine redundâncias sem remover ideias essenciais nem prejudicar transições.
            - Não invente fatos, fontes, números ou citações.
            - A narração final deve ficar entre o mínimo e o máximo informados.
            - Retorne o episódio completo, somente em JSON no schema solicitado.
            """
        ).strip()
        result = call_codex_json(
            config,
            normalization_prompt,
            {
                "target_words": target_words,
                "minimum_words": minimum_words,
                "maximum_words": maximum_words,
                "actual_words": actual_words,
                "episode_plan": episode,
                "source_context": context,
                "current_episode": result,
            },
            episode_schema(),
        )
        atomic_write(draft_path, json.dumps(result, ensure_ascii=False, indent=2))
    actual_words = len(re.findall(r"\b[\wÀ-ÿ'-]+\b", result["narration_text"]))
    if not minimum_words <= actual_words <= maximum_words:
        raise RuntimeError(
            f"Ep{ep_num:02d} ficou com {actual_words} palavras; faixa exigida: "
            f"{minimum_words}–{maximum_words}"
        )
    atomic_write(text_path, json.dumps(result, ensure_ascii=False, indent=2))
    atomic_write(paths.text_dir / f"Ep{ep_num:02d}.txt", result["narration_text"])
    draft_path.unlink(missing_ok=True)
    return result


def append_episode_markdown(paths: Paths, episodes: list[dict[str, Any]]) -> None:
    script_lines = [
        f"# {paths.theme_dir.name} — Roteiro",
        "",
        f"Backlinks: [[Audiobooks/{paths.theme_dir.name}/00 - Projeto]], [[Audiobooks/{paths.theme_dir.name}/03 - Estrutura]], [[Audiobooks/_index]]",
        "",
    ]
    audiobook_lines = [
        f"# {paths.theme_dir.name} — Audiobook",
        "",
        f"Backlinks: [[Audiobooks/{paths.theme_dir.name}/00 - Projeto]], [[Audiobooks/{paths.theme_dir.name}/04 - Roteiro]], [[Audiobooks/_index]]",
        "",
    ]
    for ep in episodes:
        num = int(ep["episode"])
        title = ep["title"]
        script_lines.extend([f"## Ep{num:02d} — {title}", "", ep["documentary_script"].strip(), ""])
        audiobook_lines.extend([f"## Ep{num:02d} — {title}", "", ep["narration_text"].strip(), ""])
    for ep in episodes:
        num = int(ep["episode"])
        for note, field in ((paths.script_md, "documentary_script"), (paths.audiobook_md, "narration_text")):
            write_generated_block(note, f"ep{num:02d}", f"## Ep{num:02d} — {ep['title']}\n\n{ep[field].strip()}")


def split_text_for_tts(text: str, max_chars: int = 2400) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            sentences = re.split(r"(?<=[.!?…])\s+", paragraph)
        else:
            sentences = [paragraph]
        pieces = []
        for sentence in sentences:
            while len(sentence) > max_chars:
                cut = sentence.rfind(" ", 0, max_chars + 1)
                if cut <= 0:
                    cut = max_chars
                pieces.append(sentence[:cut].strip())
                sentence = sentence[cut:].strip()
            if sentence:
                pieces.append(sentence)
        for sentence in pieces:
            candidate = f"{current}\n\n{sentence}".strip() if current else sentence
            if len(candidate) <= max_chars:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = sentence
    if current:
        chunks.append(current)
    return chunks


def run_kokoro(config: Config, input_path: Path, output_path: Path) -> None:
    template = re.sub(r"([\"'])\$(input|output|voice)\1", r"$\2", config.kokoro_command)
    command_text = Template(template).safe_substitute(
        input=shlex.quote(str(input_path)),
        output=shlex.quote(str(output_path)),
        voice=shlex.quote(config.voice),
    )
    output_path.unlink(missing_ok=True)
    result = subprocess.run(command_text, shell=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=1800)
    if result.returncode != 0:
        raise RuntimeError(f"Kokoro falhou ao gerar {output_path.name}: {result.stderr[-2000:]}")
    if not output_path.exists() or output_path.stat().st_size == 0:
        raise RuntimeError(f"Kokoro não criou áudio válido: {output_path}")


def chatterbox_runtime() -> Path:
    return Path(os.environ.get("CHATTERBOX_DIR", DEFAULT_CHATTERBOX_DIR)).expanduser().resolve()


def tts_dependency_error(config: Config) -> str | None:
    if config.tts == "kokoro":
        command = shlex.split(config.kokoro_command)
        if command and shutil.which(command[0]):
            return None
        return "Executável do Kokoro não encontrado."
    root = chatterbox_runtime()
    files = ("venv/bin/python", "weights/t3_pt_br.safetensors", "weights/s3gen_v3.safetensors",
             "weights/ve.pt", "weights/conds.pt", "weights/grapheme_mtl_merged_expanded_v1.json")
    missing = [name for name in files if not (root / name).is_file()]
    if missing:
        return f"Chatterbox em {root}: faltam {', '.join(missing)}. Ajuste CHATTERBOX_DIR ou use --tts kokoro."
    return None


def run_chatterbox(manifest: Path) -> None:
    runtime = chatterbox_runtime()
    env = dict(os.environ, HF_HUB_OFFLINE="1", TQDM_DISABLE="1", OPENBLAS_NUM_THREADS="1")
    overlay = runtime / "extra"
    if overlay.is_dir():
        env["PYTHONPATH"] = str(overlay)
    device = env.get("CHATTERBOX_DEVICE", "cuda")
    gfx_version = runtime / "rocm-gfx-version"
    if device == "cuda" and gfx_version.is_file():
        env.setdefault("HSA_OVERRIDE_GFX_VERSION", gfx_version.read_text(encoding="utf-8").strip())
    worker = Path(__file__).with_name("chatterbox_tts_local.py")
    result = subprocess.run(
        [str(runtime / "venv/bin/python"), "-u", str(worker), str(manifest),
         str(runtime / "weights"), device], env=env,
    )
    if result.returncode:
        raise RuntimeError(f"Falha na síntese com Chatterbox PT-BR (código {result.returncode}).")


def chatterbox_filter(config: Config, blocks: list[Path]) -> str:
    seconds = 0.0
    for path in blocks:
        with wave.open(str(path), "rb") as audio:
            seconds += audio.getnframes() / audio.getframerate()
    target = config.target_minutes * 60
    ratio = seconds / (target - 0.75)
    if not 0.75 < ratio < 1.25:
        print(f"Duração bruta {seconds:.0f}s. A meta de {target}s requer revisão do roteiro.", flush=True)
        return "loudnorm=I=-16:TP=-1.5:LRA=11"
    return (f"atempo={ratio:.9f},loudnorm=I=-16:TP=-1.5:LRA=11,"
            f"aresample=44100,apad=whole_dur={target}")


def cleanup_episode_wavs(paths: Paths, ep_num: int, chunk_wavs: list[Path], concat_path: Path) -> None:
    """Remove WAV intermediário somente depois de o MP3 final existir."""
    for wav_path in chunk_wavs:
        wav_path.unlink(missing_ok=True)
    concat_path.unlink(missing_ok=True)
    print(f"Ep{ep_num:02d}: WAVs intermediários removidos", flush=True)


def synthesize_episode(config: Config, paths: Paths, episode: dict[str, Any], total_episodes: int) -> Path:
    ep_num = int(episode["episode"])
    episode_title = str(episode["title"]).strip()
    filename_title = safe_filename_component(episode_title)
    final_mp3 = paths.audio_dir / (
        f"{safe_filename_component(paths.theme_dir.name)} - Ep{ep_num:02d} - {filename_title}.mp3"
    )
    if final_mp3.exists() and not (config.force or config.force_episodes or config.normalize_existing):
        print(f"Ep{ep_num:02d}: MP3 existente", flush=True)
        return final_mp3

    if config.tts == "chatterbox":
        chunks = [chunk for paragraph in re.split(r"\n\s*\n", episode["narration_text"])
                  for chunk in split_text_for_tts(paragraph, max_chars=380)]
    else:
        chunks = split_text_for_tts(episode["narration_text"])
    if not chunks:
        raise ValueError(f"Ep{ep_num:02d}: texto de narração vazio")
    chunk_wavs: list[Path] = []
    blocks = []
    for index, chunk in enumerate(chunks, start=1):
        action = "preparando" if config.dry_run else "sintetizando"
        if config.dry_run or config.tts == "kokoro":
            print(f"Ep{ep_num:02d}: {action} bloco {index}/{len(chunks)}", flush=True)
        input_path = paths.wav_dir / f"Ep{ep_num:02d}-{index:03d}.txt"
        wav_path = paths.wav_dir / f"Ep{ep_num:02d}-{index:03d}.wav"
        input_path.write_text(chunk, encoding="utf-8")
        blocks.append(dict(episode=ep_num, text=str(input_path), wav=str(wav_path)))
        if not config.dry_run and config.tts == "kokoro":
            run_kokoro(config, input_path, wav_path)
        chunk_wavs.append(wav_path)

    if config.dry_run:
        return final_mp3

    audio_filter = "loudnorm=I=-16:TP=-1.5:LRA=11"
    narrator = f"Kokoro {config.voice}"
    if config.tts == "chatterbox":
        manifest = paths.wav_dir / f"Ep{ep_num:02d}-chatterbox.json"
        atomic_write(manifest, json.dumps(blocks, ensure_ascii=False))
        run_chatterbox(manifest)
        audio_filter = chatterbox_filter(config, chunk_wavs)
        narrator = "Chatterbox PT-BR"
        manifest.unlink()
    concat_path = paths.wav_dir / f"Ep{ep_num:02d}-concat.txt"
    concat_path.write_text("".join("file '" + str(path.resolve()).replace("'", "'\\''") + "'\n" for path in chunk_wavs), encoding="utf-8")
    temp_mp3 = final_mp3.with_name(f".{final_mp3.stem}.tmp.mp3")
    temp_mp3.unlink(missing_ok=True)
    command = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_path),
        "-af",
        audio_filter,
        "-codec:a",
        "libmp3lame",
        "-b:a",
        "128k",
        "-id3v2_version",
        "3",
        "-metadata",
        f"title={episode_title}",
        "-metadata",
        f"album={paths.theme_dir.name}",
        "-metadata",
        "artist=Audiobooks com IA",
        "-metadata",
        "album_artist=Audiobooks com IA",
        "-metadata",
        f"track={ep_num}/{total_episodes}",
        "-metadata",
        "genre=Audiobook",
        "-metadata",
        f"date={date.today().year}",
        "-metadata",
        "language=pt-BR",
        "-metadata",
        f"narrator={narrator}",
        "-metadata",
        f"comment=Gerado a partir de Audiobooks/{paths.theme_dir.name}/05 - Audiobook.md",
        str(temp_mp3),
    ]
    print(f"Ep{ep_num:02d}: convertendo para MP3", flush=True)
    result = run(command, timeout=1800)
    if result.returncode != 0:
        temp_mp3.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg falhou no Ep{ep_num:02d}: {result.stderr[-2000:]}")
    if not temp_mp3.exists() or temp_mp3.stat().st_size == 0:
        raise RuntimeError(f"ffmpeg não criou MP3 válido: {temp_mp3}")
    temp_mp3.replace(final_mp3)
    cleanup_episode_wavs(paths, ep_num, chunk_wavs, concat_path)
    return final_mp3


def update_pending(paths: Paths, generated_files: list[Path], dry_run: bool) -> None:
    status = "dry-run validado" if dry_run else "áudio gerado"
    lines = paths.pending_md.read_text(encoding="utf-8").splitlines() if paths.pending_md.exists() else []
    lines.extend(["", f"## Geração automática — {date.today().isoformat()}", ""])
    for path in generated_files:
        label = f"Saída prevista (não gerada): `{path.relative_to(paths.theme_dir)}`" if dry_run else f"{status}: `{path.relative_to(paths.theme_dir)}`"
        lines.append(f"- {label}")
    atomic_write(paths.pending_md, "\n".join(lines) + "\n")


def parse_args(argv: list[str]) -> Config:
    parser = argparse.ArgumentParser(description="Gera capítulos e áudio de audiobooks do Obsidian com Codex + Chatterbox/Kokoro + ffmpeg.")
    parser.add_argument("topic", help="Tema, ex.: 'história romana'")
    parser.add_argument("--detalhe", type=int, default=5, choices=range(10), metavar="0-9", help="0=direto ao ponto; 9=muitos detalhes secundários")
    parser.add_argument("--minutos", type=int, default=DEFAULT_TARGET_MINUTES, help="Duração alvo por episódio")
    parser.add_argument("--tts", choices=TTS_ENGINES, default=os.getenv("AUDIOBOOK_TTS"), help="Sintetizador (padrão: Chatterbox PT-BR)")
    parser.add_argument("--voz", default=os.environ.get("KOKORO_VOICE", "pf_dora"), help="Voz do Kokoro")
    parser.add_argument("--vault", type=Path, default=Path(os.environ.get("VAULT_DIR", DEFAULT_VAULT_DIR)), help="Raiz do vault")
    parser.add_argument("--codex-bin", default=os.environ.get("CODEX_BIN", DEFAULT_CODEX_BIN), help="Caminho do Codex CLI")
    parser.add_argument("--codex-model", default=os.environ.get("CODEX_MODEL", DEFAULT_CODEX_MODEL), help="Modelo do Codex")
    parser.add_argument("--codex-timeout", type=int, default=int(os.environ.get("CODEX_TIMEOUT_SECONDS", "1800")))
    parser.add_argument("--kokoro-command", default=os.environ.get("KOKORO_COMMAND"), help="Template de comando com $input, $output e $voice")
    parser.add_argument("--dry-run", action="store_true", help="Gera plano/textos e simula áudio sem chamar o sintetizador ou ffmpeg")
    parser.add_argument("--check", action="store_true", help="Valida caminhos e dependências sem chamar Codex, o sintetizador ou ffmpeg")
    parser.add_argument("--episodio", type=int, help="Gerar somente um episódio específico")
    parser.add_argument("--force", action="store_true", help="Regenerar plano/textos/áudio existentes")
    parser.add_argument(
        "--force-episodes",
        action="store_true",
        help="Regenerar textos e áudios, preservando o plano de capítulos existente",
    )
    parser.add_argument(
        "--normalize-existing",
        action="store_true",
        help="Ajustar textos existentes à faixa de palavras e refazer seus áudios",
    )
    args = parser.parse_args(argv)
    return Config(
        vault_dir=args.vault.resolve(),
        topic=normalize_topic(args.topic),
        detail=args.detalhe,
        target_minutes=max(5, args.minutos),
        voice=args.voz,
        codex_bin=args.codex_bin,
        codex_model=args.codex_model,
        codex_timeout=max(60, args.codex_timeout),
        tts=args.tts or ("kokoro" if args.kokoro_command else "chatterbox"),
        kokoro_command=args.kokoro_command or DEFAULT_KOKORO_COMMAND,
        dry_run=args.dry_run,
        check_only=args.check,
        only_episode=args.episodio,
        force=args.force,
        force_episodes=args.force_episodes,
        normalize_existing=args.normalize_existing,
    )


def check_setup(config: Config, paths: Paths) -> int:
    print(f"Vault: {config.vault_dir} {'OK' if config.vault_dir.is_dir() else 'NÃO ENCONTRADO'}")
    print(f"Tema: {paths.theme_dir} {'OK' if paths.theme_dir.is_dir() else 'NÃO ENCONTRADO'}")
    codex_ok = Path(config.codex_bin).is_file() or shutil.which(config.codex_bin)
    ffmpeg_ok = shutil.which("ffmpeg") is not None
    tts_error = tts_dependency_error(config)
    print(f"Codex: {config.codex_bin} {'OK' if codex_ok else 'NÃO ENCONTRADO'}")
    print(f"ffmpeg: {'OK' if ffmpeg_ok else 'NÃO ENCONTRADO'}")
    print(f"TTS: {config.tts} · {tts_error or 'arquivos encontrados'}")
    print(f"Voz: {'Chatterbox PT-BR' if config.tts == 'chatterbox' else config.voice}")
    print(f"Duração alvo: {config.target_minutes} min/episódio")
    print(f"Detalhe: {config.detail}/9")
    return 0 if (config.vault_dir.is_dir() and paths.theme_dir.is_dir() and codex_ok and ffmpeg_ok and tts_error is None) else 2


def main(argv: list[str]) -> int:
    config = parse_args(argv)
    theme_dir = find_theme_dir(config.vault_dir, config.topic, create=not config.check_only)
    paths = build_paths(theme_dir)
    if config.check_only:
        return check_setup(config, paths)
    for directory in (paths.build_dir, paths.text_dir, paths.wav_dir, paths.audio_dir):
        directory.mkdir(parents=True, exist_ok=True)

    require_tool(config.codex_bin, "Codex CLI")
    if not config.dry_run:
        require_tool("ffmpeg", "ffmpeg")
        if error := tts_dependency_error(config):
            raise SystemExit(error)

    context = read_theme_context(paths)
    print(f"Tema: {theme_dir.name}; preparando plano", flush=True)
    plan = create_chapter_plan(config, paths, context)
    render_structure(plan, paths)
    print(f"Plano pronto: {len(plan['episodes'])} episódio(s)", flush=True)

    selected = plan["episodes"]
    if config.only_episode is not None:
        selected = [ep for ep in selected if int(ep["number"]) == config.only_episode]
        if not selected:
            raise SystemExit(f"Episódio não encontrado no plano: {config.only_episode}")

    generated_episodes: list[dict[str, Any]] = []
    for index, episode in enumerate(selected, start=1):
        print(
            f"Texto {index}/{len(selected)}: Ep{int(episode['number']):02d} — {episode['title']}",
            flush=True,
        )
        generated = generate_episode_text(config, paths, context, plan, episode)
        if int(generated["episode"]) != int(episode["number"]):
            raise ValueError(f"Número do episódio gerado não corresponde ao plano: {generated['episode']}")
        generated_episodes.append(generated)
    append_episode_markdown(paths, generated_episodes)
    outputs: list[Path] = []
    for index, episode in enumerate(generated_episodes, start=1):
        print(
            f"Áudio {index}/{len(generated_episodes)}: Ep{int(episode['episode']):02d} — {episode['title']}",
            flush=True,
        )
        outputs.append(synthesize_episode(config, paths, episode, len(plan["episodes"])))
    update_pending(paths, outputs, config.dry_run)

    print(f"Tema: {theme_dir.name}")
    print(f"Episódios no plano: {len(plan['episodes'])}")
    for output in outputs:
        print(f"Saída: {output}")
    if config.dry_run:
        print("Dry-run: sintetizador e ffmpeg não foram executados.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
