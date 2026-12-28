"""Configuração local e histórico da interface."""
from datetime import datetime
import json
import os
from pathlib import Path

import yaml
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLineEdit,
                              QSpinBox, QLabel, QComboBox)

import gerar_audiobook as engine

CONFIG = Path(os.getenv("XDG_CONFIG_HOME") or Path.home()/".config") / "audiobook-generator/config.yaml"
HISTORY = Path(os.getenv("XDG_STATE_HOME") or Path.home()/".local/state") / "audiobook-generator/historico.jsonl"
MODES = ["Gerar audiobook", "Preparar textos sem áudio"]
FIELDS = {
    "vault": ("Pasta do vault", str(engine.DEFAULT_VAULT_DIR)),
    "tts": ("Sintetizador", "chatterbox"),
    "voz": ("Voz do Kokoro", os.getenv("KOKORO_VOICE", "pf_dora")),
    "minutos": ("Minutos por episódio", 30, 5, 600),
    "detalhe": ("Nível de detalhe", 5, 0, 9),
    "modo": ("Modo inicial", MODES[0]),
    "codex": ("Executável do Codex", os.getenv("CODEX_BIN", engine.DEFAULT_CODEX_BIN)),
    "modelo": ("Modelo do Codex", os.getenv("CODEX_MODEL", engine.DEFAULT_CODEX_MODEL)),
    "timeout": ("Limite do Codex em segundos", 1800, 60, 86400),
    "python_kokoro": ("Python do Kokoro", os.getenv("KOKORO_PYTHON", "~/.local/share/uv/tools/kokoro-tts/bin/python")),
    "modelos_kokoro": ("Pasta dos modelos", os.getenv("KOKORO_MODEL_DIR", "~/.local/share/kokoro-tts/models")),
}


def load_config():
    values = {k: spec[1] for k, spec in FIELDS.items()}
    values["tema"] = ""
    values["episodio"] = 0
    if CONFIG.exists():
        data = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("O YAML deve conter um mapa de configurações.")
        for key, value in data.items():
            if key not in values:
                continue
            if type(value) is not type(values[key]):
                raise ValueError(f"Tipo inválido em {key}")
            if isinstance(value, int):
                low, high = (0, 9999) if key == "episodio" else FIELDS[key][2:]
                if not low <= value <= high:
                    raise ValueError(f"Valor fora do intervalo em {key}")
            elif (not value.strip() and key != "tema") or (key == "modo" and value not in MODES) or (key == "tts" and value not in engine.TTS_ENGINES):
                raise ValueError(f"Valor inválido em {key}")
            values[key] = value
    return values


def save_config(values):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    engine.atomic_write(CONFIG, yaml.safe_dump(values, allow_unicode=True, sort_keys=False))


class Preferences(QDialog):
    def __init__(self, parent, values):
        super().__init__(parent)
        self.setWindowTitle("Preferências")
        self.setMinimumWidth(570)
        form = QFormLayout(self)
        self.fields = {}
        for key, (label, default, *limits) in FIELDS.items():
            if limits:
                field = QSpinBox()
                field.setRange(*limits)
                field.setValue(values[key])
            elif key in ("modo", "tts"):
                field = QComboBox()
                field.addItems(MODES if key == "modo" else engine.TTS_ENGINES)
                field.setCurrentText(values[key])
            else:
                field = QLineEdit(values[key])
            form.addRow(label, field)
            self.fields[key] = field
        note = QLabel(f"Configurações locais em {CONFIG}")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salvar")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self):
        return {key: field.value() if isinstance(field, QSpinBox) else
                field.currentText() if isinstance(field, QComboBox) else field.text().strip()
                for key, field in self.fields.items()}


def record(project, episode, mode, result, elapsed):
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    entry = [datetime.now().astimezone().isoformat(timespec="seconds"), str(project),
             episode, mode, result, elapsed]
    with HISTORY.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")


def history(vault):
    root = vault / "Audiobooks"
    rows = []
    if HISTORY.exists():
        for line in HISTORY.read_text(encoding="utf-8").splitlines():
            try:
                stamp, path, episode, mode, result, elapsed = json.loads(line)
                if Path(path).parent == root and all(isinstance(x, str) for x in
                                                     (stamp, episode, mode, result, elapsed)):
                    rows.append((stamp, Path(path).name, episode, mode, result, elapsed, path))
            except (ValueError, TypeError):
                continue
    for audio in root.glob("*/Audio/*.mp3"):
        if audio.name.startswith(".") or not audio.is_file():
            continue
        stamp = datetime.fromtimestamp(audio.stat().st_mtime).astimezone().isoformat(timespec="seconds")
        rows.append((stamp, audio.parent.parent.name, audio.stem.removeprefix(audio.parent.parent.name).lstrip(" -"), "MP3 no disco", "Modificado", "—", str(audio)))
    return sorted(rows, reverse=True, key=lambda row: row[0])
