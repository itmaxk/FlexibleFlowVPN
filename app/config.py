"""Application settings."""

from pathlib import Path

from pydantic_settings import BaseSettings


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


class Settings(BaseSettings):
    host: str = "127.0.0.1"
    port: int = 8000
    debug: bool = False
    public_base_url: str = ""
    db_path: str = str(DATA_DIR / "vpn_manager.db")
    secret_key_path: str = str(DATA_DIR / ".secret_key")
    manager_password: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    model_config = {"env_prefix": "VPN_"}


settings = Settings()
