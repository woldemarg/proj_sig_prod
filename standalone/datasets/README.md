# The datasets service

Files uploaded together become a dataset: each is parsed once into text, on this machine, and kept in a local folder
that a corpus is built from. It reads PDF, DOCX and PPTX through the `knowledge-extraction` library, and takes `.txt`
and `.md` files as they are. One bad file fails alone.

A processed dataset is sent to a corpus of its own through the stack's ingestion API: each file's text (`doc.md` of
what the library wrote, or the text file itself) becomes a document, the corpus is sealed, and the stack builds the
graph. The rest of what the library wrote stays in the folder.

It is a project of its own, outside the workspace: the library needs Python 3.14, the stack's services run on 3.12.
The library's repository is private, so `uv sync` needs access to it; its layout, table and OCR models are provisioned
as its README says.

```sh
cd standalone/datasets
uv sync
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

## In the stack

An override file adds the service to the stack; without it the stack runs as it does. Build the library's wheel first,
with your own access to its repository, so that none enters the image (from `standalone/datasets`):

```sh
uvx --python 3.14 pip wheel --no-deps --wheel-dir wheels "git+https://github.com/a1-team-gh/knowledge-extraction@v0.5.1"
```

Then, from the repository's root:

```sh
IG_DATASETS_DIR=<a folder outside the repository> docker compose -f deploy/compose/compose.yaml \
  -f deploy/compose/datasets.yaml up --wait --build
```

The library's models are read from where its README puts them, `~/.cache/docling/models` and `~/.EasyOCR/model`. The
container takes up to 10 GB of memory; a file that needs more fails alone.

## Checks

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest`.
