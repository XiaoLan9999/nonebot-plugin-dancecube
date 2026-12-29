from __future__ import annotations

import asyncio
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
import astrbot.api.message_components as Comp
from astrbot.api.star import Context, Star, register
from astrbot.api.util import SessionController, session_waiter
from jinja2 import Environment, FileSystemLoader, select_autoescape

from .dancecube_core import config as core_config
from .dancecube_core.download import LoginExpired, http_get_raw, http_post_raw
from .dancecube_core.official_cache import update_official_music_cache
from .dancecube_core.pic import (
    _ensure_default_cover,
    create_ap30_img,
    create_random_song_img,
    create_rating_analysis_img,
    create_single_song_record_img,
    set_template_renderer,
    update_official_covers,
)
from .dancecube_core.recording import MusicInfoManager
from .dancecube_core.tokens import Token, TokenBuilder, get_token_manager
from .dancecube_core.userinfo import UserInfo
from .dancecube_core.utils import calc_time_difference


HELP_TEXT = """舞立方 AstrBot 使用帮助
/dc myrt - 战力分析
/dc myrtall - 战力分析（包含自制谱）
/dc ap30 [o/c] - AP 最高 30 首，o 官铺、c 自制谱
/dc song <歌曲ID> - 查询单曲个人成绩
/dc random [1-19] - 随机官铺，可指定等级
/dc login - 登录舞立方账号（仅私聊）
/dc logout - 删除当前 QQ 的舞立方登录
/dc updatecover - 更新官方封面（仅管理员）"""


@register(
    "astrbot_plugin_dancecube",
    "XiaoLan9999 / 1v7w",
    "舞立方 DanceCube AstrBot 插件",
    "0.3.0",
    "https://github.com/XiaoLan9999/nonebot-plugin-dancecube/tree/astrbot",
)
class DanceCubePlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config or {}
        self.scheduler = AsyncIOScheduler()
        self._jinja = Environment(
            loader=FileSystemLoader(str(Path(__file__).parent / "dancecube_core" / "templates")),
            autoescape=select_autoescape(("html", "xml")),
            enable_async=False,
        )

        try:
            from astrbot.core.utils.astrbot_path import get_astrbot_data_path

            data_dir = Path(get_astrbot_data_path()) / "plugin_data" / "astrbot_plugin_dancecube"
        except ImportError:
            data_dir = Path(__file__).parent / "data"

        core_config.configure(data_dir, str(self.config.get("bot_name", "AstrBot")))
        set_template_renderer(self._render_template)
        bot_config = context.get_config()
        self.superusers = {str(uid) for uid in bot_config.get("admins_id", [])}

    async def initialize(self) -> None:
        await _ensure_default_cover()
        if not self.scheduler.running:
            self.scheduler.start()
        self.scheduler.add_job(
            update_official_music_cache,
            CronTrigger.from_crontab("0 4 * * *"),
            id="dancecube_official_music_cache",
            replace_existing=True,
        )
        cover_cron = str(self.config.get("cover_update_cron", "0 3 * * *"))
        try:
            trigger = CronTrigger.from_crontab(cover_cron)
        except ValueError:
            logger.warning(f"DanceCube 封面更新 cron 无效，使用默认值: {cover_cron}")
            trigger = CronTrigger.from_crontab("0 3 * * *")
        self.scheduler.add_job(
            update_official_covers,
            trigger,
            id="dancecube_official_covers",
            replace_existing=True,
        )
        logger.info(f"DanceCube AstrBot 插件已加载，数据目录: {core_config.data_dir}")

    async def terminate(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    async def _render_template(
        self,
        template_name: str,
        template_data: dict,
        viewport_width: int,
        viewport_height: int,
    ) -> str:
        html = self._jinja.get_template(template_name).render(**template_data)
        return await self.html_render(
            html,
            {},
            options={"quality": 80, "width": viewport_width},
        )

    @staticmethod
    def _image_component(image: bytes | str) -> Comp.Image:
        if isinstance(image, bytes):
            return Comp.Image.fromBytes(image)
        if image.startswith(("http://", "https://")):
            return Comp.Image.fromURL(image)
        return Comp.Image.fromFileSystem(image)

    @staticmethod
    def _is_private(event: AstrMessageEvent) -> bool:
        return not bool(event.message_obj.group_id)

    @staticmethod
    async def _check_token(sender_id: str) -> Token | str:
        token = await get_token_manager().get_token_by_qq(sender_id)
        if token is None:
            return '还没有登录。请私聊发送 "/dc login"。'
        try:
            if calc_time_difference(token.expires) < 600:
                return '登录已过期。请私聊重新发送 "/dc login"。'
        except (TypeError, ValueError):
            return '登录信息无效。请私聊重新发送 "/dc login"。'
        return token

    @filter.command("dc", alias={"dancecube", "舞立方"})
    async def dancecube(
        self,
        event: AstrMessageEvent,
        command: str | None = None,
        argument: str | None = None,
    ):
        cmd = (command or "help").lower()
        sender_id = str(event.get_sender_id())

        if cmd in {"help", "h", "帮助"}:
            yield event.plain_result(HELP_TEXT)
            return
        if cmd == "login":
            if not self._is_private(event):
                yield event.plain_result('请私聊发送 "/dc login" 登录舞立方账号。')
                return
            await self._login(event, sender_id)
            return
        if cmd == "logout":
            removed = await get_token_manager().delete_token(sender_id)
            yield event.plain_result("已删除舞立方登录。" if removed else "当前 QQ 尚未登录舞立方。")
            return
        if cmd == "updatecover":
            if sender_id not in self.superusers:
                yield event.plain_result("仅 AstrBot 管理员可使用此命令。")
                return
            yield event.plain_result(await update_official_covers())
            return

        token_or_msg = await self._check_token(sender_id)
        if isinstance(token_or_msg, str):
            yield event.plain_result(token_or_msg)
            return

        token = token_or_msg
        try:
            manager = MusicInfoManager(token.user_id, token.access_token)
            user = await UserInfo.fetch_user_data(token.access_token, token.user_id)
            if cmd == "myrt":
                image = await create_rating_analysis_img(user, manager)
            elif cmd == "myrtall":
                image = await create_rating_analysis_img(user, manager, is_official=False)
            elif cmd == "ap30":
                image = await create_ap30_img(user, manager, argument or "all")
            elif cmd == "song":
                if not argument:
                    yield event.plain_result("请指定歌曲 ID，例如：/dc song 10009")
                    return
                success, result = await create_single_song_record_img(user, manager, argument)
                if not success:
                    yield event.plain_result(str(result))
                    return
                image = result
            elif cmd == "random":
                level = None
                if argument:
                    try:
                        level = int(argument)
                    except ValueError:
                        yield event.plain_result("等级必须是 1-19 的数字。")
                        return
                    if not 1 <= level <= 19:
                        yield event.plain_result("等级范围为 1-19。")
                        return
                success, result = await create_random_song_img(user, manager, level)
                if not success:
                    yield event.plain_result(str(result))
                    return
                image = result
            else:
                yield event.plain_result(HELP_TEXT)
                return
        except LoginExpired:
            yield event.plain_result('登录已过期。请私聊重新发送 "/dc login"。')
            return
        except Exception:
            logger.exception("DanceCube 命令执行失败")
            yield event.plain_result("舞立方查询失败，请稍后重试。")
            return

        yield event.chain_result([self._image_component(image)])

    async def _login(self, event: AstrMessageEvent, sender_id: str) -> None:
        state: dict[str, str] = {"step": "choice"}
        await event.send(MessageChain([Comp.Plain(
            "请选择登录方式：\n1. 二维码登录\n2. 手机号登录\n\n回复 1 或 2，回复 cancel 取消。"
        )]))

        @session_waiter(timeout=300)
        async def login_session(controller: SessionController, current: AstrMessageEvent):
            text = current.message_str.strip()
            if text.lower() in {"cancel", "quit", "取消", "退出"}:
                await current.send(MessageChain([Comp.Plain("已取消舞立方登录。")]))
                controller.stop()
                return

            if state["step"] == "choice":
                if text == "1":
                    builder = TokenBuilder()
                    qr_url = await builder.get_qrcode()
                    if not qr_url:
                        await current.send(MessageChain([Comp.Plain("获取二维码失败，请稍后重试。")]))
                        controller.stop()
                        return
                    await current.send(MessageChain([
                        Comp.Image.fromURL(qr_url),
                        Comp.Plain("请在 2 分钟内使用微信扫描二维码。"),
                    ]))
                    for _ in range(24):
                        await asyncio.sleep(5)
                        try:
                            token = await builder.poll_token(sender_id)
                        except Exception:
                            continue
                        if token:
                            await current.send(MessageChain([Comp.Plain(
                                f"登录成功。舞立方 ID：{token.user_id}"
                            )]))
                            controller.stop()
                            return
                    await current.send(MessageChain([Comp.Plain("二维码已超时，请重新发送 /dc login。")]))
                    controller.stop()
                    return
                if text == "2":
                    state["step"] = "phone"
                    await current.send(MessageChain([Comp.Plain("请输入手机号：")]))
                    controller.keep(300)
                    return
                await current.send(MessageChain([Comp.Plain("请输入 1 或 2。")]))
                controller.keep(300)
                return

            if state["step"] == "phone":
                rep = await http_get_raw(
                    "https://dancedemo.shenghuayule.com/Dance/api/Common/GetGraphCode",
                    params={"phone": text},
                )
                if rep.status_code != 200:
                    await current.send(MessageChain([Comp.Plain("获取图形验证码失败，请重新登录。")]))
                    controller.stop()
                    return
                state.update(phone=text, step="graph")
                graph_code_b64 = rep.text.strip().strip('"')
                await current.send(MessageChain([
                    Comp.Image.fromBase64(graph_code_b64),
                    Comp.Plain("请输入图形验证码："),
                ]))
                controller.keep(300)
                return

            if state["step"] == "graph":
                rep = await http_get_raw(
                    "https://dancedemo.shenghuayule.com/Dance/api/Common/GetSMSCode",
                    params={"phone": state["phone"], "graphCode": text},
                )
                if rep.status_code == 200 and not rep.text.strip():
                    state["step"] = "sms"
                    await current.send(MessageChain([Comp.Plain("短信验证码已发送，请输入验证码：")]))
                    controller.keep(300)
                    return
                await current.send(MessageChain([Comp.Plain("图形验证码验证失败，请重新登录。")]))
                controller.stop()
                return

            rep = await http_post_raw(
                "https://dancedemo.shenghuayule.com/Dance/token",
                data={
                    "client_type": "phone",
                    "grant_type": "client_credentials",
                    "client_id": state["phone"],
                    "client_secret": text,
                },
            )
            if rep.status_code != 200:
                await current.send(MessageChain([Comp.Plain("短信验证码错误或登录失败。")]))
                controller.stop()
                return
            payload = rep.json()
            if "error" in payload:
                await current.send(MessageChain([Comp.Plain("短信验证码错误或登录失败。")]))
                controller.stop()
                return
            token = Token.from_dict(payload)
            token.qq = sender_id
            await get_token_manager().update_token(token)
            await current.send(MessageChain([Comp.Plain(f"登录成功。舞立方 ID：{token.user_id}")]))
            controller.stop()

        try:
            await login_session(event)
        except TimeoutError:
            await event.send(MessageChain([Comp.Plain("登录会话已超时，请重新发送 /dc login。")]))
