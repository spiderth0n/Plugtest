from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixture_dir():
    def get(name: str) -> Path:
        return FIXTURES / name

    return get
