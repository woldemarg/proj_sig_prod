import hashlib
from pathlib import Path

import pytest
from ig_common.migrate import Migration, pending, read


def files(directory: Path, *names: str) -> list[Migration]:
    for name in names:
        (directory / name).write_bytes(f"-- {name}\n".encode())
    return read(directory)


def ledger(*migrations: Migration) -> dict[int, tuple[str, str]]:
    return {m.version: (m.name, m.sha256) for m in migrations}


def test_files_are_read_in_version_order_with_their_owner(tmp_path: Path) -> None:
    (tmp_path / "notes.md").write_text("not a migration")
    found = files(tmp_path, "0002_ingestion_batches.sql", "0001_admin_roles.sql")
    assert [(m.version, m.owner) for m in found] == [(1, "admin"), (2, "ingestion")]
    assert found[1].sql == b"-- 0002_ingestion_batches.sql\n"
    assert found[1].sha256 == hashlib.sha256(found[1].sql).hexdigest()


def test_line_endings_do_not_change_the_digest(tmp_path: Path) -> None:
    (tmp_path / "0001_admin_a.sql").write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
    (tmp_path / "0002_admin_b.sql").write_bytes(b"SELECT 1;\nSELECT 2;\n")
    first, second = read(tmp_path)
    assert first.sha256 == second.sha256 == hashlib.sha256(b"SELECT 1;\nSELECT 2;\n").hexdigest()


@pytest.mark.parametrize(
    "name", ["1_admin_roles.sql", "0001-admin-roles.sql", "0001_Admin_roles.sql", "0001_admin.sql"]
)
def test_a_file_outside_the_naming_rule_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match=name):
        files(tmp_path, name)


def test_two_files_with_one_version_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="0001"):
        files(tmp_path, "0001_admin_roles.sql", "0001_ingestion_batches.sql")


def test_only_files_after_the_last_applied_one_are_pending(tmp_path: Path) -> None:
    first, second, third = files(tmp_path, "0001_admin_a.sql", "0002_ingestion_b.sql", "0003_graph_c.sql")
    assert pending([first, second, third], {}) == [first, second, third]
    assert pending([first, second, third], ledger(first, second)) == [third]
    assert pending([first, second, third], ledger(first, second, third)) == []


def test_an_applied_file_that_changed_is_refused(tmp_path: Path) -> None:
    (first,) = files(tmp_path, "0001_admin_a.sql")
    with pytest.raises(ValueError, match="0001_admin_a.sql changed"):
        pending([first], {1: (first.name, "0" * 64)})


def test_an_applied_file_that_is_missing_or_renamed_is_refused(tmp_path: Path) -> None:
    first, second = files(tmp_path, "0001_admin_a.sql", "0002_ingestion_b.sql")
    with pytest.raises(ValueError, match="0002_ingestion_old.sql"):
        pending([first, second], {**ledger(first), 2: ("0002_ingestion_old.sql", second.sha256)})
    with pytest.raises(ValueError, match="0002_ingestion_b.sql"):
        pending([first], ledger(first, second))


def test_a_new_file_before_the_last_applied_one_is_refused(tmp_path: Path) -> None:
    first, second, third = files(tmp_path, "0001_admin_a.sql", "0002_ingestion_b.sql", "0003_graph_c.sql")
    with pytest.raises(ValueError, match="0002_ingestion_b.sql"):
        pending([first, second, third], ledger(first, third))
