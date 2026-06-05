import pytest


@pytest.fixture()
def tmp_db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'framewise.db'}"
