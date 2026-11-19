import pytest

from herdr_latex.document import ConflictError, Document, create_file


def test_conflict_preserves_both_versions(tmp_path):
    path = tmp_path / "paper.tex"
    path.write_text("original\n")
    document = Document(path)
    path.write_text("agent edit\n")
    with pytest.raises(ConflictError):
        document.save("human edit\n")
    assert path.read_text() == "agent edit\n"
    backup = document.save("human edit\n", overwrite=True)
    assert backup.read_text() == "agent edit\n"
    assert path.read_text() == "human edit\n"
    assert not document.changed_on_disk()


def test_save_preserves_crlf_and_permissions(tmp_path):
    path = tmp_path / "paper.tex"
    path.write_bytes(b"one\r\ntwo\r\n")
    path.chmod(0o640)
    document = Document(path)
    assert document.text == "one\ntwo\n"
    document.save("one\nthree\n")
    assert path.read_bytes() == b"one\r\nthree\r\n"
    assert path.stat().st_mode & 0o777 == 0o640


def test_deleted_source_does_not_get_recreated_by_save(tmp_path):
    path = tmp_path / "paper.tex"
    path.write_text("original")
    document = Document(path)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        document.save("unsaved")
    assert not path.exists()


@pytest.mark.parametrize("kind", ["file", "symlink"])
def test_new_file_never_overwrites_existing_entries(tmp_path, kind):
    path = tmp_path / "paper.tex"
    if kind == "file":
        path.write_text("existing work")
    else:
        path.symlink_to(tmp_path / "missing.tex")
    with pytest.raises(ValueError, match="already exists"):
        create_file(path)
    if kind == "file":
        assert path.read_text() == "existing work"
    else:
        assert path.is_symlink()
        assert not (tmp_path / "missing.tex").exists()
