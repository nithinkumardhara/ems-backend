from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache

class Settings(BaseSettings):
    """Centralized, typed application configuration loaded from environment."""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)
    app_name: str = "Employee Management System"
    environment: str = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    database_url: str
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    google_allowed_domains: str = ""
    frontend_url: str = "http://localhost:3000"
    organization_timezone: str = "Asia/Kolkata"
    gps_max_accuracy_meters: float = 100
    regularization_window_days: int = 7
    working_hours_per_day: float = 8
    cors_origins: str = "http://localhost:3000"
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""

    @property
    def allowed_domains(self) -> set[str]:
        return {x.strip().lower() for x in self.google_allowed_domains.split(",") if x.strip()}
    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
