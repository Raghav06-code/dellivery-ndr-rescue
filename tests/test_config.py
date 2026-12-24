from app.config import Settings


def test_settings_defaults_include_local_database():
    value = Settings(_env_file=None)
    assert value.database_url.startswith("sqlite:")
    assert value.eval_mode is False
