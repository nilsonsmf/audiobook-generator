"""Janela para iniciar e acompanhar o gerador de audiobooks no Linux."""
import os
from pathlib import Path
import re
import signal
import sys
import time

from PyQt6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QColor
from PyQt6.QtWidgets import (
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QSplitter,
    QApplication, QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

import gerar_audiobook as engine
import preferencias as prefs
import yaml
import tema


class Studio(QWidget):
    def __init__(self, vault=None):
        super().__init__()
        self.config = prefs.load_config()
        if vault:
            self.config["vault"] = str(vault)
        elif os.getenv("VAULT_DIR"):
            self.config["vault"] = os.environ["VAULT_DIR"]
        self.setWindowTitle("Audiobooks")
        self.setWindowIcon(tema.icon())
        self.resize(1060, 790)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        title = QLabel("Produção de audiobooks")
        title.setObjectName("title")
        top = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(42, 42))
        top.addWidget(logo)
        top.addSpacing(6)
        top.addWidget(title, 1)
        self.settings = QPushButton("Preferências")
        self.settings.clicked.connect(self.preferences)
        top.addWidget(self.settings)
        layout.addLayout(top)
        self.options = QGroupBox()
        grid = QGridLayout(self.options)
        layout.addWidget(self.options)
        self.topic = QComboBox()
        self.topic.setEditable(True)
        self.topic.lineEdit().setPlaceholderText("Selecione ou digite um novo tema")
        self.mode = QComboBox()
        self.mode.addItems(prefs.MODES)
        self.voice = QLineEdit(os.getenv("KOKORO_VOICE", "pf_dora"))
        self.minutes = QSpinBox()
        self.minutes.setRange(5, 600)
        self.minutes.setValue(engine.DEFAULT_TARGET_MINUTES)
        self.minutes.setSuffix(" min")
        self.detail = QSpinBox()
        self.detail.setRange(0, 9)
        self.detail.setValue(5)
        self.episode = QSpinBox()
        self.episode.setRange(0, 9999)
        self.episode.setSpecialValueText("Todos")
        for label, field, row, col, span in [
            ("Tema", self.topic, 0, 0, 2), ("Modo", self.mode, 0, 2, 2),
            ("Episódio", self.episode, 2, 0, 1), ("Duração alvo", self.minutes, 2, 1, 1),
            ("Detalhe", self.detail, 2, 2, 1), ("Voz do Kokoro", self.voice, 2, 3, 1),
        ]:
            grid.addWidget(QLabel(label), row, col, 1, span)
            grid.addWidget(field, row + 1, col, 1, span)
            grid.setColumnStretch(col, 1)
        layout.addWidget(QLabel("Planos, textos e MP3 existentes são reutilizados. Ambos os modos gravam notas."))
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.start = QPushButton("Iniciar")
        self.start.setObjectName("start")
        self.start.clicked.connect(self.launch)
        self.stop = QPushButton("Cancelar")
        self.stop.setObjectName("cancel")
        self.stop.clicked.connect(self.cancel)
        self.stop.setEnabled(False)
        self.folder = QPushButton("Abrir pasta do projeto")
        self.folder.setEnabled(False)
        self.folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project))))
        actions.addWidget(self.start)
        actions.addWidget(self.stop)
        actions.addStretch()
        actions.addWidget(self.folder)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.stage = QLabel("Aguardando início")
        self.stage.setTextFormat(Qt.TextFormat.PlainText)
        self.stage.setWordWrap(True)
        self.stage.setObjectName("section")
        self.clock = QLabel("00:00:00")
        self.clock.setObjectName("clock")
        header.addWidget(self.stage, 1)
        header.addWidget(self.clock)
        self.bar = QProgressBar()
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        layout.addWidget(self.bar)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        self.log.setPlaceholderText("As mensagens da geração aparecerão aqui.")
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.log)
        panel = QWidget()
        lower = QVBoxLayout(panel)
        lower.setContentsMargins(0, 6, 0, 0)
        tools = QHBoxLayout()
        self.history_title = QLabel()
        self.history_title.setObjectName("section")
        tools.addWidget(self.history_title, 1)
        self.filter = QComboBox()
        self.filter.addItems(["Tudo", "Execuções", "Arquivos MP3"])
        self.filter.currentIndexChanged.connect(self.refresh)
        tools.addWidget(self.filter)
        refresh = QPushButton("Atualizar")
        refresh.clicked.connect(self.refresh)
        tools.addWidget(refresh)
        lower.addLayout(tools)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Data e hora", "Tema", "Episódio / arquivo", "Modo", "Resultado", "Tempo"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for col in (1, 2):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        self.table.cellDoubleClicked.connect(self.open_row)
        lower.addWidget(self.table)
        split.addWidget(panel)
        split.setSizes([130, 230])
        layout.addWidget(split, 1)
        self.apply_config()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.proc = QProcess(self)
        self.proc.setUnixProcessParameters(QProcess.UnixProcessFlag.CreateNewSession)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.read)
        self.proc.finished.connect(self.finish)
        self.proc.errorOccurred.connect(self.error)
        self.cancelled = False

    def apply_config(self):
        cfg = self.config
        self.vault = Path(cfg["vault"]).expanduser().resolve()
        root = self.vault / "Audiobooks"
        self.topic.clear()
        if root.is_dir():
            self.topic.addItems(sorted(p.name for p in root.iterdir()
                                       if p.is_dir() and not p.name.startswith(".")))
        self.topic.setCurrentText(cfg["tema"])
        self.minutes.setValue(cfg["minutos"])
        self.detail.setValue(cfg["detalhe"])
        self.mode.setCurrentText(cfg["modo"])
        self.voice.setText(cfg["voz"])
        self.voice.setEnabled(cfg["tts"] == "kokoro")
        self.settings.setToolTip("Sintetizador: " + cfg["tts"])
        self.episode.setValue(cfg["episodio"])
        self.folder.setEnabled(False)
        self.refresh()

    def refresh(self):
        try:
            rows = prefs.history(self.vault)
        except OSError as exc:
            self.log.appendPlainText(str(exc))
            rows = []
        idx = self.filter.currentIndex()
        self.rows = [row for row in rows if not idx or (idx == 2) == (row[3] == "MP3 no disco")]
        self.history_title.setText(f"Histórico do vault   ·   {len(self.rows)}")
        self.table.setRowCount(len(self.rows))
        for i, row in enumerate(self.rows):
            for j, value in enumerate(row[:-1]):
                item = QTableWidgetItem(value[:19].replace("T", " ") if j == 0 else value)
                item.setToolTip(value + "\n" + row[-1])
                if j == 4:
                    colors = {"Concluído": "#5ce1c2", "Falha": "#ff9eab", "Cancelado": "#ffcb80"}
                    item.setForeground(QColor(colors.get(value, "#abc4f9")))
                self.table.setItem(i, j, item)

    def open_row(self, row, column):
        path = Path(self.rows[row][-1])
        if path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            QMessageBox.warning(self, "Histórico", "O item já não existe no disco.")

    def current(self):
        return dict(self.config, tema=self.topic.currentText().strip(), episodio=self.episode.value(),
                    voz=self.voice.text().strip(), minutos=self.minutes.value(),
                    detalhe=self.detail.value(), modo=self.mode.currentText())

    def preferences(self):
        values = self.current()
        dialog = prefs.Preferences(self, values)
        while dialog.exec():
            candidate = dict(values, **dialog.values())
            if not all(candidate[k] != "" for k in prefs.FIELDS) or not (
                    Path(candidate["vault"]).expanduser() / "Audiobooks").is_dir():
                QMessageBox.warning(self, "Preferências", "Preencha os campos e escolha um vault com a pasta Audiobooks.")
                continue
            if candidate["vault"] != self.config["vault"]:
                candidate.update(tema="", episodio=0)
            try:
                prefs.save_config(candidate)
            except OSError as exc:
                QMessageBox.warning(self, "Preferências", str(exc))
                return
            self.config = candidate
            self.apply_config()
            return

    def launch(self):
        topic = engine.normalize_topic(self.topic.currentText())
        try:
            if not topic or topic.startswith("-"):
                raise ValueError("Informe um tema válido.")
            self.project = engine.find_theme_dir(self.vault, topic, create=False)
            self.dry = self.mode.currentIndex() == 1
            if self.config["tts"] == "kokoro" and not self.voice.text().strip():
                raise ValueError("Informe a voz.")
            self.config = self.current()
            prefs.save_config(self.config)
        except (SystemExit, ValueError, OSError) as exc:
            QMessageBox.warning(self, "Confira o projeto", str(exc))
            return
        args = ["-u", engine.__file__, topic, "--vault", str(self.vault),
                "--detalhe", str(self.detail.value()), "--minutos", str(self.minutes.value()),
                "--tts", self.config["tts"], "--voz", self.voice.text().strip()]
        if self.episode.value():
            args.extend(["--episodio", str(self.episode.value())])
        if self.dry:
            args.append("--dry-run")
        args.extend(["--codex-bin", os.path.expanduser(self.config["codex"]),
                     "--codex-model", self.config["modelo"], "--codex-timeout", str(self.config["timeout"])])
        env = QProcessEnvironment.systemEnvironment()
        codex = Path(self.config["codex"]).expanduser()
        if codex.is_absolute():
            env.insert("PATH", str(codex.parent) + os.pathsep + env.value("PATH"))
        env.insert("KOKORO_PYTHON", os.path.expanduser(self.config["python_kokoro"]))
        env.insert("KOKORO_MODEL_DIR", os.path.expanduser(self.config["modelos_kokoro"]))
        self.proc.setProcessEnvironment(env)
        self.settings.setEnabled(False)
        self.options.setEnabled(False)
        self.start.setEnabled(False)
        self.folder.setEnabled(False)
        self.stop.setEnabled(True)
        self.cancelled = False
        self.log.clear()
        self.stage.setText("Preparando plano")
        self.bar.setRange(0, 0)
        self.heading = ""
        self.started = time.monotonic()
        self.tick()
        self.timer.start(1000)
        self.proc.start(sys.executable, args)

    def tick(self):
        seconds = int(time.monotonic() - self.started)
        self.clock.setText(f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}")

    def read(self):
        while self.proc.canReadLine():
            line = bytes(self.proc.readLine()).decode(errors="replace").rstrip()
            self.log.appendPlainText(line)
            if self.cancelled:
                continue
            if re.match(r"^(Texto|Áudio) \d+/\d+:", line):
                if self.dry:
                    line = line.replace("Áudio ", "Preparação ")
                self.heading = line
                self.stage.setText(line)
                self.bar.setRange(0, 0)
            elif line.startswith("Ep"):
                self.stage.setText(self.heading + "  ·  " + line.partition(": ")[2])
                block = re.search(r"bloco (\d+)/(\d+)", line)
                if block:
                    current, total = map(int, block.groups())
                    self.bar.setRange(0, total)
                    self.bar.setValue(current - 1)
                else:
                    self.bar.setRange(0, 0)

    def cancel(self):
        pid = self.proc.processId()
        if pid <= 0:
            return
        self.cancelled = True
        self.stop.setEnabled(False)
        self.stage.setText("Cancelando…")
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            self.proc.terminate()

    def error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.log.appendPlainText(self.proc.errorString())
            self.finish(1)

    def finish(self, code, status=QProcess.ExitStatus.NormalExit):
        self.read()
        tail = bytes(self.proc.readAllStandardOutput()).decode(errors="replace")
        if tail:
            self.log.appendPlainText(tail)
        self.timer.stop()
        self.tick()
        success = not self.cancelled and not code and status == QProcess.ExitStatus.NormalExit
        self.bar.setRange(0, 1)
        self.bar.setValue(int(success))
        if success:
            message = "Textos preparados" if self.dry else "Audiobook pronto"
        else:
            message = "Geração cancelada" if self.cancelled else "Falha na geração. Consulte o registro abaixo."
        self.stage.setText(message)
        self.settings.setEnabled(True)
        try:
            prefs.record(self.project, self.episode.text(), self.mode.currentText(),
                         "Concluído" if success else "Cancelado" if self.cancelled else "Falha", self.clock.text())
        except OSError as exc:
            self.log.appendPlainText(f"Falha ao gravar histórico: {exc}")
        self.refresh()
        self.options.setEnabled(True)
        self.start.setEnabled(True)
        self.stop.setEnabled(False)
        self.folder.setEnabled(self.project.is_dir())

    def closeEvent(self, event):
        if self.proc.state() != QProcess.ProcessState.NotRunning:
            event.ignore()
            QMessageBox.information(self, "Geração em andamento", "Cancele ou aguarde a geração antes de fechar.")
        else:
            values = self.current()
            if not values["voz"]:
                values["voz"] = self.config["voz"]
            try:
                prefs.save_config(values)
            except OSError as exc:
                QMessageBox.warning(self, "Falha ao salvar preferências", str(exc))
            event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setDesktopFileName("audiobook-generator")
    tema.apply_theme(app)
    try:
        window = Studio()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        QMessageBox.critical(None, "Erro de configuração", f"Confira {prefs.CONFIG}\n{exc}")
        sys.exit(1)
    window.show()
    sys.exit(app.exec())
