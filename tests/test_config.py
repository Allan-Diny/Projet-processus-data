import pytest

from projet.config import PROJECT_ROOT, load_config, rawg_api_key


def test_load_config_reads_the_file():
    config = load_config()
    assert config.data_dir == PROJECT_ROOT / "data"
    assert config.rawg.page_size == 40


def test_data_dir_environment_variable_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert load_config().data_dir == tmp_path


def test_missing_rawg_key_gives_a_clear_message(monkeypatch):
    monkeypatch.delenv("RAWG_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="RAWG_API_KEY is not set"):
        rawg_api_key()
