# Audiobook Generator

Engine local para criar audiobooks documentais em português a partir de um vault Obsidian. Usa Codex CLI para plano e roteiro, Kokoro ONNX para narração e ffmpeg para o MP3.

## Requisitos

- Python 3, Codex CLI autenticado e `ffmpeg` no PATH.
- Kokoro ONNX (`kokoro-onnx`, `numpy`, `soundfile`) em ambiente Python, mais os arquivos `kokoro-v1.0.onnx` e `voices-v1.0.bin`. Consulte [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) para instalação e modelos.
- Um vault com a pasta `Audiobooks/` e material de pesquisa próprio. Revise o roteiro e as fontes antes de usar o resultado.

Por padrão, o wrapper procura o Python em `~/.local/share/uv/tools/kokoro-tts/bin/python` e os modelos em `~/.local/share/kokoro-tts/models`. Configure `KOKORO_PYTHON` e `KOKORO_MODEL_DIR` se necessário, ou `KOKORO_COMMAND` para outro backend.

```bash
python3 gerar_audiobook.py "História Romana" --vault /caminho/do/vault --check
python3 gerar_audiobook.py "História Romana" --vault /caminho/do/vault --detalhe 6 --minutos 30
```

`--check` verifica dependências sem criar pastas. `--dry-run` ainda chama o Codex e grava planos e textos, mas não sintetiza áudio. `--episodio N` limita a geração; `--force` regenera o plano e os episódios, `--force-episodes` preserva o plano e `--normalize-existing` ajusta textos existentes.

As notas recebem blocos delimitados por marcadores HTML. Texto anterior e texto fora desses blocos são preservados; o conteúdo dentro deles pode ser substituído. MP3s existentes são substituídos somente após o ffmpeg terminar com sucesso. Mantenha backups do vault e evite execuções simultâneas para o mesmo tema.

O comando TTS configurável usa placeholders isolados `$input`, `$output` e `$voice`; seus valores são escapados pelo gerador. O comando em si é executado pelo shell, portanto configure apenas templates confiáveis.

```bash
python3 -m unittest discover -s tests -v
```

Os testes usam mocks e não validam uma geração real ponta a ponta. Modelos e arquivos de áudio não são incluídos no repositório.

## Desenvolvimento e sincronização

Quando instalado em `VAULT/tools/audiobook-generator`, este diretório é o próprio repositório Git e o vault é detectado automaticamente. Um atalho externo pode apontar para este diretório; editar por qualquer um dos caminhos altera os mesmos arquivos. Na instalação local configurada, um temporizador do systemd verifica o repositório a cada cinco minutos, cria um commit para alterações locais e envia para o GitHub. Quando o remoto avançou, ele só atualiza automaticamente se a cópia local estiver limpa e puder avançar sem conflitos; divergências exigem resolução manual. Consulte o estado com `systemctl --user status audiobook-github-sync.timer` e os registros com `journalctl --user -u audiobook-github-sync.service`. Essa automação é configurada no computador, não instalada automaticamente ao clonar o repositório.
