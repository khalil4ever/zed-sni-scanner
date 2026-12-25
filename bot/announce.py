"""Group announcement when new servers are loaded into the pool.

Posts counts only — never credentials, SNI, or bug hosts.
Target group: ANNOUNCE_CHAT_ID env (numeric) if set, otherwise the
public username in ANNOUNCE_CHAT_USERNAME (default @GodKiGroup),
resolved via Telegram at send time and cached.
"""
import os
from collections import Counter

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database.database import pool_status

_resolved_chat_id = None

KIND_LABELS = {"ssh": "🔐 SSH", "vless": "⚡ VLESS", "vmess": "🌀 VMess"}


def _label(kind: str, country: str) -> str:
    return f"{KIND_LABELS.get(kind.lower(), kind.upper())} {country.title()}"


def format_announcement(added: Counter, status: dict | None = None) -> str:
    status = status or pool_status()
    lines = ["🔥 <b>New servers available!</b>", ""]
    for (kind, country), n in sorted(added.items()):
        lines.append(f"• {_label(kind, country)} × {n}")
    lines += [
        "",
        f"📦 Total in pool now: <b>{status['total']}</b>",
        "👉 Tap <b>Create Server</b> in the bot to get yours (1 per day).",
    ]
    return "\n".join(lines)


def format_current_pool(status: dict | None = None) -> str:
    status = status or pool_status()
    added = Counter()
    for key, n in status["counts"].items():
        kind, _, country = key.partition("/")
        added[(kind, country)] = n
    return format_announcement(added, status)


async def _chat_id(bot):
    global _resolved_chat_id
    env_id = os.getenv("ANNOUNCE_CHAT_ID", "").strip()
    if env_id:
        try:
            return int(env_id)
        except ValueError:
            print("ANNOUNCE_CHAT_ID is not a valid number; resolving username.")
    if _resolved_chat_id is not None:
        return _resolved_chat_id
    username = os.getenv("ANNOUNCE_CHAT_USERNAME", "@GodKiGroup").strip()
    if not username.startswith("@"):
        username = "@" + username
    chat = await bot.get_chat(username)
    _resolved_chat_id = chat.id
    print(f"📣 Announcement group {username} resolved to chat {chat.id}")
    return chat.id


async def announce(bot, text: str) -> bool:
    """Send announcement to the group. Never raises."""
    if bot is None:
        return False
    try:
        chat_id = await _chat_id(bot)
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="🚀 Create Server",
                url="https://t.me/ZedSNIScannerBot?start=create",
            )
        ]])
        await bot.send_message(
            chat_id=chat_id, text=text, parse_mode="HTML", reply_markup=kb
        )
        print("📣 Pool announcement sent to group.")
        return True
    except Exception as exc:
        print(f"Announcement failed: {exc}")
        return False


async def announce_new_servers(bot, added: Counter) -> bool:
    if not added:
        return False
    return await announce(bot, format_announcement(added))


async def announce_current_pool(bot) -> bool:
    return await announce(bot, format_current_pool())
