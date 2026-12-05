"""Contracts for the conservative documentation-only classifier."""

import gzip
from importlib import util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
CLASSIFIER = ROOT / "scripts" / "ci" / "docs_only.py"


def _classifier():
    assert CLASSIFIER.is_file()
    spec = util.spec_from_file_location("ci_docs_only", CLASSIFIER)
    assert spec is not None and spec.loader is not None
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _runtime_root(tmp_path: Path) -> Path:
    for directory in ("tests", "scripts", "contract", "src", ".github"):
        (tmp_path / directory).mkdir()
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'fixture'\n", encoding="utf-8")
    (tmp_path / "GLOSSARY.md").write_text("# Terms\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("path", ["docs/x.md", "docs/guides/nested/page.md"])
def test_only_docs_markdown_paths_are_path_only_documentation(path):
    classifier = _classifier()
    assert classifier.is_docs_only([path])


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "docs/x.txt",
        "docs",
        "docs/../README.md",
        "/docs/x.md",
        "docs\\x.md",
        "tests/test_example.py",
    ],
)
def test_root_markdown_and_unsafe_paths_are_not_documentation(path):
    assert not _classifier().is_docs_only([path])


def test_empty_change_list_is_not_documentation():
    assert not _classifier().is_docs_only([])


def test_compressed_json_fixture_references_are_scanned(tmp_path):
    root = _runtime_root(tmp_path)
    fixture = root / "tests" / "records.json.gz"
    fixture.write_bytes(gzip.compress(br'{"path":"docs\/guides\/used.md"}'))
    classifier = _classifier()
    unused = classifier.classify_paths(["docs/guides/unused.md"], root=root)
    used = classifier.classify_paths(["docs/guides/used.md"], root=root)
    assert unused.docs_only
    assert not used.docs_only and "runtime reference" in used.reason


@pytest.mark.parametrize("name, data", [
    pytest.param("fixture.json.gz", b"not gzip", id="invalid-gzip-header"),
    pytest.param("fixture.json.gz", gzip.compress(b"{}", mtime=0)[:-3], id="truncated-gzip"),
    pytest.param("fixture.json.gz", gzip.compress(b"not json", mtime=0), id="invalid-json"),
    pytest.param("fixture.json.gz", gzip.compress(b"\xff", mtime=0), id="invalid-utf8"),
    pytest.param("fixture.unknown", b"\xff\x00", id="unknown-binary"),
])
def test_unreadable_test_fixture_keeps_full_validation(tmp_path, name, data):
    root = _runtime_root(tmp_path)
    (root / "tests" / name).write_bytes(data)
    result = _classifier().classify_paths(["docs/example.md"], root=root)
    assert not result.docs_only and result.reason == "runtime reference scan unavailable"


def test_compressed_json_limit_counts_uncompressed_bytes(tmp_path, monkeypatch):
    root = _runtime_root(tmp_path)
    classifier = _classifier()
    monkeypatch.setattr(classifier, "MAX_JSON_FIXTURE_BYTES", 100)
    fixture = root / "tests" / "records.json.gz"
    fixture.write_bytes(gzip.compress(b" " * 98 + b"{}"))
    assert classifier.classify_paths(["docs/example.md"], root=root).docs_only
    fixture.write_bytes(gzip.compress(b" " * 99 + b"{}"))
    assert not classifier.classify_paths(["docs/example.md"], root=root).docs_only


def test_runtime_references_make_a_changed_documentation_file_nonselectable(tmp_path):
    root = _runtime_root(tmp_path)
    (root / "tests" / "test_reference.py").write_text(
        "DOC = 'docs/guides/used.md'\n", encoding="utf-8"
    )
    result = _classifier().classify_paths(["docs/guides/used.md"], root=root)
    assert not result.docs_only
    assert "runtime reference" in result.reason


def test_mjs_and_glossary_references_are_in_the_runtime_corpus(tmp_path):
    root = _runtime_root(tmp_path)
    (root / "scripts" / "check.mjs").write_text(
        "const path = 'docs/guides/used.md';\n", encoding="utf-8"
    )
    (root / "GLOSSARY.md").write_text(
        "The canonical page is docs/guides/glossary.md.\n", encoding="utf-8"
    )
    classifier = _classifier()
    assert not classifier.classify_paths(["docs/guides/used.md"], root=root).docs_only
    assert not classifier.classify_paths(["docs/guides/glossary.md"], root=root).docs_only


def test_python_comments_are_removed_but_python_strings_remain(tmp_path):
    root = _runtime_root(tmp_path)
    (root / "src" / "module.py").write_text(
        "# docs/guides/comment-only.md\nVALUE = 'docs/guides/source-string.md'\n",
        encoding="utf-8",
    )
    classifier = _classifier()
    assert classifier.classify_paths(["docs/guides/comment-only.md"], root=root).docs_only
    assert not classifier.classify_paths(["docs/guides/source-string.md"], root=root).docs_only


def test_symlinked_changed_documentation_is_rejected(tmp_path):
    root = _runtime_root(tmp_path)
    target = root / "outside.md"
    target.write_text("outside\n", encoding="utf-8")
    link = root / "docs" / "linked.md"
    link.parent.mkdir(exist_ok=True)
    link.symlink_to(target)
    result = _classifier().classify_paths(["docs/linked.md"], root=root)
    assert not result.docs_only
    assert "outside docs/**/*.md" in result.reason


def test_dangling_symlinked_changed_documentation_is_rejected(tmp_path):
    root = _runtime_root(tmp_path)
    link = root / "docs" / "dangling.md"
    link.parent.mkdir(exist_ok=True)
    link.symlink_to(root / "missing.md")
    result = _classifier().classify_paths(["docs/dangling.md"], root=root)
    assert not result.docs_only
    assert "outside docs/**/*.md" in result.reason


def test_dangling_parent_symlinked_documentation_is_rejected(tmp_path):
    root = _runtime_root(tmp_path)
    (root / "docs").mkdir()
    parent = root / "docs" / "missing"
    parent.symlink_to(root / "does-not-exist", target_is_directory=True)
    result = _classifier().classify_paths(["docs/missing/page.md"], root=root)
    assert not result.docs_only
    assert "outside docs/**/*.md" in result.reason


def test_cli_path_arguments_use_the_repository_runtime_corpus(capsys):
    classifier = _classifier()
    assert classifier.main(["docs/guides/release-rules.md"]) == 0
    output = capsys.readouterr().out
    assert "docs_only=false" in output
    assert "runtime reference" in output


def test_basename_collision_does_not_mark_nested_doc_as_runtime_referenced(tmp_path):
    root = _runtime_root(tmp_path)
    (root / "tests" / "test_readme.py").write_text(
        "ROOT_README = 'README.md'\n", encoding="utf-8"
    )
    (root / "docs").mkdir()
    (root / "docs" / "README.md").write_text("# Docs index\n", encoding="utf-8")
    result = _classifier().classify_paths(["docs/README.md"], root=root)
    assert result.docs_only, result.reason


def test_python_docstrings_in_tests_do_not_mark_docs_as_runtime_referenced(tmp_path):
    root = _runtime_root(tmp_path)
    (root / "tests" / "test_doc_citation.py").write_text(
        '"""See docs/design/cited-in-docstring.md for context."""\n'
        'def test_one():\n'
        '    """Also cites docs/design/cited-in-fn-doc.md."""\n'
        '    value = "docs/design/actual-literal.md"\n'
        '    assert value\n',
        encoding="utf-8",
    )
    classifier = _classifier()
    assert classifier.classify_paths(["docs/design/cited-in-docstring.md"], root=root).docs_only
    assert classifier.classify_paths(["docs/design/cited-in-fn-doc.md"], root=root).docs_only
    assert not classifier.classify_paths(["docs/design/actual-literal.md"], root=root).docs_only
