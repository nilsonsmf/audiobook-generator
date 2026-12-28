# Audiobook Generator

Engine local para criar audiobooks documentais em português a partir de um vault Obsidian. Usa Codex CLI para plano e roteiro, Chatterbox PT-BR ou Kokoro ONNX para narração e ffmpeg para o MP3.

## Requisitos

- Python 3, Codex CLI autenticado e `ffmpeg` no PATH.
- Para `--tts kokoro`, Kokoro ONNX (`kokoro-onnx`, `numpy`, `soundfile`) em ambiente Python, mais os arquivos `kokoro-v1.0.onnx` e `voices-v1.0.bin`. Consulte [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) para instalação e modelos.
- Um vault com a pasta `Audiobooks/` e material de pesquisa próprio. Revise o roteiro e as fontes antes de usar o resultado.

O sintetizador padrão é Chatterbox PT-BR. A CLI inicia um processo por episódio, carrega o modelo uma vez e acompanha a síntese por blocos. A instalação local pode ser indicada com `CHATTERBOX_DIR`. O diretório deve conter `venv/bin/python`, um ambiente com Chatterbox, PyTorch/Torchaudio e SoundFile, e uma pasta `weights/` com `t3_pt_br.safetensors`, `s3gen_v3.safetensors`, `grapheme_mtl_merged_expanded_v1.json`, `ve.pt` e `conds.pt`. Os três primeiros pertencem ao [modelo PT-BR](https://huggingface.co/ResembleAI/Chatterbox-Multilingual-pt-br). Os dois últimos são do [Chatterbox](https://huggingface.co/ResembleAI/chatterbox). Como na versão usada no teste local, o runtime pode ter dependências adicionais em `extra/`. Configure `CHATTERBOX_DEVICE=cpu` se for rodar sem GPU.

Para o Kokoro, o wrapper procura o Python em `~/.local/share/uv/tools/kokoro-tts/bin/python` e os modelos em `~/.local/share/kokoro-tts/models`. Configure `KOKORO_PYTHON` e `KOKORO_MODEL_DIR` se necessário. `--tts kokoro` seleciona essa opção. Templates já configurados por `--kokoro-command` ou `KOKORO_COMMAND` continuam sendo reconhecidos quando o sintetizador não é selecionado explicitamente.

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

Quando instalado em `VAULT/tools/audiobook-generator`, este diretório é o próprio repositório Git e o vault é detectado automaticamente. Um atalho externo pode apontar para este diretório; editar por qualquer um dos caminhos altera os mesmos arquivos. A sincronização com o GitHub é manual. Para receber alterações remotas, revise o estado local e execute `git pull --ff-only`. Para enviar alterações locais, use `git add`, `git commit` e `git push` após revisá-las.

## Interface gráfica opcional

No Linux, com PyQt6 (Qt 6.7 ou superior) e PyYAML instalados, execute `python3 interface.py`. A janela inicia a CLI em outro processo e acompanha somente a geração iniciada nela. A barra mostra os blocos concluídos do episódio durante a síntese. As etapas sem contagem usam uma indicação de atividade.

Em **Preferências**, configure o vault, o tempo por episódio, o detalhe, o modo, o Codex e o sintetizador. A voz editável é usada pelo Kokoro. A janela salva as opções locais em `~/.config/audiobook-generator/config.yaml` e o resultado das execuções em `~/.local/state/audiobook-generator/historico.jsonl`, respeitando os diretórios XDG. A tabela também mostra os MP3 encontrados no vault pela data de modificação. Clique duas vezes para abrir um arquivo ou a pasta de uma execução.

A CLI continua independente de Qt, YAML e da configuração da janela. Agentes e scripts podem chamar `python3 -u gerar_audiobook.py "Tema" --vault /caminho/do/vault`, ler a saída durante a execução e verificar o código de saída. Use `--check` para conferir a instalação sem gerar conteúdo.
