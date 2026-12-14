"""Settings read from the environment. No secrets live in the code."""
from dataclasses import dataclass
from functools import lru_cache
import os
import secrets


def _normalise_database_url(url: str) -> str:
    # Hosts hand out postgres://, which SQLAlchemy 2 no longer accepts.
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


def _default_redis_url() -> str:
    # No Redis configured means the counters live in this process. On a
    # single instance that is correct. A Redis URL that is configured but
    # unreachable is a different case: the guard fails closed there.
    return "memory://"


def _default_database_url() -> str:
    # On Vercel only /tmp is writable. The data is rebuilt from data/*.csv.
    if os.environ.get("VERCEL"):
        return "sqlite:////tmp/cardwatch.db"
    return "sqlite:///./cardwatch.db"


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    secret_key: str
    app_env: str
    demo_email: str
    demo_password: str
    session_hours: int
    shadow_mode: bool
    public_demo: bool
    traffic_key: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    app_env = os.environ.get("APP_ENV", "development")
    secret_key = os.environ.get("SECRET_KEY", "")
    if not secret_key:
        if app_env == "production":
            raise RuntimeError("SECRET_KEY must be set in production")
        # A random key per process is fine for local work: sessions simply end on restart.
        secret_key = secrets.token_hex(32)

    return Settings(
        database_url=_normalise_database_url(os.environ.get("DATABASE_URL") or "") or _default_database_url(),
        redis_url=(os.environ.get("REDIS_URL") or "").strip() or _default_redis_url(),
        secret_key=secret_key,
        app_env=app_env,
        demo_email=os.environ.get("DEMO_EMAIL", "demo@cardwatch.ng"),
        demo_password=os.environ.get("DEMO_PASSWORD", "cardwatch-demo"),
        session_hours=int(os.environ.get("SESSION_HOURS", "12")),
        shadow_mode=(os.environ.get("SHADOW_MODE", "").strip().lower() in {"1", "true", "yes", "on"}),
        # A bank install asks officers to sign in. The public demo does not.
        public_demo=(
            os.environ.get("PUBLIC_DEMO", "").strip().lower() in {"1", "true", "yes", "on"}
            or (app_env != "production" and os.environ.get("PUBLIC_DEMO", "").strip().lower() not in {"0", "false", "no"})
        ),
        # Set this and /traffic answers only to a link that carries it.
        traffic_key=(os.environ.get("TRAFFIC_KEY") or "").strip(),
    )


def reset_settings_cache() -> None:
    """Tests build settings again after they change the environment."""
    get_settings.cache_clear()
