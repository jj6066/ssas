from ssas_api.config import Settings


def test_settings_ignore_retired_assistant_environment(monkeypatch):
    monkeypatch.setenv('SSAS_DATABASE_DSN', 'postgresql://test/test')
    monkeypatch.setenv('SSAS_JWT_SECRET', 'j' * 32)
    monkeypatch.setenv('SSAS_OTP_SECRET', 'o' * 32)
    monkeypatch.setenv('SSAS_GOOGLE_MAPS_API_KEY', 'fixture-map-key')
    monkeypatch.setenv('SSAS_GOOGLE_CLIENT_ID', 'fixture-oauth-client')
    monkeypatch.setenv('SSAS_CHAT_BACKEND_TIMEOUT_SECONDS', 'invalid-retired-value')
    monkeypatch.setenv('OPENCLAW_CONFIG_PATH', '/not-an-ssas-resource')
    settings = Settings.from_env()
    assert not any(name.startswith('chat_') for name in settings.__dataclass_fields__)
    assert settings.google_client_id == 'fixture-oauth-client'
    assert settings.google_maps_api_key == 'fixture-map-key'
