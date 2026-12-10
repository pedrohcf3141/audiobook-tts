# Audiobook TTS

Transforma um livro em audiolivro em MP3, com um arquivo por capítulo, usando o [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) (TTS local, sem internet e sem GPU). Inclui um conversor de **EPUB e PDF para TXT**.

Tudo roda dentro do Docker: Python, dependências, eSpeak, FFmpeg e o modelo de voz já vão na imagem. Na sua máquina você só precisa do Docker e do livro.

## Estrutura

```
audiobook-tts/
├── app/
│   ├── audiobook.py      # narra o TXT e gera os MP3
│   ├── convert.py        # converte EPUB/PDF em TXT
│   └── fileowner.py      # entrega os arquivos gerados para o seu usuário
├── Dockerfile            # imagem com Python, uv, ffmpeg e o modelo Kokoro
├── docker-compose.yml    # serviços "audiobook" e "convert"
├── pyproject.toml        # dependências do projeto (uv)
├── uv.lock               # versões exatas de todas as dependências
├── .env.example
└── README.md
```

As dependências Python são gerenciadas pelo [uv](https://docs.astral.sh/uv/). Dentro da imagem, o `uv sync --frozen` instala exatamente as versões do `uv.lock`, então todo build sai igual.

## Uso rápido

```bash
cp .env.example .env
mkdir -p livros
cp ~/Downloads/MeuLivro.epub livros/

docker compose build                  # 1ª vez: baixa ~350 MB do modelo
docker compose run --rm convert       # livros/MeuLivro.epub -> livros/MeuLivro.txt
# abra livros/MeuLivro.txt e dê uma revisada (veja abaixo)
# no .env: BOOK=MeuLivro.txt
docker compose run --rm audiobook
```

Os MP3 aparecem em `AUDIO_DIR`, com nomes como `01_Chapter_1.mp3` e `02_Prologo.mp3`.

## Variáveis (.env)

| Variável | Padrão | O que faz |
|---|---|---|
| `BOOKS_DIR` | `./livros` | Pasta com os livros (`.epub`, `.pdf`, `.txt`) |
| `BOOK` | — | Nome do `.txt` dentro de `BOOKS_DIR` que será narrado |
| `AUDIO_DIR` | `./audio` | Pasta onde os MP3 serão salvos (é criada se não existir) |
| `UID` / `GID` | `1000` | Dono dos arquivos gerados (veja com `id -u` e `id -g`) |
| `VOICE_MIX` | `pm_santa:0.65,pm_alex:0.25,bm_george:0.10` | Mistura de vozes no formato `voz:peso` |
| `LANGUAGE` | `pt-br` | Idioma do eSpeak para gerar os fonemas |
| `SPEED` | `0.8` | Velocidade da fala (1.0 = normal) |
| `PARAGRAPH_PAUSE` | `1.0` | Pausa entre parágrafos, em segundos |
| `TITLE_PAUSE` | `1.2` | Pausa depois do título do capítulo |
| `CHAPTER_WORD` | `Capítulo` | Palavra falada antes do número ("Capítulo 3" em vez de "3") |
| `PART_WORD` | `Parte` | Palavra falada quando o livro não tem capítulos e é dividido em partes |
| `MP3_BITRATE` | `192k` | Qualidade do MP3 |

## Retomar de onde parou

Se a narração for interrompida, basta rodar de novo. Capítulos que já têm MP3 na pasta de saída são pulados, porque o script verifica pelo número no início do nome (`01_`, `02_`...). Para refazer um capítulo, apague o MP3 dele.

---

## Por que usar TXT

O narrador trabalha com texto puro, e isso é o que dá o melhor resultado:

- **Capítulos detectados automaticamente.** O script procura linhas sozinhas com `1`, `12`, `Capítulo 3`, `Capítulo 3 — Título`, `Prólogo`, `Epílogo` (ou `Chapter`, `Prologue`, `Epilogue`). No TXT isso é fácil de ver e de corrigir à mão.
- **Parágrafos e pausas.** Cada bloco separado por uma linha em branco vira um parágrafo com uma pausa depois.
- **Nada de lixo na narração.** EPUB é um pacote de HTML, CSS e metadados. PDF tem cabeçalhos, números de página e linhas quebradas no meio da frase. Sem conversão, a voz leria tudo isso.
- **Fácil de revisar.** Antes de gastar horas narrando, dá para apagar sumário, agradecimentos e propagandas, e corrigir palavras que a voz pronuncia mal.

## Convertendo EPUB e PDF em TXT

O projeto tem um conversor próprio que roda no mesmo container:

```bash
docker compose run --rm convert                     # converte todos os .epub/.pdf de livros/ que ainda não têm .txt
docker compose run --rm convert MeuLivro.epub       # converte só um arquivo
docker compose run --rm convert A.pdf B.epub        # vários de uma vez
```

O `.txt` é salvo ao lado do original, com o mesmo nome.

**EPUB:** lê os capítulos na ordem do livro. Cada título e cada parágrafo vira um bloco separado por uma linha em branco. Remove marcadores de nota de rodapé, scripts e o índice de navegação. Costuma sair pronto para narrar.

**PDF:** reconstrói os parágrafos a partir das linhas da página:
- junta linhas quebradas e desfaz hifenização (`pala-` + `vra` → `palavra`);
- remove cabeçalhos e rodapés que se repetem nas páginas e os números de página;
- detecta títulos pelo tamanho da fonte (um "1" grande no topo da página vira título de capítulo);
- emenda parágrafos que continuam na página seguinte.

PDF é um formato feito para impressão, não para texto, então **sempre revise o TXT gerado de um PDF**. Layouts com duas colunas, notas de rodapé no meio do texto ou ilustrações podem precisar de ajuste manual.

**PDF escaneado** (imagem da página, sem texto selecionável) não tem texto para extrair. O conversor avisa quando isso acontece. Nesse caso é preciso passar o PDF por um OCR antes, como o `ocrmypdf`:

```bash
docker run --rm -v "$PWD/livros:/data" jbarlow83/ocrmypdf -l por /data/Escaneado.pdf /data/Escaneado-ocr.pdf
```

### Alternativas

- **Pandoc** (só EPUB): `docker run --rm -v "$PWD/livros:/data" -u "$(id -u):$(id -g)" pandoc/core MeuLivro.epub -t plain --wrap=none -o MeuLivro.txt`
- **Calibre**: `ebook-convert MeuLivro.epub MeuLivro.txt --txt-output-encoding=utf-8`
- **convertEPub (site)**: o narrador já remove o cabeçalho que ele insere (`Converted by convertEPub`).

### Depois de converter, confira o TXT

1. **Títulos de capítulo numa linha só**, separados por linhas em branco:

   ```
   Capítulo 1

   Primeiro parágrafo do capítulo...

   Segundo parágrafo...
   ```

2. **Sumário, dedicatória, créditos:** blocos com menos de 400 caracteres depois de um título são ignorados, mas apagar o que não deve ser lido nunca faz mal.
3. **Livro sem capítulos numerados:** o texto é dividido em partes de ~15.000 caracteres (`Parte 1`, `Parte 2`...). Para ter capítulos de verdade, edite os títulos no TXT para o formato acima.

## Vozes disponíveis

Algumas vozes do Kokoro v1.0 úteis para português:

- `pf_dora`: feminina, português
- `pm_alex`, `pm_santa`: masculinas, português
- `bm_george`, `bm_lewis`, `af_heart`...: inglês, úteis só em misturas pequenas para mudar o timbre

Exemplo de voz feminina pura: `VOICE_MIX=pf_dora:1.0`

## Mexendo nas dependências

Você só precisa do uv instalado na sua máquina se quiser mudar dependências (`curl -LsSf https://astral.sh/uv/install.sh | sh`):

```bash
uv add nome-do-pacote        # adiciona e atualiza o uv.lock
uv remove nome-do-pacote
uv lock --upgrade            # atualiza tudo para as versões mais novas permitidas
docker compose build         # reconstrói a imagem com o lock novo
```

Faça commit do `uv.lock` junto com o `pyproject.toml`.

### Rodar sem Docker (opcional)

Se tiver `ffmpeg` instalado e os arquivos do modelo na pasta:

```bash
uv sync
BOOKS_DIR=./livros BOOK=MeuLivro.txt OUTPUT_DIR=./audio \
MODEL_FILE=./kokoro-v1.0.onnx VOICES_FILE=./voices-v1.0.bin \
uv run app/audiobook.py

BOOKS_DIR=./livros uv run app/convert.py MeuLivro.epub
```

## Problemas comuns

- **`Book file not found`**: `BOOK` precisa ser o nome de um `.txt` que esteja dentro de `BOOKS_DIR`.
- **`permission denied` ao rodar `docker`**: rode `sudo usermod -aG docker $USER` e depois `newgrp docker`.
- **Narração lenta**: o Kokoro roda na CPU. Um livro inteiro pode levar horas, então deixe rodando e use a retomada automática se precisar parar.
