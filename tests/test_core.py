import asyncio
from pathlib import Path

from dancecube_core import config
from dancecube_core.tokens import Token, TokenManager
from dancecube_core.utils import calc_time_difference, compute_rating, parse_level_type_str


def test_runtime_paths_are_isolated(tmp_path: Path):
    config.configure(tmp_path, "TestBot")
    assert config.user_tokens_file == tmp_path / "user_tokens.json"
    assert config.official_cache_file == tmp_path / "official_music_list.json"
    assert config.thumb_dir.is_dir()
    assert config.bot_name == "TestBot"


def test_token_manager_round_trip_and_delete(tmp_path: Path):
    manager = TokenManager(tmp_path / "tokens.json")
    token = Token(
        access_token="access",
        refresh_token="refresh",
        expires="2099-01-01 00:00:00",
        user_id="12345",
        qq="67890",
    )

    async def scenario():
        await manager.update_token(token)
        loaded = await manager.get_token_by_qq("67890")
        assert loaded is not None
        assert loaded.user_id == "12345"
        assert await manager.delete_token("67890") is True
        assert await manager.get_token_by_qq("67890") is None
        assert await manager.delete_token("67890") is False

    asyncio.run(scenario())


def test_rating_and_level_helpers():
    assert compute_rating(15, 100.0) == 1700
    assert compute_rating(0, 100.0) == 0
    assert parse_level_type_str(103) == ("专家", "show+")
    assert calc_time_difference("2099-01-01 00:00:00") > 0
