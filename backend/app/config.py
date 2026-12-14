from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", extra="ignore")

    app_data_dir: Path = BASE_DIR / "data"
    database_url: str = ""

    auth_mode: Literal["dev", "prod"] = "dev"
    dev_user: str = "EMEA\\DEVUSER"
    dev_user_display_name: str = "Entwicklungsbenutzer"
    auth_user_header: str = "X-Remote-User"
    auth_secret_header: str = "X-Gateway-Secret"
    auth_shared_secret: str = Field(default="", repr=False)

    initial_admins: str = ""
    order_form_template: Path | None = None

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        self.app_data_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{(self.app_data_dir / 'studyflow.db').as_posix()}"

    @property
    def resolved_order_form_template(self) -> Path:
        return self.order_form_template or self.app_data_dir / "templates" / "GEFO0802 Materialanforderung.xls"

    @property
    def initial_admin_list(self) -> list[str]:
        return [u.strip() for u in self.initial_admins.split(",") if u.strip()]

    @property
    def frontend_dist(self) -> Path:
        return BASE_DIR / "frontend" / "dist"


def get_settings() -> Settings:
    return Settings()
