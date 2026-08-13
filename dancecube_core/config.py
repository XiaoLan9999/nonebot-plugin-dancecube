from __future__ import annotations

from pathlib import Path


data_dir = Path(__file__).resolve().parent / "data"
user_tokens_file = data_dir / "user_tokens.json"
official_cache_file = data_dir / "official_music_list.json"
cover_dir = data_dir / "cover"
thumb_dir = cover_dir / "thumb"
templates_dir = Path(__file__).resolve().parent / "templates"
bot_name = "AstrBot"


def configure(runtime_data_dir: Path, runtime_bot_name: str = "AstrBot") -> None:
    global data_dir, user_tokens_file, official_cache_file
    global cover_dir, thumb_dir, bot_name

    data_dir = Path(runtime_data_dir)
    user_tokens_file = data_dir / "user_tokens.json"
    official_cache_file = data_dir / "official_music_list.json"
    cover_dir = data_dir / "cover"
    thumb_dir = cover_dir / "thumb"
    bot_name = runtime_bot_name
    thumb_dir.mkdir(parents=True, exist_ok=True)
