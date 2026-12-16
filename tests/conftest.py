import os

import pytest

from app.db import connect

# Tests never call the real AI, even if a key is configured.
os.environ["OUTBOUND_SAMPLE_MODE"] = "1"


@pytest.fixture
def conn():
    connection = connect(":memory:")
    yield connection
    connection.close()
