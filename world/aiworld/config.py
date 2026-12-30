"""Чтение config.toml и папок персонажей."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROLES = ("ideas", "analyst", "developer", "tester", "promoter", "coordinator", "priest")


@dataclass(frozen=True)
class Character:
    id: str
    name: str
    role: str
    title: str
    color: str
    model: str
    instructions: str
    temperature: float | None = None
    lora: str | None = None  # llama.cpp: имя файла адаптера, vLLM: имя адаптера на сервере
    lora_scale: float = 1.0
    feeds: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class Config:
    root: Path
    data_dir: Path
    world: dict
    web: dict
    voting: dict
    models: dict
    search: dict
    sandbox: dict
    experts: dict
    stages: list[dict]
    characters: dict[str, Character]

    @property
    def residents(self) -> list[Character]:
        """Все, кто живёт и голосует. Жрец наблюдает и в решениях не участвует."""
        return [c for c in self.characters.values() if c.role != "priest"]

    @property
    def priest(self) -> Character | None:
        return next((c for c in self.characters.values() if c.role == "priest"), None)

    def stage(self, stage_id: str) -> dict:
        return next(s for s in self.stages if s["id"] == stage_id)

    def next_stage(self, stage_id: str) -> dict | None:
        ids = [s["id"] for s in self.stages]
        i = ids.index(stage_id) + 1
        return self.stages[i] if i < len(ids) else None


def load_characters(folder: Path) -> dict[str, Character]:
    result = {}
    for profile in sorted(folder.glob("*/profile.toml")):
        data = tomllib.loads(profile.read_text("utf-8"))
        if data["role"] not in ROLES:
            raise ValueError(f"{profile}: неизвестная роль {data['role']!r}, есть {', '.join(ROLES)}")
        data["feeds"] = tuple(data.get("feeds", ()))
        text = (profile.parent / "instructions.md").read_text("utf-8").strip()
        result[profile.parent.name] = Character(id=profile.parent.name, instructions=text, **data)
    if not any(c.role == "coordinator" for c in result.values()):
        raise ValueError("Нужен хотя бы один координатор")
    return result


def load(root: Path, data_dir: str | None = None) -> Config:
    path = root / "config.local.toml"
    if not path.exists():
        path = root / "config.toml"
    raw = tomllib.loads(path.read_text("utf-8"))
    characters = load_characters(root / "characters")
    for c in characters.values():
        if c.model not in raw["models"]:
            raise ValueError(f"{c.id}: в {path.name} нет модели [models.{c.model}]")
    return Config(
        root=root,
        data_dir=(root / (data_dir or raw["world"]["data_dir"])).resolve(),
        world=raw["world"],
        web=raw["web"],
        voting=raw["voting"],
        models=raw["models"],
        search=raw.get("search", {}),
        sandbox=raw.get("sandbox", {}),
        experts=raw.get("experts", {}),
        stages=raw["stages"],
        characters=characters,
    )
