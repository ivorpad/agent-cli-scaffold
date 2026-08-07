"""User-authored config, layered under the environment.

Precedence is flag > env > file. The flag lives in Typer; this handles the other
two. Order matters and is easy to get backwards: pydantic-settings gives *init*
arguments the highest precedence by default, so loading TOML into the
constructor would silently make the stored file outrank `FOO_TOKEN=…` in the
environment, the opposite of what anyone expects from a CLI.

Config is deliberately separate from cached machine state (see `state.py`). One
is written by a person and holds credentials; the other is disposable. Deleting
a poisoned cache should never cost someone their token.
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

from .state import SECRET_MODE, state_dir, write_atomic

CONFIG_NAME = "config.toml"


class Config(BaseSettings):
    """Subclass this and declare the fields the tool actually reads.

        class Settings(Config):
            token: str = ""
            warehouse: str = "mad1"

        cfg = Settings.load("mercadona")
    """

    model_config = SettingsConfigDict(extra="ignore")

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings, env_settings, TomlConfigSettingsSource(settings_cls))

    @classmethod
    def path_for(cls, app: str) -> Path:
        return state_dir(app) / CONFIG_NAME

    @classmethod
    def load(cls, app: str, *, env_prefix: str | None = None, **overrides):
        """Read config for `app`, with the environment winning over the file."""
        cls.model_config["toml_file"] = cls.path_for(app)
        cls.model_config["env_prefix"] = env_prefix or f"{app.upper().replace('-', '_')}_"
        return cls(**overrides)

    def save(self, app: str, *, table: str | None = None) -> Path:
        """Write config back atomically, owner-only.

        Values are re-read from the model, so anything the environment supplied
        gets persisted too, which is usually what someone means by "save it".
        """
        path = self.path_for(app)
        body = _to_toml(self.model_dump(exclude_none=True), table)
        write_atomic(path, body, mode=SECRET_MODE)
        return path


def _to_toml(data: dict, table: str | None) -> str:
    """A deliberately small writer: scalars and flat lists, nothing nested.

    Config that needs more structure than this is config that should be a cache.
    """
    lines = [f"[{table}]"] if table else []
    for key, value in data.items():
        lines.append(f"{key} = {_fmt(value)}")
    return "\n".join(lines) + "\n"


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_fmt(v) for v in value) + "]"
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
