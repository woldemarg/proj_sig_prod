"""The ingestion process's configuration (02 §9): the blob store is a directory of this host."""

from pathlib import Path

import pytest
from ig_common.settings import SettingsError
from ig_ingestion.__main__ import directory


def test_a_file_url_names_a_directory_and_any_other_url_stops_the_process(tmp_path: Path) -> None:
    assert directory(tmp_path.as_uri()) == tmp_path
    assert directory("file://localhost" + tmp_path.as_uri().removeprefix("file://")) == tmp_path
    for url in ("http://host/blobs", "file://other-host/blobs", "/blobs", "s3://bucket/blobs"):
        with pytest.raises(SettingsError, match="IG_BLOB_STORE_URL"):
            directory(url)
