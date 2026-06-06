import pytest
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source
from framewise.sources.service import add_source, list_sources, SourceError


def _session(tmp_db_url):
    eng = make_engine(tmp_db_url); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_add_source_inside_root_succeeds(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    sub = root / "movies"; sub.mkdir()
    Session = _session(tmp_db_url)
    with Session() as s:
        src = add_source(s, str(sub), label="Movies", roots=[root])
        s.commit()
        assert src.root_path == str(sub.resolve())
        assert [x.label for x in list_sources(s)] == ["Movies"]


def test_add_source_outside_roots_rejected(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    outside = tmp_path / "secret"; outside.mkdir()
    Session = _session(tmp_db_url)
    with Session() as s:
        with pytest.raises(SourceError):
            add_source(s, str(outside), label="Nope", roots=[root])


def test_add_source_nonexistent_dir_rejected(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    Session = _session(tmp_db_url)
    with Session() as s:
        with pytest.raises(SourceError):
            add_source(s, str(root / "ghost"), label="Ghost", roots=[root])


def test_add_source_relative_subpath_joins_root(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    (root / "Family").mkdir()
    Session = _session(tmp_db_url)
    with Session() as s:
        src = add_source(s, "Family", label="Fam", roots=[root])   # plain folder name
        s.commit()
        assert src.root_path == str((root / "Family").resolve())   # joined under the root


def test_add_source_relative_escape_rejected(tmp_db_url, tmp_path):
    root = tmp_path / "media"; root.mkdir()
    (tmp_path / "secret").mkdir()
    Session = _session(tmp_db_url)
    with Session() as s:
        with pytest.raises(SourceError):
            add_source(s, "../secret", label="Esc", roots=[root])   # ../ can't escape the root
