import json
from pathlib import Path

from .download import http_get, http_post_raw
from . import config

import asyncio

_tokens_lock = asyncio.Lock()
_token_manager: "TokenManager | None" = None


def get_token_manager() -> "TokenManager":
    global _token_manager
    if _token_manager is None:
        _token_manager = TokenManager(config.user_tokens_file)
    return _token_manager

class Token:
    def __init__(self, access_token: str = "", refresh_token: str = "", expires: str = "",
                 refresh_token_expires: str = "", user_id: str = "", qq: str = ""):
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.expires = expires
        self.refresh_token_expires = refresh_token_expires
        self.user_id = user_id
        self.qq = qq

    def to_dict(self) -> dict:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires": self.expires,
            "refresh_token_expires": self.refresh_token_expires,
            "user_id": self.user_id,
            "qq": self.qq,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Token":
        return cls(
            access_token=data.get("access_token", ""),
            refresh_token=data.get("refresh_token", ""),
            expires=data.get("expires", ""),
            refresh_token_expires=data.get("refresh_token_expires", data.get("refreshExpires", "")),
            user_id=data.get("user_id", data.get("userId", "")),
            qq=data.get("qq", "0"),
        )


class TokenBuilder:
    """处理二维码登录流程"""

    QRCODE_URL_API = "https://dancedemo.shenghuayule.com/Dance/api/Common/GetQrCode"
    GET_TOKEN_API = "https://dancedemo.shenghuayule.com/Dance/token"

    def __init__(self):
        self.id: str = ""
        self.qrcode_url: str = ""

    async def get_qrcode(self) -> str:
        """获取登录二维码 URL"""
        rep = await http_get(self.QRCODE_URL_API, {"id": ""})
        if rep is None:
            return ""
        self.qrcode_url = rep.get("QrcodeUrl", "")
        self.id = rep.get("ID", "")
        return self.qrcode_url

    async def poll_token(self, qq: str) -> Token | None:
        """Poll the QR login endpoint once and persist a successful token."""
        rep = await http_post_raw(
            self.GET_TOKEN_API,
            {
                "client_type": "qrcode",
                "grant_type": "client_credentials",
                "client_id": self.id,
            },
        )
        if rep.status_code != 200:
            return None
        token = Token.from_dict(rep.json())
        token.qq = str(qq)
        await get_token_manager().update_token(token)
        return token


class TokenManager:
    """管理 token 的持久化存储"""

    def __init__(self, file_path: Path | str):
        self.file_path = file_path

    def _load_tokens_unsafe(self) -> list[Token]:
        """不加锁的读取"""
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                return [Token.from_dict(item) for item in json.load(f)]
        except FileNotFoundError:
            return []

    def _save_tokens_unsafe(self, tokens: list[Token]) -> None:
        """不加锁的写入"""
        data = [token.to_dict() for token in tokens]
        Path(self.file_path).parent.mkdir(parents=True, exist_ok=True)
        with open(self.file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)

    async def get_token_by_qq(self, qq: int) -> Token | None:
        """加锁读取指定 QQ 的 token"""
        async with _tokens_lock:
            for token in self._load_tokens_unsafe():
                if token.qq == str(qq):
                    return token
        return None

    async def update_token(self, new_token: Token) -> None:
        """加锁更新 token"""
        async with _tokens_lock:
            tokens = self._load_tokens_unsafe()
            for i, token in enumerate(tokens):
                if token.qq == new_token.qq:
                    tokens[i] = new_token
                    self._save_tokens_unsafe(tokens)
                    return
            tokens.append(new_token)
            self._save_tokens_unsafe(tokens)

    async def delete_token(self, qq: int | str) -> bool:
        async with _tokens_lock:
            tokens = self._load_tokens_unsafe()
            kept = [token for token in tokens if token.qq != str(qq)]
            if len(kept) == len(tokens):
                return False
            self._save_tokens_unsafe(kept)
            return True
