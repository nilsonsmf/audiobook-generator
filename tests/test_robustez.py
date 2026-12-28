import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'gerar_audiobook.py'
spec = importlib.util.spec_from_file_location('audiobook_engine', SCRIPT)
engine = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = engine
spec.loader.exec_module(engine)


class Robustez(unittest.TestCase):
    def test_check_nao_cria_tema(self):
        with tempfile.TemporaryDirectory() as root:
            vault = Path(root)
            (vault / 'Audiobooks').mkdir()
            path = engine.find_theme_dir(vault, 'Novo Tema', create=False)
            self.assertFalse(path.exists())
            with self.assertRaises(ValueError):
                engine.find_theme_dir(vault, '../fora')

    def test_blocos_longos(self):
        text = 'palavra ' * 1000
        chunks = engine.split_text_for_tts(text, 100)
        self.assertTrue(all(len(c) <= 100 for c in chunks))
        self.assertEqual(' '.join(chunks).split(), text.split())

    def test_shell_escapa_voz_e_caminhos(self):
        config = engine.parse_args(['tema', '--tts', 'kokoro', '--voz', "x'; touch /tmp/injecao; '"])
        with tempfile.TemporaryDirectory(prefix="audio' ") as root:
            input_path, output_path = Path(root) / 'entrada', Path(root) / 'saida'
            input_path.write_text('texto')
            with patch.object(engine.subprocess, 'run') as run:
                run.return_value.returncode = 1
                run.return_value.stderr = ''
                with self.assertRaises(RuntimeError):
                    engine.run_kokoro(config, input_path, output_path)
                import shlex
                args = shlex.split(run.call_args.args[0])
                self.assertIn(config.voice, args)
                self.assertIn(str(input_path), args)

    def test_blocos_gerados_preservam_texto_manual(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'nota.md'
            path.write_text('# Nota\n\nEdição manual\n')
            engine.write_generated_block(path, 'ep01', 'gerado')
            engine.write_generated_block(path, 'ep01', 'revisado')
            content = path.read_text()
            self.assertIn('Edição manual', content)
            self.assertIn('revisado', content)
            self.assertNotIn('\ngerado\n', content)

    def test_plano_rejeita_numeros_duplicados(self):
        with self.assertRaises(ValueError):
            engine.validate_plan({'episodes': [{'number': 1}, {'number': 1}]})

    def test_ffmpeg_falha_preserva_mp3(self):
        with tempfile.TemporaryDirectory() as root:
            paths = engine.build_paths(Path(root))
            paths.wav_dir.mkdir(parents=True)
            paths.audio_dir.mkdir()
            config = engine.parse_args(['tema', '--tts', 'kokoro', '--force'])
            episode = {'episode': 1, 'title': 'Titulo', 'narration_text': 'Texto'}
            final = paths.audio_dir / f'{Path(root).name} - Ep01 - Titulo.mp3'
            final.write_bytes(b'original')
            with patch.object(engine, 'run_kokoro'), patch.object(engine, 'run') as run:
                run.return_value.returncode = 1
                run.return_value.stderr = 'erro'
                with self.assertRaises(RuntimeError):
                    engine.synthesize_episode(config, paths, episode, 1)
            self.assertEqual(final.read_bytes(), b'original')


if __name__ == '__main__':
    unittest.main()
