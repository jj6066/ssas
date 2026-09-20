from ssas_api.config import Settings


def configure_required_environment(monkeypatch):
    monkeypatch.setenv("SSAS_DATABASE_DSN", "postgresql://test/test")
    monkeypatch.setenv("SSAS_JWT_SECRET", "j" * 32)
    monkeypatch.setenv("SSAS_OTP_SECRET", "o" * 32)


def test_default_chat_backend_uses_ssas_service_on_port_7504(monkeypatch):
    configure_required_environment(monkeypatch)
    monkeypatch.delenv("SSAS_CHAT_BACKEND_URL", raising=False)

    settings = Settings.from_env()

    assert settings.chat_backend_url == "http://127.0.0.1:7504/api/chat"


def test_chat_backend_url_can_still_be_overridden(monkeypatch):
    configure_required_environment(monkeypatch)
    monkeypatch.setenv(
        "SSAS_CHAT_BACKEND_URL",
        "http://127.0.0.1:9754/custom-chat",
    )

    settings = Settings.from_env()

    assert settings.chat_backend_url == "http://127.0.0.1:9754/custom-chat"
