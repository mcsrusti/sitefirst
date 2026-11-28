import os
import tempfile
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="sitefirst-test-"))
os.environ["SITEFIRST_DATA"] = str(ROOT)
os.environ["SITEFIRST_DB"] = str(ROOT / "data" / "sitefirst.db")
os.environ["SITEFIRST_WORKER"] = "0"

import pytest

from app import app as flask_app


@pytest.fixture()
def client():
    flask_app.config["TESTING"] = True
    return flask_app.test_client()
