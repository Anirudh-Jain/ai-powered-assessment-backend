import pytest
from pydantic import ValidationError

from src.config import Settings


def test_startup_errors_do_not_reveal_secrets(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError) as error:
        Settings(
            _env_file=None, DATABASE_URL="postgres://u:hunter2@h/d", AI_API_KEY="k"
        )
    assert "JWT_SECRET" in str(error.value)
    assert "hunter2" not in str(error.value)
    assert "input_value" not in str(error.value)
