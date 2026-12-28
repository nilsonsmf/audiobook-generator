import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from interface import QApplication, Studio, QTimer, prefs
except ModuleNotFoundError as error:
    if error.name not in ("PyQt6", "yaml"):
        raise
    raise unittest.SkipTest("Dependências opcionais da interface ausentes")


class InterfaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        files = patch.multiple(prefs, CONFIG=self.root/"config.yaml", HISTORY=self.root/"runs.jsonl")
        files.start()
        self.addCleanup(files.stop)
        self.project = self.root / "Audiobooks" / "Teste"
        build = self.project / "build"
        (build/"texto").mkdir(parents=True)
        ep = dict(number=1, title="Teste", objective="teste", estimated_minutes=5,
                  previous_connection="", next_hook="")
        (build/"plano-capitulos.json").write_text(json.dumps(dict(episodes=[ep])))
        data = dict(episode=1, title="Teste", documentary_script="Teste",
                    narration_text="Este é um teste de narração em português.")
        (build/"texto/Ep01.json").write_text(json.dumps(data))
        self.w = Studio(self.root)
        self.w.topic.setCurrentIndex(0)
        self.w.config["codex"] = sys.executable

    def run_job(self):
        self.w.start.click()
        self.assertTrue(self.w.proc.waitForFinished(15000))
        self.assertTrue(self.w.start.isEnabled())

    def test_preferences_history(self):
        def edit():
            dialog = self.app.activeModalWidget()
            dialog.fields["minutos"].setValue(19)
            dialog.accept()

        QTimer.singleShot(0, edit)
        self.w.settings.click()
        self.w.mode.setCurrentIndex(1)
        self.run_job()
        self.w.episode.setValue(2)
        self.run_job()
        self.w.close()
        reopened = Studio(self.root)
        self.assertEqual(reopened.minutes.value(), 19)
        self.assertEqual(reopened.episode.value(), 2)
        self.assertCountEqual([row[4] for row in reopened.rows], ["Concluído", "Falha"])
        self.assertFalse(list(self.project.glob("Audio/*.mp3")))

    def test_cancellation(self):
        self.w.config["tts"] = "kokoro"
        with patch.dict(os.environ, KOKORO_COMMAND="sleep 20"):
            self.w.start.click()
            self.assertTrue(self.w.proc.waitForStarted())
            self.w.stop.click()
            self.assertTrue(self.w.proc.waitForFinished(3000))
            self.assertEqual(self.w.rows[0][4], "Cancelado")
