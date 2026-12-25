from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"
TABLE = APP.parents[1] / "data" / "processed" / "games.parquet"

pytestmark = pytest.mark.skipif(not TABLE.exists(), reason="the games table has not been built")


def test_app_starts_without_error():
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    assert app.title[0].value.startswith("Jeux vidéo")
    assert len(app.tabs) == 4


def test_app_filters_change_the_number_of_games():
    app = AppTest.from_file(str(APP), default_timeout=60).run()
    total = app.metric[0].value  # "Jeux après filtres", in the sidebar
    app.slider[0].set_value((2015, 2015)).run()
    assert not app.exception
    assert app.metric[0].value != total
