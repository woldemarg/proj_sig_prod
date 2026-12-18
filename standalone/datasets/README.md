# The datasets service

Files uploaded together become a dataset: each is parsed once into text, on this machine, and kept in a local folder
that a corpus is built from. It reads PDF, DOCX and PPTX through the `knowledge-extraction` library, and takes `.txt`
and `.md` files as they are. One bad file fails alone.

A processed dataset is sent to a corpus of its own through the stack's ingestion API: each file's text (`doc.md` of
what the library wrote, or the text file itself) becomes a document, the corpus is sealed, and the stack builds the
graph. The rest of what the library wrote stays in the folder.

It is a project of its own, outside the workspace: the library needs Python 3.14, the stack's services run on 3.15.
The library's repository is private, so this machine needs access to it.

## Once a machine

```sh
sh standalone/datasets/prepare.sh
```

It builds the library's wheel, which the image installs, sets up the service's environment and downloads the
library's models, at the revisions it pins, to where it reads them: `~/.cache/docling/models` (page layout, tables)
and `~/.EasyOCR/model` (scanned pages), about 600 MB. Without the models a PDF fails with the model it lacks named;
DOCX, PPTX and text files are still read. Run it again after the library's version changes.

## On this machine

```sh
cd standalone/datasets
IG_API_TOKEN=<the operator's token> IG_DATASETS_DIR=<a folder outside the repository> uv run python -m ig_datasets
```

| Variable | Default | |
|---|---|---|
| `IG_API_TOKEN` | required | the stack's token of a role that registers and seals, `operator` |
| `IG_DATASETS_DIR` | required | the datasets' folder |
| `IG_DATASETS_API_URL` | `http://127.0.0.1:8080` | the stack's proxy |
| `IG_DATASETS_HTTP_HOST` | `127.0.0.1` | a container sets `0.0.0.0`, behind the proxy |
| `IG_DATASETS_HTTP_PORT` | `8087` | |
| `IG_DATASETS_MAX_FILE_BYTES` | 200 MiB | the largest file taken |
| `IG_DATASETS_VLM_MODEL` | none | a vision model of Ollama's, as `ollama list` names it: see below |
| `IG_DATASETS_OLLAMA_URL` | this machine's | Ollama's address; the stack's override file names the host's |

| Request | Role | |
|---|---|---|
| `POST /v1/datasets` `{title}` | curator | a new dataset |
| `POST /v1/datasets/{id}/files` (multipart `file`) | curator | one file added, until the processing starts |
| `POST /v1/datasets/{id}:process` | curator | every file queued; later, the files that failed queued again |
| `POST /v1/datasets/{id}:build` `{corpus_id}` | operator | the dataset queued for a corpus that exists and holds nothing else |
| `GET /v1/datasets` | reader | the datasets, the newest first, with their files counted by state |
| `GET /v1/datasets/{id}` | reader | each file's state, and why it failed or what to check |

The identity comes in `X-User-Id` and `X-User-Roles`, which the stack's proxy sets: nothing but the proxy, or this
machine, should reach the service.

## A vision model through Ollama

Without one, OCR reads a scanned page as plain text. With `IG_DATASETS_VLM_MODEL` naming a vision model that Ollama on
this machine serves, the library has it read each scanned page whole, its tables and pictures included, and describe
every picture of a PDF with a text layer, and of a DOCX or PPTX; the descriptions go into the text, and so into the
graph. Nothing leaves the machine, but each picture is a request of the model, of tens of seconds on a laptop: a PDF
with many pictures takes much longer. The library's notes recommend `qwen3.5:4b` (as a GGUF,
`hf.co/unsloth/Qwen3.5-4B-GGUF:Q8_0`).

```sh
ollama pull hf.co/unsloth/Qwen3.5-4B-GGUF:Q8_0
```

Keep Ollama running while a dataset is processed. A file it cannot serve fails with the library's reason, which names
the setting as the library's own command line does, `OLLAMA_MODEL`: Ollama away, the model not pulled, or a model that
reads no images. Process the failed files again once it can.

## In the stack

An override file adds the service to the stack; without it the stack runs as it does. After `prepare.sh`, from the
repository's root, with `IG_DATASETS_DIR` in your copy of `env.sample`, outside the repository:

```sh
docker compose --env-file <your copy of env.sample> -f deploy/compose/compose.yaml \
  -f deploy/compose/datasets.yaml up --wait --build
```

The container reads the models `prepare.sh` downloaded, and takes up to 10 GB of memory; a file that needs more fails
alone.

## Checks

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest`.
