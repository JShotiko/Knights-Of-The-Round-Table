from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from knights.storage.db import Database
from knights.storage.settings import Settings, save_settings, save_secrets
from knights.storage.pricing import ModelPrice, save_pricing


@dataclass
class AppState:
    db: Database
    settings: Settings
    secrets: dict[str, str]
    pricing: dict[str, ModelPrice]
    data_dir: Path

    def replace_settings(self, new: Settings, *, persist: bool = True) -> None:
        self.settings = new
        if persist:
            save_settings(self.data_dir / "settings.toml", new)

    def replace_secrets(self, new: dict[str, str], *, persist: bool = True) -> None:
        self.secrets = dict(new)
        if persist:
            save_secrets(self.data_dir / "secrets.env", self.secrets)

    def replace_pricing(self, new: dict[str, ModelPrice], *, persist: bool = True) -> None:
        self.pricing = dict(new)
        if persist:
            save_pricing(self.data_dir / "pricing.toml", self.pricing)
