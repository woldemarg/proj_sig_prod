#!/bin/sh
# Everything the datasets service needs before its first start, once a machine:
#   - the parser's wheel in wheels/, which its image installs: the parser's repository is private, so it is built here,
#     with this machine's own access to it, and no credential enters the image;
#   - the parser's models, at the revisions it pins, where it reads them: ~/.cache/docling/models (page layout,
#     tables) and ~/.EasyOCR/model (scanned pages); without them a PDF fails, and DOCX and PPTX are still read.
# Run it again at any time, as after the parser's version changes: what is there already is not downloaded again.
set -eu

KE_VERSION=0.5.1  # the version pyproject.toml pins
cd "$(dirname "$0")"  # the service's own folder, whatever folder it is run from
DOCLING="$HOME/.cache/docling/models"

uvx --python 3.14 pip wheel --no-deps --wheel-dir wheels \
  "git+https://github.com/a1-team-gh/knowledge-extraction@v$KE_VERSION"
uv sync
uv run hf download docling-project/docling-layout-heron \
  --revision 8f39ad3c0b4c58e9c2d2c84a38465abf757272d8 \
  --local-dir "$DOCLING/docling-project--docling-layout-heron"
uv run hf download docling-project/docling-models \
  --revision fc0f2d45e2218ea24bce5045f58a389aed16dc23 \
  --local-dir "$DOCLING/docling-project--docling-models"
uv run python -c "import easyocr; easyocr.Reader(['uk', 'ru', 'en'], gpu=False)"

echo "Ready: the parser's wheel in $(pwd)/wheels, its models in $DOCLING and $HOME/.EasyOCR/model"
