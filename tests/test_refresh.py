import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from dancecube_core import config, official_cache as cache


def test_scheduled_refresh_replaces_index_and_keeps_good_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "official_cache_file", tmp_path / "songs.json")
    monkeypatch.setattr(cache, "_official_music_list", [])
    monkeypatch.setattr(cache, "_official_music_index", {})
    fetch = AsyncMock(side_effect=[
        [{"MusicID": 1, "Name": "old"}],
        [{"MusicID": "2", "Name": "new"}],
        [],
        None,
        [{"MusicID": 3}],
        httpx.ReadTimeout("simulated timeout"),
    ])
    monkeypatch.setattr(cache, "http_get", fetch)

    async def scenario():
        assert (await cache.get_official_music(1)).name == "old"
        # APScheduler runs this directly without calling the full-list reader.
        await cache.update_official_music_cache()
        assert (await cache.get_official_music(2)).name == "new"
        assert await cache.get_official_music(1) is None
        good = config.official_cache_file.read_bytes()
        for _ in range(4):
            await cache.update_official_music_cache()
            assert config.official_cache_file.read_bytes() == good
            assert (await cache.get_official_music(2)).name == "new"

    asyncio.run(scenario())


@pytest.mark.parametrize("status", [401, 503, 200])
def test_missing_profile_never_becomes_a_blank_player(status, monkeypatch):
    from dancecube_core import download
    from dancecube_core.userinfo import UserInfo

    monkeypatch.setattr(httpx.AsyncClient, "get", AsyncMock(return_value=httpx.Response(status, json={})))
    error = download.LoginExpired if status == 401 else ValueError
    with pytest.raises(error):
        asyncio.run(UserInfo.fetch_user_data("test", "42"))
