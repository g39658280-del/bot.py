import os
import io
import gc
import uuid
import hashlib
import asyncio
import random
import html
import re
import urllib.parse
import json
import aiohttp
import tempfile
import builtins
import simpleeval
from aiogram import BaseMiddleware
from datetime import datetime, timezone
from aiohttp import web
from contextlib import suppress
from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    Message, InlineKeyboardMarkup, InlineKeyboardButton,
    CallbackQuery, BusinessMessagesDeleted, BusinessConnection,
    BufferedInputFile, BotCommand, MenuButtonCommands,
    BotCommandScopeDefault, BotCommandScopeChat
)
from aiogram.exceptions import TelegramBadRequest
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder
from simpleeval import simple_eval
from cachetools import TTLCache
try:
    from PIL import Image, ImageSequence
except ImportError:
    Image = None
    ImageSequence = None
try:
    import cv2
except ImportError:
    cv2 = None

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# Защита от DoS через возведение в гигантскую степень (например, 9^999999)
simpleeval.MAX_POWER = 500

# Принудительный сброс буфера логов для Render, чтобы все print() отображались мгновенно
_orig_print = builtins.print
def print(*args, **kwargs):
    kwargs.setdefault("flush", True)
    _orig_print(*args, **kwargs)

# ==========================================
# КОНФИГ
# ==========================================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8855259798:AAEw-jiTxWh2k0n9WjjbG7tPX64S4g5WUXU")
MONGO_URI = os.environ.get("MONGO_URI", "mongodb+srv://admin:xgHbZ5HMU2XDj6KZ@cluster0.6q3omrb.mongodb.net/?appName=Cluster0")
SUPERADMIN_ID = 6548121776

GIFT_SATELLITE_TOKEN = os.environ.get(
    "GIFT_SATELLITE_TOKEN",
    "f5fca5357f0721d8f95fed1a3874b60ae097ee7500eb2a2e41cbfc74cc201683"
)
GIFT_SATELLITE_BASE = "https://gift-satellite.dev/api"

NFTMATCH_API_KEY = os.environ.get(
    "NFTMATCH_API_KEY",
    "6a818eac458d1f1943cdafe86a63f30adfc55453b6930b01b48bb4eeaae12310"
)
NFTMATCH_BASE = "https://nftmatch.pro/api"

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REFRESH_TOKEN = os.environ.get("GOOGLE_REFRESH_TOKEN", "")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
GROQ_CLONE_MODEL = os.environ.get("GROQ_CLONE_MODEL", "llama-3.3-70b-versatile")
OPENAI_CLONE_MODEL = os.environ.get("OPENAI_CLONE_MODEL", "gpt-4o-mini")

MENU_PHOTO = "https://files.catbox.moe/bph5iz.webp"
CAPTION_LIMIT = 1024

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

_http_session: aiohttp.ClientSession | None = None

def get_http_session() -> aiohttp.ClientSession:
    global _http_session
    if _http_session is None or _http_session.closed:
        connector = aiohttp.TCPConnector(limit=50, ttl_dns_cache=600, keepalive_timeout=60)
        _http_session = aiohttp.ClientSession(connector=connector)
    return _http_session



def _safe_button(
    text: str,
    callback_data: str | None = None,
    url: str | None = None,
    style: str | None = None,
    disabled: bool = False,
) -> InlineKeyboardButton:
    """Создаёт InlineKeyboardButton с поддержкой style и disabled (Bot API 10.3+) и безопасным фолбэком."""
    kwargs: dict = {"text": text}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    if style in ("primary", "success", "danger"):
        kwargs["style"] = style
    if disabled:
        kwargs["disabled"] = True
    try:
        return InlineKeyboardButton(**kwargs)
    except Exception:
        kwargs.pop("style", None)
        kwargs.pop("disabled", None)
        return InlineKeyboardButton(**kwargs)


def _strip_kb_extras(kb: InlineKeyboardMarkup | None) -> InlineKeyboardMarkup | None:
    """Убирает style и disabled из клавиатуры, если Telegram API/клиент их отклонил."""
    if kb is None:
        return None
    new_rows = []
    for row in kb.inline_keyboard:
        new_row = []
        for btn in row:
            b_kwargs = {"text": btn.text}
            if getattr(btn, "callback_data", None) is not None:
                b_kwargs["callback_data"] = btn.callback_data
            if getattr(btn, "url", None) is not None:
                b_kwargs["url"] = btn.url
            new_row.append(InlineKeyboardButton(**b_kwargs))
        new_rows.append(new_row)
    return InlineKeyboardMarkup(inline_keyboard=new_rows)


async def _safe_send_msg(
    chat_id: int,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    parse_mode: str = "HTML",
    business_connection_id: str | None = None,
    disable_web_page_preview: bool = False,
):
    """Отправляет сообщение с логированием ошибок и фолбэком без style/disabled при TelegramBadRequest."""
    kwargs: dict = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": disable_web_page_preview,
    }
    if reply_markup is not None:
        kwargs["reply_markup"] = reply_markup
    if business_connection_id is not None:
        kwargs["business_connection_id"] = business_connection_id

    try:
        return await bot.send_message(**kwargs)
    except TelegramBadRequest as e:
        print(f"⚠️ send_message TelegramBadRequest: {e}")
        if reply_markup is not None:
            kwargs["reply_markup"] = _strip_kb_extras(reply_markup)
            try:
                return await bot.send_message(**kwargs)
            except Exception as e2:
                print(f"❌ send_message fallback error: {e2}")
    except Exception as e:
        print(f"❌ send_message error: {e}")
    return None


async def _safe_edit_msg(
    message: Message,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    parse_mode: str = "HTML",
):
    """Редактирует сообщение с фолбэком без style/disabled при TelegramBadRequest."""
    try:
        return await message.edit_text(text=text, reply_markup=reply_markup, parse_mode=parse_mode)
    except TelegramBadRequest as e:
        if "not modified" in str(e).lower():
            return None
        print(f"⚠️ edit_text TelegramBadRequest: {e}")
        if reply_markup is not None:
            try:
                return await message.edit_text(
                    text=text,
                    reply_markup=_strip_kb_extras(reply_markup),
                    parse_mode=parse_mode
                )
            except Exception as e2:
                print(f"❌ edit_text fallback error: {e2}")
    except Exception as e:
        print(f"❌ edit_text error: {e}")
    return None


async def _send_ephemeral_or_dm(
    chat_id: int,
    owner_id: int,
    text: str,
    callback_query_id: str | None = None,
):
    """
    В групповом чате пытается отправить эфемерное сообщение (Bot API 10.2/10.3),
    видимое только owner_id. В личном бизнес-чате (chat_id > 0) отправляет в ЛС владельцу.
    """
    if chat_id < 0:
        eph_params: dict = {"receiver_user_id": owner_id}
        if callback_query_id:
            eph_params["callback_query_id"] = callback_query_id
        try:
            return await bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode="HTML",
                disable_web_page_preview=True,
                ephemeral_message_parameters=eph_params,
            )
        except Exception as e:
            print(f"⚠️ ephemeral send fallback to DM: {e}")

    with suppress(Exception):
        return await bot.send_message(
            chat_id=owner_id,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    return None


async def _sniper_delete_followup(bot_instance: Bot, owner_conn_id: str, msg_id: int):
    """
    Добивает сообщения (M+1, M+2, M+3), которые сторонний бизнес-бот отправляет
    через 100-2000 мс после перехвата команды от замученного собеседника.
    """
    candidate_ids = [msg_id + 1, msg_id + 2, msg_id + 3]
    for delay in (0.2, 0.5, 1.1, 2.2):
        await asyncio.sleep(delay)
        for cand_id in candidate_ids:
            exists_in_other = await archive_collection.find_one({
                "conn_id": owner_conn_id,
                "message_id": cand_id
            })
            if not exists_in_other:
                with suppress(Exception):
                    await bot_instance.delete_business_messages(
                        business_connection_id=owner_conn_id,
                        message_ids=[cand_id]
                    )


def _get_mute_owner_conn_sync(sender_id: int, chat_id: int, incoming_conn_id: str) -> tuple[str | None, int | None]:
    """Мгновенный поиск активного мута в оперативной памяти (0 мс)."""
    now = datetime.now(timezone.utc).timestamp()

    # 1. Проверяем прямое совпадение по текущему подключению
    mute_key = f"{incoming_conn_id}_{chat_id}"
    if mute_key in muted_chats:
        until_ts = muted_chats[mute_key]
        if until_ts is None or now < until_ts:
            conn_doc = connections_cache.get(incoming_conn_id)
            if conn_doc:
                return incoming_conn_id, conn_doc["user_id"]
        else:
            muted_chats.pop(mute_key, None)

    # 2. Проверяем все активные муты в памяти (если пишет через чужого бота или со своего подключения)
    for m_key, until_ts in list(muted_chats.items()):
        if until_ts is not None and now >= until_ts:
            muted_chats.pop(m_key, None)
            continue
        conn_part, muted_peer_str = m_key.rsplit("_", 1)
        muted_peer_id = int(muted_peer_str)
        conn_doc = connections_cache.get(conn_part)
        if not conn_doc:
            continue
        owner_id = conn_doc["user_id"]

        if sender_id == muted_peer_id and (chat_id == muted_peer_id or chat_id == owner_id):
            return conn_part, owner_id

    return None, None


class GlobalMuteMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Message, data: dict):
        incoming_conn_id = getattr(event, "business_connection_id", None)
        if not incoming_conn_id or not event.from_user:
            return await handler(event, data)

        sender_id = event.from_user.id
        chat_id = event.chat.id

        # Мгновенная проверка мута в RAM (0 запросов к MongoDB)
        valid_owner_conn_id, owner_id = _get_mute_owner_conn_sync(sender_id, chat_id, incoming_conn_id)
        if not valid_owner_conn_id or sender_id == owner_id or sender_id == BOT_ID:
            return await handler(event, data)

        # Сбрасываем попытки нарушителя запустить .амут
        active_amute.pop(f"{incoming_conn_id}_{chat_id}", None)
        active_amute.pop(f"{valid_owner_conn_id}_{sender_id}", None)

        # Запускаем удаление параллельно
        tasks = [
            event.bot.delete_business_messages(
                business_connection_id=valid_owner_conn_id,
                message_ids=[event.message_id]
            )
        ]
        if incoming_conn_id != valid_owner_conn_id and incoming_conn_id in connections_cache:
            tasks.append(
                event.bot.delete_business_messages(
                    business_connection_id=incoming_conn_id,
                    message_ids=[event.message_id]
                )
            )

        await asyncio.gather(*tasks, return_exceptions=True)

        # Запускаем снайперское добивание M+1..M+3 в фоне
        if incoming_conn_id == valid_owner_conn_id:
            asyncio.create_task(_sniper_delete_followup(event.bot, valid_owner_conn_id, event.message_id))

        return


# Регистрируем как OUTER middleware
dp.business_message.outer_middleware(GlobalMuteMiddleware())
dp.edited_business_message.outer_middleware(GlobalMuteMiddleware())

BOT_ID: int = 8855259798
BOT_USERNAME = "your_bot_username"

try:
    client = AsyncIOMotorClient(MONGO_URI)
    db = client['telegram_multi_bot']
    connections_collection = db['connections']
    users_collection = db['users']
    archive_collection = db['chat_archive']
    mutes_collection = db['mutes']
    ai_clone_collection = db['ai_clone']
except Exception as e:
    print(f"Ошибка БД: {e}")

connections_cache: dict[str, dict] = {}
users_cache: dict[int, dict] = {}
muted_chats: dict[str, float | None] = {}
afk_cooldowns = TTLCache(maxsize=1000, ttl=300)
active_amute: TTLCache = TTLCache(maxsize=500, ttl=3600)
action_dedup = TTLCache(maxsize=1000, ttl=4)
self_destruct_ids = TTLCache(maxsize=500, ttl=30)
active_fakes: dict[str, asyncio.Task] = {}
copied_messages_cache = {}
_amute_lock: TTLCache = TTLCache(maxsize=500, ttl=3600)
_handled_msg_ids: TTLCache = TTLCache(maxsize=2000, ttl=30)
_balance_locks: TTLCache = TTLCache(maxsize=1000, ttl=600)

# Кэши для мини-игр (ключи — короткий 6-символьный game_id для защиты от лимита 64 байта callback_data)
ttt_games: TTLCache = TTLCache(maxsize=300, ttl=600)
rps_games: TTLCache = TTLCache(maxsize=300, ttl=600)
mines_games: TTLCache = TTLCache(maxsize=300, ttl=600)
battleship_games: TTLCache = TTLCache(maxsize=200, ttl=1200)

# Кэш ИИ-клона (только для SUPERADMIN_ID)
# ключ: f"{conn_id}_{peer_id}" -> {"conn_id": str, "peer_id": int, "mode": "auto"|"suggest", "prompt": str}
ai_clone_chats: dict[str, dict] = {}
_clone_pending_tasks: dict[str, asyncio.Task] = {}
_clone_suggestions: TTLCache = TTLCache(maxsize=200, ttl=1800)

# Ставки и награды для мини-игр
TTT_BET, TTT_WIN = 10, 20
RPS_BET, RPS_WIN = 10, 20
MINES_BET = 10
ROULETTE_BET, ROULETTE_WIN = 10, 15
COIN_BET, COIN_WIN = 10, 20
BS_BET, BS_WIN = 15, 45
BS_GRID_SIZE = 8
SHIP_SIZES = [3, 3, 2, 2, 2, 1, 1, 1]



def _parse_optional_bet(text: str) -> int:
    """Извлекает ставку из команды вида '.игра 50'. Если ставка не указана — возвращает 0 (без ставки)."""
    parts = (text or "").strip().split()
    if len(parts) >= 2 and parts[1].isdigit():
        val = int(parts[1])
        return val if val > 0 else 0
    return 0


def _short_id() -> str:
    return uuid.uuid4().hex[:6]


async def _ensure_user_cache(user_id: int) -> dict:
    """Безопасно подгружает полный документ пользователя в users_cache, предотвращая частичную перезапись."""
    doc = users_cache.get(user_id)
    if doc is not None and doc.get("_loaded"):
        return doc
    db_doc = await users_collection.find_one({"user_id": user_id})
    if db_doc:
        db_doc["_loaded"] = True
        users_cache[user_id] = db_doc
        return db_doc
    fresh = {"user_id": user_id, "balance": 100, "_loaded": True}
    users_cache[user_id] = fresh
    return fresh


def _get_balance_lock(user_id: int) -> asyncio.Lock:
    lock = _balance_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _balance_locks[user_id] = lock
    return lock


# ==========================================
# СИСТЕМА БАЛАНСА И ЕЖЕДНЕВНЫХ БОНУСОВ
# ==========================================
async def get_user_balance(user_id: int) -> int:
    today_str = datetime.now(timezone.utc).date().isoformat()
    async with _get_balance_lock(user_id):
        user_doc = await _ensure_user_cache(user_id)
        balance = int(user_doc.get("balance", 100))
        last_bonus_date = user_doc.get("last_bonus_date")

        if last_bonus_date != today_str:
            balance += 100
            user_doc["balance"] = balance
            user_doc["last_bonus_date"] = today_str
            users_cache[user_id] = user_doc
            with suppress(Exception):
                await users_collection.update_one(
                    {"user_id": user_id},
                    {"$set": {"user_id": user_id, "balance": balance, "last_bonus_date": today_str}},
                    upsert=True
                )
            with suppress(Exception):
                await bot.send_message(
                    chat_id=user_id,
                    text=(
                        "🎁 <b>Ежедневный бонус!</b>\n"
                        f"Вам начислено <b>+100 монет</b>.\n"
                        f"💰 Текущий баланс: <b>{balance} монет</b>."
                    ),
                    parse_mode="HTML"
                )

        return balance


async def update_user_balance(user_id: int, delta: int) -> int:
    async with _get_balance_lock(user_id):
        user_doc = await _ensure_user_cache(user_id)
        current_balance = int(user_doc.get("balance", 100))
        new_balance = max(0, current_balance + delta)
        actual_delta = new_balance - current_balance

        try:
            updated = await users_collection.find_one_and_update(
                {"user_id": user_id},
                {"$inc": {"balance": actual_delta}, "$setOnInsert": {"user_id": user_id}},
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
            if updated and "balance" in updated:
                val = int(updated["balance"])
                if val < 0:
                    val = 0
                    await users_collection.update_one({"user_id": user_id}, {"$set": {"balance": 0}})
                new_balance = val
        except Exception as e:
            print(f"update_user_balance error: {e}")

        user_doc["balance"] = new_balance
        users_cache[user_id] = user_doc
        return new_balance


# ==========================================
# УТИЛИТЫ МУТОВ И АВТООТВЕТЧИКА
# ==========================================
def parse_mute_duration(text: str) -> tuple[int | None, str]:
    rest = text[4:].strip().lower()
    if not rest:
        return None, "навсегда"

    match = re.match(r"^(\d+)\s*(с|сек|s|м|мин|m|ч|час|h|д|дн|d)?", rest)
    if not match:
        return None, "навсегда"

    val = int(match.group(1))
    unit = match.group(2) or "м"

    if val <= 0:
        return None, "навсегда"

    if unit.startswith(("с", "s")):
        return val, f"{val} сек."
    if unit.startswith(("ч", "h")):
        return val * 3600, f"{val} ч."
    if unit.startswith(("д", "d")):
        return val * 86400, f"{val} дн."
    return val * 60, f"{val} мин."


def format_remaining_mute(until_ts: float | None) -> str:
    if until_ts is None:
        return "навсегда"
    rem = int(until_ts - datetime.now(timezone.utc).timestamp())
    if rem <= 0:
        return "истёк"
    if rem < 60:
        return f"{rem} сек."
    if rem < 3600:
        return f"{rem // 60} мин."
    if rem < 86400:
        return f"{rem // 3600} ч. {(rem % 3600) // 60} мин."
    return f"{rem // 86400} дн."


async def is_chat_muted(conn_id: str, peer_id: int) -> bool:
    mute_key = f"{conn_id}_{peer_id}"
    if mute_key not in muted_chats:
        return False

    until_ts = muted_chats[mute_key]
    if until_ts is not None and datetime.now(timezone.utc).timestamp() >= until_ts:
        muted_chats.pop(mute_key, None)
        with suppress(Exception):
            await mutes_collection.delete_one({"mute_key": mute_key})
        return False
    return True


async def _is_peer_muted_anywhere(peer_id: int) -> bool:
    suffix = f"_{peer_id}"
    now = datetime.now(timezone.utc).timestamp()

    for mute_key, until_ts in list(muted_chats.items()):
        if not mute_key.endswith(suffix):
            continue
        if until_ts is None or now < until_ts:
            return True
        else:
            muted_chats.pop(mute_key, None)

    doc = await mutes_collection.find_one({"peer_id": peer_id})
    if doc:
        until_ts = doc.get("until_ts")
        if until_ts is None or now < until_ts:
            muted_chats[doc["mute_key"]] = until_ts
            return True
        else:
            with suppress(Exception):
                await mutes_collection.delete_one({"_id": doc["_id"]})

    return False


async def handle_owner_activity(owner_id: int, peer_id: int):
    afk_cooldowns[(owner_id, peer_id)] = True
    try:
        result = await users_collection.update_one(
            {"user_id": owner_id, "is_afk": True},
            {"$set": {"is_afk": False}}
        )
        if result.modified_count > 0:
            doc = await _ensure_user_cache(owner_id)
            doc["is_afk"] = False
            with suppress(Exception):
                await bot.send_message(
                    chat_id=owner_id,
                    text="🌅 <b>Автоответчик автоматически выключен</b>, так как вы написали сообщение в чате.",
                    parse_mode="HTML"
                )
    except Exception as e:
        print(f"handle_owner_activity error: {e}")


# ==========================================
# ИИ-КЛОН (ТОЛЬКО ДЛЯ SUPERADMIN_ID)
# ==========================================
def _get_clone_llm_config() -> tuple[str | None, str | None, str | None]:
    if GROQ_API_KEY:
        return "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, GROQ_CLONE_MODEL
    if OPENAI_API_KEY:
        return "https://api.openai.com/v1/chat/completions", OPENAI_API_KEY, OPENAI_CLONE_MODEL
    return None, None, None


async def _call_clone_llm(messages: list[dict], temperature: float = 0.8, max_tokens: int = 280) -> str | None:
    api_url, api_key, model_name = _get_clone_llm_config()
    if not api_url or not api_key:
        return None

    payload = {
        "model": model_name,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    session = get_http_session()
    try:
        async with session.post(
            api_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            if resp.status == 200:
                data = await resp.json()
                choices = data.get("choices") or []
                if choices:
                    content = (choices[0].get("message") or {}).get("content") or ""
                    return content.strip()
            else:
                err = await resp.text()
                print(f"❌ AI Clone LLM {resp.status}: {err[:200]}")
    except Exception as e:
        print(f"❌ AI Clone LLM error: {e}")
    return None


async def _collect_clone_context(conn_id: str, peer_id: int) -> tuple[list[str], list[dict]]:
    """Собирает примеры стиля владельца и последние сообщения текущего диалога из chat_archive."""
    # 1. Примеры стиля владельца (сначала из этого чата, затем добираем из других чатов владельца)
    style_samples: list[str] = []
    chat_own = await archive_collection.find(
        {
            "owner_id": SUPERADMIN_ID,
            "conn_id": conn_id,
            "chat_id": peer_id,
            "is_owner": True,
            "text": {"$ne": ""},
        }
    ).sort("created_at", -1).limit(18).to_list(length=18)

    for m in chat_own:
        t = (m.get("text") or "").strip()
        if t and not t.startswith(".") and len(t) <= 300:
            style_samples.append(t)

    if len(style_samples) < 15:
        need = 22 - len(style_samples)
        global_own = await archive_collection.find(
            {
                "owner_id": SUPERADMIN_ID,
                "is_owner": True,
                "text": {"$ne": ""},
            }
        ).sort("created_at", -1).limit(need * 2).to_list(length=need * 2)
        for m in global_own:
            t = (m.get("text") or "").strip()
            if t and not t.startswith(".") and len(t) <= 300 and t not in style_samples:
                style_samples.append(t)
                if len(style_samples) >= 22:
                    break

    # 2. Контекст текущего диалога (последние 14 сообщений)
    recent_docs = await archive_collection.find(
        {"conn_id": conn_id, "chat_id": peer_id}
    ).sort("created_at", -1).limit(14).to_list(length=14)
    recent_docs.reverse()

    history: list[dict] = []
    for d in recent_docs:
        txt = (d.get("text") or "").strip()
        if not txt and d.get("media_type"):
            txt = f"[отправил {d['media_type']}]"
        if not txt or txt.startswith("."):
            continue
        role = "assistant" if d.get("is_owner") else "user"
        history.append({"role": role, "content": txt[:500]})

    return style_samples, history


async def _generate_clone_reply(conn_id: str, peer_id: int, chat_prompt: str = "", multi: bool = False):
    """Генерирует 1 ответ (auto) или 3 варианта (suggest) в точном стиле SUPERADMIN_ID."""
    admin_doc = await _ensure_user_cache(SUPERADMIN_ID)
    global_persona = (admin_doc.get("clone_global_prompt") or "").strip()
    style_samples, history = await _collect_clone_context(conn_id, peer_id)

    samples_block = "\n".join(f"- {s}" for s in style_samples[:20]) if style_samples else "- ок, ща гляну\n- понял тебя"

    extra_rules = []
    if global_persona:
        extra_rules.append(f"Глобальные правила владельца: {global_persona}")
    if chat_prompt:
        extra_rules.append(f"Особая установка для ЭТОГО чата: {chat_prompt}")
    extra_str = ("\n" + "\n".join(extra_rules)) if extra_rules else ""

    if not multi:
        system_prompt = (
            "Ты — цифровой клон владельца Telegram-аккаунта. Отвечай собеседнику ТОЧНО от лица владельца, "
            "максимально копируя его стиль письма: длину фраз, регистр (строчные/заглавные), пунктуацию, сленг и эмодзи.\n"
            "НИКОГДА не признавайся, что ты ИИ или бот. Не пиши канцеляритом и не будь излишне вежливым, если владелец так не пишет.\n"
            "Отвечай коротко и естественно, как в живой переписке в Telegram (1–2 коротких предложения). "
            "Верни ТОЛЬКО текст самого ответа, без кавычек и пояснений."
            f"{extra_str}\n\n"
            f"Примеры реальных сообщений владельца:\n{samples_block}"
        )
        msgs = [{"role": "system", "content": system_prompt}] + history
        if not history:
            msgs.append({"role": "user", "content": "Привет"})
        reply = await _call_clone_llm(msgs, temperature=0.82, max_tokens=220)
        if not reply:
            return None
        return reply.strip().strip('"').strip("«»")

    system_prompt = (
        "Ты — суфлёр владельца Telegram-аккаунта. Придумай ровно 3 разных варианта ответа собеседнику "
        "в стиле владельца (1 — короткий/быстрый, 2 — обычный живой, 3 — чуть развёрнутее или с лёгким юмором).\n"
        "Копируй сленг, регистр и пунктуацию владельца. Не пиши как бот.\n"
        "Верни СТРОГО валидный JSON-массив из 3 строк, например: [\"вариант 1\", \"вариант 2\", \"вариант 3\"]. "
        "Никакого лишнего текста до или после JSON."
        f"{extra_str}\n\n"
        f"Примеры реальных сообщений владельца:\n{samples_block}"
    )
    msgs = [{"role": "system", "content": system_prompt}] + history
    if not history:
        msgs.append({"role": "user", "content": "Привет"})

    raw = await _call_clone_llm(msgs, temperature=0.88, max_tokens=400)
    if not raw:
        return None

    # Парсим JSON-массив из ответа
    variants: list[str] = []
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if match:
        with suppress(Exception):
            parsed = json.loads(match.group(0))
            if isinstance(parsed, list):
                variants = [str(x).strip() for x in parsed if str(x).strip()][:3]

    if not variants:
        lines = [re.sub(r"^\s*[\d\-\*\.\)]+\s*", "", ln).strip().strip('"') for ln in raw.splitlines() if ln.strip()]
        variants = [ln for ln in lines if ln][:3]

    return variants or None


async def _schedule_clone_response(conn_id: str, peer_id: int, latest_text: str):
    """Дебаунсит серию сообщений собеседника (2.5с) и запускает автоответ или суфлёр для SUPERADMIN_ID."""
    key = f"{conn_id}_{peer_id}"
    old_task = _clone_pending_tasks.pop(key, None)
    if old_task and not old_task.done():
        old_task.cancel()

    async def _worker():
        try:
            await asyncio.sleep(2.5)
            cfg = ai_clone_chats.get(key)
            if not cfg:
                return
            if await is_chat_muted(conn_id, peer_id):
                return

            mode = cfg.get("mode", "auto")
            chat_prompt = cfg.get("prompt", "")

            if mode == "auto":
                reply_text = await _generate_clone_reply(conn_id, peer_id, chat_prompt=chat_prompt, multi=False)
                if not reply_text:
                    return
                # Перепроверяем, что клон ещё не выключили пока модель думала
                if key not in ai_clone_chats:
                    return
                with suppress(Exception):
                    await bot.send_chat_action(
                        chat_id=peer_id,
                        action="typing",
                        business_connection_id=conn_id,
                    )
                delay = min(4.0, max(1.2, len(reply_text) * 0.045))
                await asyncio.sleep(delay)
                if key not in ai_clone_chats:
                    return
                sent = await bot.send_message(
                    chat_id=peer_id,
                    text=reply_text,
                    business_connection_id=conn_id,
                )
                if sent:
                    peer_info = await get_peer_info(conn_id, peer_id)
                    peer_name = peer_info.get("first_name") or str(peer_id)
                    with suppress(Exception):
                        await bot.send_message(
                            chat_id=SUPERADMIN_ID,
                            text=(
                                f"🤖 <b>ИИ-клон ответил {html.escape(peer_name)}:</b>\n"
                                f"💬 <i>{html.escape(reply_text[:400])}</i>"
                            ),
                            parse_mode="HTML",
                            disable_web_page_preview=True,
                        )
            else:
                variants = await _generate_clone_reply(conn_id, peer_id, chat_prompt=chat_prompt, multi=True)
                if not variants:
                    return
                sid = _short_id()
                _clone_suggestions[sid] = {
                    "conn_id": conn_id,
                    "peer_id": peer_id,
                    "variants": variants,
                    "chat_prompt": chat_prompt,
                    "latest_text": latest_text,
                }
                peer_info = await get_peer_info(conn_id, peer_id)
                peer_name = peer_info.get("first_name") or str(peer_id)
                uname = f" @{peer_info['username']}" if peer_info.get("username") else ""

                lines = [
                    f"🧠 <b>Суфлёр · {html.escape(peer_name)}{html.escape(uname)}</b>",
                    f"📩 <i>{html.escape((latest_text or '[медиа]')[:180])}</i>",
                    "",
                ]
                builder = InlineKeyboardBuilder()
                nums = ["1️⃣", "2️⃣", "3️⃣"]
                for idx, v in enumerate(variants):
                    lines.append(f"{nums[idx]} {html.escape(v)}")
                    builder.add(_safe_button(text=f"{nums[idx]} Отправить", callback_data=f"clsend|{sid}|{idx}", style="primary"))
                builder.add(_safe_button(text="🔄 Ещё", callback_data=f"clregen|{sid}"))
                builder.add(_safe_button(text="✖️ Игнор", callback_data=f"clign|{sid}", style="danger"))
                builder.adjust(len(variants), 2)

                await _safe_send_msg(
                    chat_id=SUPERADMIN_ID,
                    text="\n".join(lines),
                    reply_markup=builder.as_markup(),
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
        except asyncio.CancelledError:
            return
        except Exception as e:
            print(f"❌ _schedule_clone_response error: {e}")
        finally:
            if _clone_pending_tasks.get(key) is asyncio.current_task():
                _clone_pending_tasks.pop(key, None)

    _clone_pending_tasks[key] = asyncio.create_task(_worker())


@dp.business_message(F.text.lower().regexp(r"^\.клон(?:\s+.*)?$"))
async def cmd_ai_clone(message: Message):
    # СТРОГО ТОЛЬКО ДЛЯ SUPERADMIN_ID
    if not message.from_user or message.from_user.id != SUPERADMIN_ID:
        return

    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or owner_data.get("user_id") != SUPERADMIN_ID:
        return

    peer_id = message.chat.id
    key = f"{conn_id}_{peer_id}"
    await handle_owner_activity(SUPERADMIN_ID, peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    api_url, _, model_name = _get_clone_llm_config()
    if not api_url:
        await _send_ephemeral_or_dm(
            peer_id, SUPERADMIN_ID,
            "⚠️ <b>ИИ-клон:</b> не задан <code>GROQ_API_KEY</code> или <code>OPENAI_API_KEY</code> в переменных окружения."
        )
        return

    raw = message.text[5:].strip()
    low = raw.lower()
    peer_info = await get_peer_info(conn_id, peer_id)
    peer_name = peer_info.get("first_name") or str(peer_id)

    if low in ("стоп", "stop", "выкл", "off"):
        ai_clone_chats.pop(key, None)
        old_t = _clone_pending_tasks.pop(key, None)
        if old_t and not old_t.done():
            old_t.cancel()
        with suppress(Exception):
            await ai_clone_collection.delete_one({"key": key})
        await _send_ephemeral_or_dm(
            peer_id, SUPERADMIN_ID,
            f"🛑 <b>ИИ-клон выключен</b> для чата с <b>{html.escape(peer_name)}</b>."
        )
        return

    if low in ("статус", "status", "инфо"):
        cfg = ai_clone_chats.get(key)
        if not cfg:
            await _send_ephemeral_or_dm(
                peer_id, SUPERADMIN_ID,
                f"🤖 <b>ИИ-клон ({html.escape(peer_name)}):</b> ВЫКЛ\nМодель: <code>{html.escape(model_name or '')}</code>"
            )
            return
        mode_lbl = "🤖 Автопилот" if cfg.get("mode") == "auto" else "🧠 Суфлёр (в ЛС)"
        pr = cfg.get("prompt") or "—"
        await _send_ephemeral_or_dm(
            peer_id, SUPERADMIN_ID,
            f"🤖 <b>ИИ-клон ({html.escape(peer_name)}):</b> ВКЛ\n"
            f"• Режим: <b>{mode_lbl}</b>\n"
            f"• Установка: <i>{html.escape(pr)}</i>\n"
            f"• Модель: <code>{html.escape(model_name or '')}</code>"
        )
        return

    if low.startswith(("промпт ", "prompt ")):
        custom_prompt = raw.split(maxsplit=1)[1].strip()
        cfg = ai_clone_chats.get(key) or {"key": key, "conn_id": conn_id, "peer_id": peer_id, "mode": "auto", "prompt": ""}
        cfg["prompt"] = "" if custom_prompt.lower() in ("сброс", "reset", "-") else custom_prompt
        cfg["peer_name"] = peer_name
        ai_clone_chats[key] = cfg
        with suppress(Exception):
            await ai_clone_collection.update_one({"key": key}, {"$set": cfg}, upsert=True)
        await _send_ephemeral_or_dm(
            peer_id, SUPERADMIN_ID,
            f"📝 <b>Установка ИИ-клона обновлена</b> ({html.escape(peer_name)}):\n"
            f"<i>{html.escape(cfg['prompt'] or 'сброшена')}</i>"
        )
        return

    mode = "suggest" if low.startswith(("суфлер", "суфлёр", "suggest", "подсказ")) else "auto"
    existing_prompt = (ai_clone_chats.get(key) or {}).get("prompt", "")
    cfg = {
        "key": key,
        "conn_id": conn_id,
        "peer_id": peer_id,
        "peer_name": peer_name,
        "mode": mode,
        "prompt": existing_prompt,
    }
    ai_clone_chats[key] = cfg
    with suppress(Exception):
        await ai_clone_collection.update_one({"key": key}, {"$set": cfg}, upsert=True)

    mode_lbl = "🤖 Автопилот (сам отвечает)" if mode == "auto" else "🧠 Суфлёр (3 варианта в ЛС)"
    await _send_ephemeral_or_dm(
        peer_id, SUPERADMIN_ID,
        f"✅ <b>ИИ-клон включён</b> для <b>{html.escape(peer_name)}</b>\n"
        f"• Режим: <b>{mode_lbl}</b>\n"
        f"• Модель: <code>{html.escape(model_name or '')}</code>\n"
        f"<i>Отключить: <code>.клон стоп</code></i>"
    )


@dp.callback_query(F.data.startswith("clsend|"))
async def clone_send_variant_cb(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID:
        return
    parts = call.data.split("|")
    if len(parts) != 3:
        return
    _, sid, idx_str = parts
    data = _clone_suggestions.pop(sid, None)
    if not data:
        with suppress(TelegramBadRequest):
            await call.answer("Варианты устарели", show_alert=True)
        return
    idx = int(idx_str)
    variants = data.get("variants") or []
    if idx < 0 or idx >= len(variants):
        return

    chosen = variants[idx]
    with suppress(Exception):
        await bot.send_message(
            chat_id=data["peer_id"],
            text=chosen,
            business_connection_id=data["conn_id"],
        )
    await _safe_edit_msg(call.message, f"✅ <b>Отправлено в чат:</b>\n{html.escape(chosen)}", reply_markup=None)
    with suppress(TelegramBadRequest):
        await call.answer("Отправлено!")


@dp.callback_query(F.data.startswith("clregen|"))
async def clone_regen_variant_cb(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID:
        return
    parts = call.data.split("|")
    if len(parts) != 2:
        return
    sid = parts[1]
    data = _clone_suggestions.get(sid)
    if not data:
        with suppress(TelegramBadRequest):
            await call.answer("Сессия устарела", show_alert=True)
        return
    with suppress(TelegramBadRequest):
        await call.answer("Генерирую новые варианты...")

    variants = await _generate_clone_reply(
        data["conn_id"], data["peer_id"], chat_prompt=data.get("chat_prompt", ""), multi=True
    )
    if not variants:
        return
    data["variants"] = variants
    _clone_suggestions[sid] = data

    peer_info = await get_peer_info(data["conn_id"], data["peer_id"])
    peer_name = peer_info.get("first_name") or str(data["peer_id"])
    lines = [
        f"🧠 <b>Суфлёр · {html.escape(peer_name)} (обновлено)</b>",
        f"📩 <i>{html.escape((data.get('latest_text') or '[медиа]')[:180])}</i>",
        "",
    ]
    builder = InlineKeyboardBuilder()
    nums = ["1️⃣", "2️⃣", "3️⃣"]
    for idx, v in enumerate(variants):
        lines.append(f"{nums[idx]} {html.escape(v)}")
        builder.add(_safe_button(text=f"{nums[idx]} Отправить", callback_data=f"clsend|{sid}|{idx}", style="primary"))
    builder.add(_safe_button(text="🔄 Ещё", callback_data=f"clregen|{sid}"))
    builder.add(_safe_button(text="✖️ Игнор", callback_data=f"clign|{sid}", style="danger"))
    builder.adjust(len(variants), 2)

    await _safe_edit_msg(call.message, "\n".join(lines), reply_markup=builder.as_markup())


@dp.callback_query(F.data.startswith("clign|"))
async def clone_ignore_variant_cb(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID:
        return
    parts = call.data.split("|")
    if len(parts) == 2:
        _clone_suggestions.pop(parts[1], None)
    await _safe_edit_msg(call.message, "✖️ <i>Пропущено.</i>", reply_markup=None)
    with suppress(TelegramBadRequest):
        await call.answer()


# ==========================================
# ПОДКЛЮЧЕНИЕ БИЗНЕС-БОТА
# ==========================================
async def is_bot_connected(user_id: int) -> bool:
    if any(c.get("user_id") == user_id for c in connections_cache.values()):
        return True
    conn = await connections_collection.find_one({"user_id": user_id})
    if conn:
        connections_cache[conn["business_connection_id"]] = conn
        return True
    return False


def is_foreign_bot(message) -> bool:
    u = getattr(message, "from_user", None)
    if u is None:
        return False
    if u.id == BOT_ID:
        return False
    if getattr(u, "is_bot", False):
        return True
    via = getattr(message, "via_bot", None)
    if via and via.id != BOT_ID:
        return True
    return False


def get_connect_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔗 Открыть настройки Telegram", url="tg://settings/edit")],
        [InlineKeyboardButton(text="✅ Я подключил — проверить", callback_data="check_connection")]
    ])


def get_connect_text() -> str:
    return (
        "1. Настройки профиля - <a href=\"tg://settings/edit\">tg://settings/edit</a>\n\n"
        "2. «Автоматизация чатов»\n\n"
        f"3. В поиск <code>{BOT_USERNAME}</code> - добавить\n\n"
        "4. Дайте все права на сообщения"
    )


# ==========================================
# ПОКАЗ МЕНЮ
# ==========================================
async def show_menu(call: CallbackQuery, caption: str, kb, with_photo: bool = True):
    msg = call.message
    if len(caption) > CAPTION_LIMIT:
        with_photo = False
    try:
        if with_photo:
            if msg.photo:
                await msg.edit_caption(caption=caption, reply_markup=kb, parse_mode="HTML")
            else:
                with suppress(Exception):
                    await msg.delete()
                await bot.send_photo(
                    chat_id=call.from_user.id,
                    photo=MENU_PHOTO,
                    caption=caption,
                    reply_markup=kb,
                    parse_mode="HTML"
                )
        else:
            if msg.photo:
                with suppress(Exception):
                    await msg.delete()
                await bot.send_message(
                    chat_id=call.from_user.id,
                    text=caption,
                    reply_markup=kb,
                    parse_mode="HTML",
                    disable_web_page_preview=True
                )
            else:
                with suppress(TelegramBadRequest):
                    await msg.edit_text(
                        caption, reply_markup=kb,
                        parse_mode="HTML",
                        disable_web_page_preview=True
                    )
    except TelegramBadRequest as e:
        if "not modified" not in str(e).lower():
            print(f"show_menu TB: {e}")
            with suppress(Exception):
                await call.answer("⚠️ Не удалось обновить меню", show_alert=False)
    except Exception as e:
        print(f"show_menu error: {e}")
        with suppress(Exception):
            await call.answer("⚠️ Ошибка обновления меню", show_alert=False)


# ==========================================
# ФОРМАТИРОВАНИЕ ТЕКСТА
# ==========================================
def apply_format(text: str, mode: list) -> str:
    if not mode or not isinstance(mode, list):
        return text

    def _do(t: str) -> str:
        r = t.upper() if "caps" in mode else t
        r = html.escape(r)
        if "bold" in mode:
            r = f"<b>{r}</b>"
        if "italic" in mode:
            r = f"<i>{r}</i>"
        return r

    result = _do(text)
    if len(result) <= 4096:
        return result

    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if len(_do(text[:mid])) <= 4096:
            low = mid
        else:
            high = mid - 1
    return _do(text[:low])


def format_mode_label(mode: list) -> str:
    if not mode:
        return "ВЫКЛ"
    labels = {"caps": "КАПС", "bold": "жирный", "italic": "курсив"}
    return " + ".join(labels[m] for m in mode if m in labels)


# ==========================================
# GOOGLE DRIVE (ЭКОНОМИЯ ОЗУ 512 MB RENDER)
# ==========================================
_folder_cache = TTLCache(maxsize=500, ttl=86400)
drive_lock = asyncio.Lock()
ROOT_FOLDER_NAME = "TelegramArchiveBot"
_shared_drive_service = None
_shared_creds = None


def get_drive_service():
    """
    Использует ОДИН экземпляр клиента Google Drive строго внутри drive_lock.
    Не плодит дубликаты схем API в оперативной памяти!
    """
    global _shared_drive_service, _shared_creds
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN):
        return None
    try:
        if _shared_creds is None:
            _shared_creds = Credentials(
                token=None,
                refresh_token=GOOGLE_REFRESH_TOKEN,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=GOOGLE_CLIENT_ID,
                client_secret=GOOGLE_CLIENT_SECRET,
                scopes=["https://www.googleapis.com/auth/drive.file"],
            )
        if not _shared_creds.valid or _shared_creds.expired:
            _shared_creds.refresh(Request())
            _shared_drive_service = None

        if _shared_drive_service is None:
            _shared_drive_service = build("drive", "v3", credentials=_shared_creds, cache_discovery=False)
        return _shared_drive_service
    except Exception as e:
        print(f"❌ Google Drive init error: {e}")
        _shared_drive_service = None
        return None


def _find_folder(service, name: str, parent_id: str | None) -> str | None:
    safe_name = name.replace("\\", "\\\\").replace("'", "\\'")
    q = f"name = '{safe_name}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    if parent_id:
        q += f" and '{parent_id}' in parents"
    try:
        result = service.files().list(q=q, fields="files(id, name)", pageSize=1).execute()
        files = result.get("files", [])
        return files[0]["id"] if files else None
    except Exception as e:
        print(f"Drive find_folder error: {e}")
        return None


def _create_folder(service, name: str, parent_id: str | None) -> str:
    meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent_id:
        meta["parents"] = [parent_id]
    folder = service.files().create(body=meta, fields="id").execute()
    return folder["id"]


def _get_or_create_folder_unlocked(service, path: str) -> str | None:
    if path in _folder_cache:
        return _folder_cache[path]

    parts = [p for p in path.split("/") if p]
    parent = None
    current_path = ""
    for part in parts:
        current_path = f"{current_path}/{part}" if current_path else part
        if current_path in _folder_cache:
            parent = _folder_cache[current_path]
            continue
        existing = _find_folder(service, part, parent)
        if existing:
            _folder_cache[current_path] = existing
            parent = existing
        else:
            parent = _create_folder(service, part, parent)
            _folder_cache[current_path] = parent
    return parent


def _sanitize(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", (name or "unknown"))[:80]


# ==========================================
# КЕШ СОБЕСЕДНИКОВ
# ==========================================
_peer_cache = TTLCache(maxsize=2000, ttl=86400)


async def get_peer_info(conn_id: str, peer_id: int) -> dict:
    key = (conn_id, peer_id)
    if key in _peer_cache:
        return _peer_cache[key]

    doc = await archive_collection.find_one(
        {"conn_id": conn_id, "chat_id": peer_id, "is_owner": False},
        sort=[("created_at", -1)]
    )
    if doc:
        info = {
            "first_name": doc.get("first_name") or "Без имени",
            "username": doc.get("username") or ""
        }
        _peer_cache[key] = info
        return info

    try:
        chat = await bot.get_chat(peer_id)
        info = {
            "first_name": chat.first_name or "Без имени",
            "username": chat.username or ""
        }
    except Exception:
        info = {"first_name": "Без имени", "username": ""}

    _peer_cache[key] = info
    return info


# ==========================================
# АРХИВАЦИЯ
# ==========================================
def _extract_media_info(message: Message):
    if message.photo:
        return "photo", message.photo[-1].file_id, "jpg", "image/jpeg", message.photo[-1].file_size
    if message.video:
        return "video", message.video.file_id, "mp4", "video/mp4", message.video.file_size
    if message.video_note:
        return "video_note", message.video_note.file_id, "mp4", "video/mp4", message.video_note.file_size
    if message.animation:
        return "animation", message.animation.file_id, "mp4", "video/mp4", message.animation.file_size
    if message.document:
        fname = message.document.file_name or "file"
        ext = fname.rsplit(".", 1)[-1] if "." in fname else "bin"
        return "document", message.document.file_id, ext, message.document.mime_type or "application/octet-stream", message.document.file_size
    if message.audio:
        return "audio", message.audio.file_id, "mp3", message.audio.mime_type or "audio/mpeg", message.audio.file_size
    if message.voice:
        return "voice", message.voice.file_id, "ogg", "audio/ogg", message.voice.file_size
    if message.sticker:
        return "sticker", message.sticker.file_id, "webp", "image/webp", message.sticker.file_size
    return None, None, None, None, None


async def check_and_save_protected_media(message: Message, owner_id: int):
    reply = message.reply_to_message
    if not reply or not getattr(reply, "has_protected_content", False):
        return

    file_id, filename, fsize = None, "saved", 0
    if reply.photo:
        file_id, filename, fsize = reply.photo[-1].file_id, "saved.jpg", reply.photo[-1].file_size
    elif reply.video:
        file_id, filename, fsize = reply.video.file_id, "saved.mp4", reply.video.file_size
    elif reply.video_note:
        file_id, filename, fsize = reply.video_note.file_id, "saved_note.mp4", reply.video_note.file_size
    elif reply.animation:
        file_id, filename, fsize = reply.animation.file_id, "saved.mp4", reply.animation.file_size
    elif reply.voice:
        file_id, filename, fsize = reply.voice.file_id, "saved_voice.ogg", reply.voice.file_size
    elif reply.audio:
        file_id, filename, fsize = reply.audio.file_id, reply.audio.file_name or "saved_audio.mp3", reply.audio.file_size
    elif reply.document:
        file_id, filename, fsize = reply.document.file_id, reply.document.file_name or "saved.bin", reply.document.file_size

    if not file_id or (fsize and fsize > 15 * 1024 * 1024):
        return

    try:
        file = await bot.get_file(file_id)
        buffer = await bot.download_file(file.file_path)
        input_file = BufferedInputFile(buffer.read(), filename=filename)
        await bot.send_document(chat_id=owner_id, document=input_file, caption="🕵️ Сохранено из исчезающего сообщения")
    except Exception as e:
        print(f"save_replied_media error: {e}")
    finally:
        gc.collect()


async def upload_media_bg(archive_id, file_id, media_type, ext, mime, peer_name_raw, peer_id, owner_name, file_size):
    # Не грузим на Google Drive обычные стикеры и файлы тяжелее 10 МБ (защита 512 МБ RAM на Render)
    if media_type == "sticker":
        return
    if file_size and file_size > 10 * 1024 * 1024:
        return
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN):
        return

    # ОЧЕРЕДЬ В НАЧАЛЕ: качаем в /tmp (который в RAM на Render) строго по ОДНОМУ файлу!
    async with drive_lock:
        tmp_path = None
        try:
            peer_name = _sanitize(peer_name_raw or f"peer_{peer_id}")
            owner_folder = _sanitize(owner_name)
            folder_path = f"{ROOT_FOLDER_NAME}/{owner_folder}/{peer_name} ({peer_id})/media"

            file_obj = await bot.get_file(file_id)
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            filename = f"{ts}_{media_type}.{ext}"

            with tempfile.NamedTemporaryFile(delete=False, suffix=f".{ext}") as tmp:
                tmp_path = tmp.name
            await bot.download_file(file_obj.file_path, destination=tmp_path)

            def _sync_full_upload():
                global _shared_drive_service
                try:
                    service = get_drive_service()
                    if not service:
                        return None
                    folder_id = _get_or_create_folder_unlocked(service, folder_path)
                    if not folder_id:
                        return None
                    media = MediaFileUpload(tmp_path, mimetype=mime, resumable=False)
                    meta = {"name": filename, "parents": [folder_id]}
                    return service.files().create(body=meta, media_body=media, fields="id, webViewLink").execute()
                except Exception as ex:
                    _shared_drive_service = None
                    raise ex

            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, _sync_full_upload)

            if result:
                await archive_collection.update_one(
                    {"_id": archive_id},
                    {"$set": {"drive_link": result.get("webViewLink"), "drive_file_id": result.get("id")}}
                )
                print(f"✅ Медиа загружено на Google Drive: {media_type} для {peer_id}")
        except Exception as e:
            print(f"❌ upload_media_bg error: {e}")
        finally:
            if tmp_path:
                with suppress(Exception):
                    os.remove(tmp_path)
            gc.collect()


async def save_message_quick(message: Message, conn_id: str, peer_id: int, owner_id: int, owner_name: str, is_owner: bool):
    text = message.text or message.caption or ""
    media_type, file_id, ext, mime, file_size = _extract_media_info(message)

    if is_owner:
        peer_info = await get_peer_info(conn_id, peer_id)
    else:
        peer_info = {
            "first_name": message.from_user.first_name or "Без имени",
            "username": message.from_user.username or ""
        }
        _peer_cache[(conn_id, peer_id)] = peer_info

    doc = {
        "conn_id": conn_id,
        "chat_id": peer_id,
        "owner_id": owner_id,
        "message_id": message.message_id,
        "user_id": message.from_user.id,
        "first_name": message.from_user.first_name or "Без имени",
        "username": message.from_user.username or "",
        "peer_first_name": peer_info["first_name"],
        "peer_username": peer_info["username"],
        "text": text,
        "is_owner": is_owner,
        "media_type": media_type,
        "media_file_id": file_id,
        "drive_link": None,
        "drive_file_id": None,
        "is_deleted": False,
        "is_edited": False,
        "old_text": None,
        "is_viewed": False,
        "created_at": datetime.now(timezone.utc),
    }

    try:
        result = await archive_collection.insert_one(doc)
        doc["_id"] = result.inserted_id
    except Exception as e:
        print(f"save_message_quick insert error: {e}")
        return None

    if media_type and file_id and media_type != "sticker":
        asyncio.create_task(upload_media_bg(
            doc["_id"], file_id, media_type, ext, mime,
            peer_info["first_name"], peer_id, owner_name, file_size
        ))

    return doc


# ==========================================
# УВЕДОМЛЕНИЯ
# ==========================================
async def notify_owner_about_deletion(
    owner_id, sender_name, sender_username, text,
    media_type=None, drive_link=None, deleted_at=None, file_id=None
):
    time_str = deleted_at.strftime("%d.%m %H:%M") if deleted_at else datetime.now().strftime("%d.%m %H:%M")
    uname = f" @{sender_username}" if sender_username else ""

    media_sent = False
    if file_id and media_type:
        caption = f"🗑 Удалено · {sender_name}{uname}"
        try:
            if media_type == "photo":
                await bot.send_photo(chat_id=owner_id, photo=file_id, caption=caption)
                media_sent = True
            elif media_type == "video":
                await bot.send_video(chat_id=owner_id, video=file_id, caption=caption)
                media_sent = True
            elif media_type == "video_note":
                await bot.send_video_note(chat_id=owner_id, video_note=file_id)
                media_sent = True
            elif media_type == "animation":
                await bot.send_animation(chat_id=owner_id, animation=file_id, caption=caption)
                media_sent = True
            elif media_type == "voice":
                await bot.send_voice(chat_id=owner_id, voice=file_id)
                media_sent = True
            elif media_type == "audio":
                await bot.send_audio(chat_id=owner_id, audio=file_id, caption=caption)
                media_sent = True
            elif media_type == "document":
                await bot.send_document(chat_id=owner_id, document=file_id, caption=caption)
                media_sent = True
            elif media_type == "sticker":
                await bot.send_sticker(chat_id=owner_id, sticker=file_id)
                media_sent = True
        except Exception as e:
            print(f"notify send_media error: {e}")

    parts = ["🗑 <b>Удалено сообщение</b>"]
    parts.append(f"👤 От: <b>{html.escape(sender_name)}</b>{html.escape(uname)}")
    parts.append(f"🕐 {time_str}")

    if text:
        preview = text[:500] + ("..." if len(text) > 500 else "")
        parts.append("")
        parts.append(f"💬 {html.escape(preview)}")

    if media_type:
        if media_sent:
            parts.append(f"📎 [{media_type}] — отправлено выше")
        elif drive_link:
            parts.append(f'📎 <a href="{drive_link}">[{media_type} · Drive]</a>')
        else:
            parts.append(f"📎 [{media_type}] — нет доступа к файлу")

    with suppress(Exception):
        await bot.send_message(
            chat_id=owner_id,
            text="\n".join(parts),
            parse_mode="HTML",
            disable_web_page_preview=True
        )


async def notify_owner_about_edit(owner_id, sender_name, sender_username, old_text, new_text, edited_at=None):
    time_str = edited_at.strftime("%d.%m %H:%M") if edited_at else datetime.now().strftime("%d.%m %H:%M")
    uname = f" @{sender_username}" if sender_username else ""
    old_preview = (old_text or "")[:400] + ("..." if len(old_text or "") > 400 else "")
    new_preview = (new_text or "")[:400] + ("..." if len(new_text or "") > 400 else "")

    body = (
        f"✏️ <b>Изменено сообщение</b>\n"
        f"👤 От: <b>{html.escape(sender_name)}</b>{html.escape(uname)}\n"
        f"🕐 {time_str}\n\n"
        f"📝 <b>Было:</b>\n<i>{html.escape(old_preview or '[пусто]')}</i>\n\n"
        f"📝 <b>Стало:</b>\n{html.escape(new_preview or '[пусто]')}"
    )
    with suppress(Exception):
        await bot.send_message(chat_id=owner_id, text=body, parse_mode="HTML", disable_web_page_preview=True)


# ==========================================
# GIFT SATELLITE & NFTMATCH API
# ==========================================
async def fetch_gift_satellite(endpoint: str, params: dict = None, retry: int = 2):
    if not GIFT_SATELLITE_TOKEN:
        return None
    headers = {"Authorization": f"Token {GIFT_SATELLITE_TOKEN}"}
    url = f"{GIFT_SATELLITE_BASE}{endpoint}"
    session = get_http_session()
    for attempt in range(retry + 1):
        try:
            async with session.get(url, headers=headers, params=params, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    return await resp.json()
                elif resp.status == 429 and attempt < retry:
                    await asyncio.sleep(1.5)
                    continue
                return None
        except Exception as e:
            print(f"GiftSatellite error: {e}")
            if attempt < retry:
                await asyncio.sleep(1.0)
    return None


async def fetch_nftmatch(endpoint: str, params: dict = None, retry: int = 2):
    """GET-запрос к nftmatch.pro. Возвращает dict/list/float/int или None."""
    if not NFTMATCH_API_KEY:
        return None
    headers = {
        "accept": "application/json",
        "Authorization": NFTMATCH_API_KEY
    }
    url = f"{NFTMATCH_BASE}{endpoint}"
    session = get_http_session()
    for attempt in range(retry + 1):
        try:
            async with session.get(url, headers=headers, params=params, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    try:
                        return await resp.json(content_type=None)
                    except Exception:
                        text_val = (await resp.text()).strip()
                        try:
                            return float(text_val)
                        except ValueError:
                            return text_val
                elif resp.status == 429 and attempt < retry:
                    await asyncio.sleep(1.5)
                    continue
                return None
        except Exception as e:
            print(f"NFTMatch error: {e}")
            if attempt < retry:
                await asyncio.sleep(1.0)
    return None


def _extract_mono_percent(mono_resp) -> int | None:
    """Извлекает процент монохромности (0-100) из ответа /MonoCoof/MonohromeCoof."""
    if mono_resp is None or isinstance(mono_resp, Exception):
        return None

    val = None
    if isinstance(mono_resp, (int, float)):
        val = float(mono_resp)
    elif isinstance(mono_resp, str):
        cleaned = mono_resp.replace("%", "").replace(",", ".").strip()
        with suppress(ValueError):
            val = float(cleaned)
    elif isinstance(mono_resp, dict):
        for k in ("monohromeCoof", "monochromeCoof", "coof", "coef", "coefficient", "score", "percent", "percentage", "value", "result", "data"):
            if k in mono_resp and isinstance(mono_resp[k], (int, float, str)):
                with suppress(ValueError):
                    val = float(str(mono_resp[k]).replace("%", "").replace(",", ".").strip())
                    break
        if val is None:
            for v in mono_resp.values():
                if isinstance(v, (int, float)):
                    val = float(v)
                    break

    if val is None:
        return None

    if 0 < val <= 1.0:
        val *= 100
    return max(0, min(100, round(val)))


def _extract_color_weight(profile_resp, main_colors_resp) -> int | None:
    """Извлекает вес основного цвета (%) из MatchV2ColorProfile или MainColors."""
    # 1. Пробуем MatchV2ColorProfile (cubes с весами)
    if isinstance(profile_resp, dict):
        cubes = profile_resp.get("cubes") or []
        if isinstance(cubes, list) and cubes:
            weights = [c.get("weight", 0) for c in cubes if isinstance(c, dict) and isinstance(c.get("weight"), (int, float))]
            if weights:
                total = sum(weights)
                max_w = max(weights)
                if total > 0:
                    pct = (max_w / total * 100) if total > 1.5 else (max_w * 100 if max_w <= 1.0 else max_w)
                    return max(0, min(100, round(pct)))

        for k in ("colorWeight", "weight", "mainColorWeight", "dominantWeight", "percent", "percentage"):
            if k in profile_resp and isinstance(profile_resp[k], (int, float)):
                val = float(profile_resp[k])
                if 0 < val <= 1.0:
                    val *= 100
                return max(0, min(100, round(val)))

    # 2. Пробуем /ListGifts/{Gift}/{Model}/MainColors
    if isinstance(main_colors_resp, list) and main_colors_resp:
        vals = []
        for item in main_colors_resp:
            if isinstance(item, dict):
                for k in ("weight", "percent", "percentage", "share", "value", "coof"):
                    if k in item and isinstance(item[k], (int, float)):
                        vals.append(float(item[k]))
                        break
            elif isinstance(item, (int, float)):
                vals.append(float(item))
        if vals:
            max_v = max(vals)
            if 0 < max_v <= 1.0:
                max_v *= 100
            return max(0, min(100, round(max_v)))
    elif isinstance(main_colors_resp, dict):
        nums = [float(v) for v in main_colors_resp.values() if isinstance(v, (int, float))]
        if nums:
            max_v = max(nums)
            if 0 < max_v <= 1.0:
                max_v *= 100
            return max(0, min(100, round(max_v)))

    return None


async def get_gift_card_data(slug: str) -> dict:
    """
    Собирает данные по подарку из Gift Satellite + nftmatch.pro (MonohromeCoof + Вес цвета).
    """
    result: dict = {"slug": slug}
    gift_info = await fetch_gift_satellite(f"/gift/by-slug/{slug}")
    if gift_info:
        result["collection_name"] = gift_info.get("collectionName", "")
        result["model"] = gift_info.get("modelName", "")
        result["backdrop"] = gift_info.get("backdropName", "")
        result["symbol"] = gift_info.get("symbolName", "")
        result["number"] = gift_info.get("number")

    collection = result.get("collection_name", "")
    model_name = result.get("model", "")
    backdrop_name = result.get("backdrop", "")

    async def _noop():
        return None

    collection_encoded = urllib.parse.quote(collection, safe="")
    model_encoded = urllib.parse.quote(model_name, safe="")

    gs_task = asyncio.create_task(
        fetch_gift_satellite(f"/search/tg/{collection_encoded}") if collection else _noop()
    )
    nm_models_task = asyncio.create_task(
        fetch_nftmatch(f"/ListGifts/{collection_encoded}/AllModelNames") if collection else _noop()
    )
    nm_mono_task = asyncio.create_task(
        fetch_nftmatch(
            "/MonoCoof/MonohromeCoof",
            params={
                "nameGift": collection,
                "nameModel": model_name,
                "nameColor": backdrop_name,
            }
        ) if (collection and model_name and backdrop_name) else _noop()
    )
    nm_profile_task = asyncio.create_task(
        fetch_nftmatch(
            "/MonoCoof/MatchV2ColorProfile",
            params={"nameGift": collection, "nameModel": model_name}
        ) if (collection and model_name) else _noop()
    )
    nm_main_colors_task = asyncio.create_task(
        fetch_nftmatch(f"/ListGifts/{collection_encoded}/{model_encoded}/MainColors")
        if (collection and model_name) else _noop()
    )

    offers_raw, nm_models, mono_resp, profile_resp, main_colors_resp = await asyncio.gather(
        gs_task, nm_models_task, nm_mono_task, nm_profile_task, nm_main_colors_task,
        return_exceptions=True
    )

    if isinstance(offers_raw, list):
        model_offers = [o for o in offers_raw if o.get("modelName") == model_name]
        result["model_offers"] = model_offers
        model_prices = [o["normalizedPrice"] for o in model_offers if o.get("normalizedPrice")]
        if model_prices:
            result["floor_ton"] = min(model_prices)
        all_prices = [o["normalizedPrice"] for o in offers_raw if o.get("normalizedPrice")]
        if all_prices:
            result["collection_floor_ton"] = min(all_prices)

    if isinstance(nm_models, list) and model_name:
        for item in nm_models:
            if isinstance(item, dict) and item.get("nameModel", "").lower() == model_name.lower():
                result["is_monochrome"] = item.get("isMonohrome", False)
                result["floor_ton_nm"] = item.get("floorPrice")
                break

    mono_score = _extract_mono_percent(mono_resp)
    if mono_score is not None:
        result["mono_score"] = mono_score

    color_weight = _extract_color_weight(profile_resp, main_colors_resp)
    if color_weight is not None:
        result["color_weight"] = color_weight

    return result


def format_gift_card(data: dict, exchange_cache: dict | None = None) -> str:
    if not data or not data.get("collection_name"):
        return "❌ Подарок не найден."

    slug = data.get("slug", "")
    collection = data.get("collection_name", "Подарок")
    number = data.get("number", "?")
    model = data.get("model", "")
    backdrop = data.get("backdrop", "")
    symbol = data.get("symbol", "")

    cache = exchange_cache or EXCHANGE_CACHE
    lines: list[str] = []

    if slug:
        link = f'<a href="https://t.me/nft/{slug}">{html.escape(collection)} #{number}</a>'
    else:
        link = f"<b>{html.escape(collection)} #{number}</b>"
    lines.append(f"🎁 {link}")

    attrs = []
    if model:    attrs.append(f"Модель: <b>{html.escape(model)}</b>")
    if backdrop: attrs.append(f"Фон: <b>{html.escape(backdrop)}</b>")
    if symbol:   attrs.append(f"Узор: <b>{html.escape(symbol)}</b>")
    if attrs:
        lines.append(" · ".join(attrs))

    lines.append("━━━━━━━━━━━━━━━━━━━━")

    mono_score = data.get("mono_score")
    if mono_score is not None:
        bar_filled = round(mono_score / 10)
        bar = "█" * bar_filled + "░" * (10 - bar_filled)
        lines.append(f"⚫️ <b>Монохромность: {mono_score}%</b>")
        lines.append(f"<code>[{bar}]</code>")
    elif data.get("is_monochrome"):
        lines.append("⚫️ <b>Монохромная модель</b>")

    color_weight = data.get("color_weight")
    if color_weight is not None:
        lines.append(f"🎨 <b>Вес цвета: {color_weight}%</b>")

    lines.append("")
    lines.append("💎 <b>Рыночные данные:</b>")

    def _price_line(floor_ton: float, prefix: str) -> str:
        parts = [f"{floor_ton:.2f} TON"]
        r_ton = cache.get("TON")
        if r_ton:
            usdt = floor_ton * r_ton
            parts.append(f"{usdt:.2f} USDT")
            r_rub = cache.get("RUB")
            if r_rub:
                rub = usdt / r_rub
                parts.append(f"{rub:,.0f} RUB".replace(",", " "))
            r_stars = cache.get("STARS")
            if r_stars:
                stars = usdt / r_stars
                parts.append(f"{int(round(stars))} ⭐")
        return f"{prefix} " + " | ".join(parts)

    floor_ton = data.get("floor_ton") or data.get("floor_ton_nm")
    coll_floor = data.get("collection_floor_ton")

    if floor_ton is not None and coll_floor is not None:
        lines.append(_price_line(floor_ton, "├ Floor (модель):"))
        lines.append(_price_line(coll_floor, "└ Floor (коллекция):"))
    elif floor_ton is not None:
        lines.append(_price_line(floor_ton, "└ Floor (модель):"))
    elif coll_floor is not None:
        lines.append(_price_line(coll_floor, "└ Floor (коллекция):"))
    else:
        lines.append("<i>Рыночные данные недоступны</i>")

    return "\n".join(lines)


# ==========================================
# КУРСЫ И МАТЕМАТИКА
# ==========================================
EXCHANGE_CACHE = {}
STARS_USD_RATE = 0.015

CURRENCY_ALIASES = {
    "usd": "USDT", "usdt": "USDT", "доллар": "USDT", "доллары": "USDT", "долларов": "USDT", "доллара": "USDT",
    "долл": "USDT", "долл.": "USDT", "бакс": "USDT", "баксы": "USDT", "баксов": "USDT", "бакса": "USDT",
    "бачей": "USDT", "бач": "USDT", "бач.": "USDT", "баксик": "USDT", "баксиков": "USDT", "баксика": "USDT",
    "зеленый": "USDT", "зелёный": "USDT", "зеленых": "USDT", "зелёных": "USDT", "зелень": "USDT", "зелени": "USDT",
    "юсд": "USDT", "юсдт": "USDT", "усд": "USDT", "усдт": "USDT", "тетер": "USDT", "тетеры": "USDT", 
    "тетеров": "USDT", "тетера": "USDT", "тезер": "USDT", "тезеры": "USDT", "тезеров": "USDT", "тезера": "USDT",
    "юста": "USDT", "юст": "USDT", "$": "USDT", "💵": "USDT", "💰": "USDT", "💲": "USDT",
    "rub": "RUB", "руб": "RUB", "руб.": "RUB", "рубль": "RUB", "рубли": "RUB", "рублей": "RUB", "рубля": "RUB", "рублю": "RUB",
    "рубас": "RUB", "рубасов": "RUB", "рубаса": "RUB", "рубасы": "RUB", "рубчик": "RUB", "рубчики": "RUB", "рубчиков": "RUB",
    "деревянный": "RUB", "деревянных": "RUB", "деревянные": "RUB", "р": "RUB", "р.": "RUB", "₽": "RUB",
    "eur": "EUR", "евро": "EUR", "еврик": "EUR", "еврики": "EUR", "евриков": "EUR", "еврика": "EUR", "евра": "EUR", "евров": "EUR", "€": "EUR",
    "cny": "CNY", "юань": "CNY", "юани": "CNY", "юаней": "CNY", "юаня": "CNY", "юан": "CNY", "yuan": "CNY", 
    "юанчики": "CNY", "женьминьби": "CNY", "жэньминьби": "CNY", "¥": "CNY",
    "btc": "BTC", "биткоин": "BTC", "биткоины": "BTC", "биткоинов": "BTC", "биткоина": "BTC", "биткойн": "BTC", 
    "биткойны": "BTC", "биткойнов": "BTC", "биток": "BTC", "битки": "BTC", "битков": "BTC", "битка": "BTC", 
    "бит": "BTC", "биты": "BTC", "битов": "BTC", "₿": "BTC",
    "ton": "TON", "тон": "TON", "тона": "TON", "тонов": "TON", "тоны": "TON", "тоник": "TON", "тоника": "TON", 
    "тоников": "TON", "тонику": "TON", "грам": "TON", "грама": "TON", "грамов": "TON", "граммы": "TON", 
    "грамм": "TON", "gram": "TON", "grams": "TON", "павлуша": "TON", "дуров": "TON", "💎": "TON",
    "stars": "STARS", "star": "STARS", "звезда": "STARS", "звёзда": "STARS", "звезды": "STARS", "звёзды": "STARS",
    "звезд": "STARS", "звёзд": "STARS", "звезде": "STARS", "звёзде": "STARS", "звездочка": "STARS", "звёздочка": "STARS",
    "звездочки": "STARS", "звёздочки": "STARS", "звездочек": "STARS", "звёздочек": "STARS", "зв": "STARS", "зв.": "STARS",
    "звездулька": "STARS", "звездульки": "STARS", "starчик": "STARS", "стар": "STARS", "стары": "STARS", "старов": "STARS",
    "⭐": "STARS", "🌟": "STARS", "✨": "STARS",
    "eth": "ETH", "эфир": "ETH", "эфира": "ETH", "эфиров": "ETH", "эфиры": "ETH", "эфириум": "ETH", "эфирка": "ETH", 
    "эфирки": "ETH", "эфирок": "ETH", "эфирчик": "ETH", "эфирчика": "ETH", "Ξ": "ETH",
    "kzt": "KZT", "тенге": "KZT", "теньге": "KZT", "теньга": "KZT", "тг": "KZT", "тг.": "KZT", "₸": "KZT",
    "uah": "UAH", "гривна": "UAH", "гривны": "UAH", "гривен": "UAH", "гривне": "UAH", "гривня": "UAH", "гривню": "UAH",
    "грн": "UAH", "грн.": "UAH", "₴": "UAH",
    "gbp": "GBP", "фунт": "GBP", "фунты": "GBP", "фунтов": "GBP", "фунта": "GBP", "стерлинг": "GBP", "стерлинги": "GBP", 
    "стерлингов": "GBP", "£": "GBP",
    "jpy": "JPY", "иена": "JPY", "иены": "JPY", "иен": "JPY", "йена": "JPY", "йены": "JPY", "йен": "JPY",
}

ALL_CURRENCIES = ["RUB", "USDT", "EUR", "CNY", "KZT", "UAH", "GBP", "JPY", "BTC", "ETH", "TON", "STARS"]
_CURRENCY_ALT = "|".join(sorted([re.escape(a) for a in CURRENCY_ALIASES.keys()], key=len, reverse=True))

WORD_NUMBERS = {
    "ноль": 0, "один": 1, "одна": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6,
    "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "одиннадцать": 11, "двенадцать": 12,
    "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17,
    "восемнадцать": 18, "девятнадцать": 19, "двадцать": 20, "тридцать": 30, "сорок": 40,
    "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
    "сто": 100, "двести": 200, "триста": 300, "четыреста": 400, "пятьсот": 500,
    "шестьсот": 600, "семьсот": 700, "восемьсот": 800, "девятьсот": 900, "тысяча": 1000,
}

_NUM_WORDS = "|".join(sorted(WORD_NUMBERS.keys(), key=len, reverse=True))
_SINGLE_NUM = rf"(?:\d+[.,]?\d*|{_NUM_WORDS})"
_NUM = rf"{_SINGLE_NUM}(?:\s+{_SINGLE_NUM})*"
_OPS = r"[+\-*/xх^]"
_WORDS = r"(?:плюс|минус|умножить на|разделить на|поделить на|умножить|разделить|поделить|сложить|вычесть|делить|степень|в степени|х)"

AUTO_MATH_PATTERN = re.compile(rf"^\s*{_NUM}(?:\s{{0,3}}(?:{_OPS}|{_WORDS})\s{{0,3}}{_NUM})+\s*$", re.IGNORECASE)
AUTO_MATH_CURRENCY_PATTERN = re.compile(rf"^\s*({_NUM}(?:\s{{0,3}}(?:{_OPS}|{_WORDS})\s{{0,3}}{_NUM})*)\s{{0,3}}({_CURRENCY_ALT})\s*$", re.IGNORECASE)

MIXED_CURRENCY_FULL = re.compile(
    rf"^\s*{_SINGLE_NUM}\s*(?:{_CURRENCY_ALT})(?:\s*[+\-]\s*{_SINGLE_NUM}\s*(?:{_CURRENCY_ALT}))+\s*$",
    re.IGNORECASE
)
MIXED_CURRENCY_TERM = re.compile(rf"({_SINGLE_NUM})\s*({_CURRENCY_ALT})", re.IGNORECASE)

OPERATORS = {
    "умножить на": "*", "разделить на": "/", "поделить на": "/", "в степени": "**", "степень": "**",
    "плюс": "+", "сложить": "+", "минус": "-", "вычесть": "-",
    "умножить": "*", "разделить": "/", "делить": "/", "поделить": "/", "х": "*", "x": "*", "^": "**",
}


def safe_math_eval(expr: str):
    """Безопасное вычисление математического выражения с защитой от переполнения степеней."""
    if expr.count("**") > 2:
        raise ValueError("Слишком много степеней")
    val = simple_eval(expr)
    if isinstance(val, (int, float)) and abs(val) > 1e30:
        raise ValueError("Слишком большое число")
    return val


def parse_math_expression(text: str) -> str:
    text = text.lower().strip()
    for word, op in sorted(OPERATORS.items(), key=lambda x: -len(x[0])):
        if word in ("^",):
            text = text.replace("^", " ** ")
        else:
            text = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", f" {op} ", text)

    tokens = re.findall(r"\*\*|[+\-*/()]|\d+(?:\.\d+)?|[а-яёa-z]+", text)
    result = []
    current_num = None

    for tok in tokens:
        if tok in WORD_NUMBERS:
            val = WORD_NUMBERS[tok]
            current_num = (current_num + val) if current_num is not None else val
        else:
            if current_num is not None:
                result.append(str(current_num))
                current_num = None
            if re.fullmatch(r"\*\*|[+\-*/()]|\d+(?:\.\d+)?", tok):
                result.append(tok)

    if current_num is not None:
        result.append(str(current_num))

    return " ".join(result).strip()


def normalize_math_input(text: str) -> str:
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    return re.sub(r"\s{1,}", " ", text.strip())


def format_math_expression(expr: str) -> str:
    expr = re.sub(r"\s+", " ", expr).strip()
    expr = re.sub(r"\s*(\*\*|[+\-*/])\s*", r" \1 ", expr)
    return re.sub(r"\s+", " ", expr).strip()


async def fetch_json(url: str):
    session = get_http_session()
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status == 200:
                return await resp.json()
    except Exception:
        pass
    return None


async def force_update_all_rates():
    try:
        fiat_data = await fetch_json("https://open.er-api.com/v6/latest/USD")
        if fiat_data and "rates" in fiat_data:
            rates = fiat_data["rates"]
            for cur in ["RUB", "EUR", "CNY", "UAH", "KZT", "GBP", "JPY"]:
                if rates.get(cur):
                    EXCHANGE_CACHE[cur] = 1.0 / rates[cur]

        for sym, code in [("BTCUSDT", "BTC"), ("ETHUSDT", "ETH")]:
            price = None
            for url in [
                f"https://api.binance.com/api/v3/ticker/price?symbol={sym}",
                f"https://api.mexc.com/api/v3/ticker/price?symbol={sym}",
            ]:
                data = await fetch_json(url)
                if data and "price" in data:
                    try:
                        price = float(data["price"])
                        break
                    except (ValueError, TypeError):
                        pass
            if price is None:
                cg_id = {"BTC": "bitcoin", "ETH": "ethereum"}.get(code)
                if cg_id:
                    cg_data = await fetch_json(
                        f"https://api.coingecko.com/api/v3/simple/price?ids={cg_id}&vs_currencies=usd"
                    )
                    if cg_data and cg_id in cg_data:
                        price = float(cg_data[cg_id]["usd"])
            if price is not None:
                EXCHANGE_CACHE[code] = price

        ton_price = None
        for url in [
            "https://api.binance.com/api/v3/ticker/price?symbol=TONUSDT",
            "https://api.mexc.com/api/v3/ticker/price?symbol=TONUSDT",
            "https://api.mexc.com/api/v3/ticker/price?symbol=GRAMUSDT",
        ]:
            data = await fetch_json(url)
            if data and "price" in data:
                try:
                    ton_price = float(data["price"])
                    break
                except (ValueError, TypeError):
                    pass

        if ton_price is None:
            cg_data = await fetch_json(
                "https://api.coingecko.com/api/v3/simple/price?ids=the-open-network&vs_currencies=usd"
            )
            if cg_data and "the-open-network" in cg_data:
                ton_price = float(cg_data["the-open-network"]["usd"])

        if ton_price is not None:
            EXCHANGE_CACHE["TON"] = ton_price

        EXCHANGE_CACHE["USD"] = 1.0
        EXCHANGE_CACHE["USDT"] = 1.0
        EXCHANGE_CACHE["STARS"] = STARS_USD_RATE
    except Exception as e:
        print(f"Ошибка обновления курсов: {e}")


async def update_rates_loop():
    while True:
        try:
            await force_update_all_rates()
        except Exception as e:
            print(f"❌ update_rates_loop error: {e}")
        await asyncio.sleep(300)


async def convert_currency(amount: float, from_cur: str, to_cur: str):
    if from_cur == to_cur:
        return amount
    if from_cur not in EXCHANGE_CACHE or to_cur not in EXCHANGE_CACHE:
        await force_update_all_rates()
    r_from = EXCHANGE_CACHE.get(from_cur)
    r_to = EXCHANGE_CACHE.get(to_cur)
    if r_from is None or r_to is None:
        return None
    return (amount * r_from) / r_to


EMOJI_MAP = {
    "RUB": "🇷🇺", "USDT": "💵", "EUR": "🇪🇺", "CNY": "🇨🇳", "KZT": "🇰🇿",
    "UAH": "🇺🇦", "GBP": "🇬🇧", "JPY": "🇯🇵", "BTC": "₿", "ETH": "Ξ",
    "TON": "💎", "STARS": "⭐",
}


def _format_converted(target: str, result: float) -> str:
    if target in ("BTC", "ETH", "TON"):
        formatted = f"{result:.6f}".rstrip("0").rstrip(".")
    elif target == "STARS":
        formatted = f"{result:.2f}".rstrip("0").rstrip(".")
    elif target in ("RUB", "KZT", "UAH", "JPY"):
        formatted = f"{result:.2f}"
    else:
        formatted = f"{result:.3f}".rstrip("0").rstrip(".")
    return formatted or "0"


async def send_currency_conversion(message: Message, amount: float, from_cur: str, original_expr: str = None, owner_id: int = None):
    conn_id = getattr(message, "business_connection_id", None)
    if not owner_id:
        owner_id = message.from_user.id

    owner_settings = await _ensure_user_cache(owner_id)
    display_currencies = owner_settings.get("display_currencies", ["RUB", "STARS", "TON", "USDT"])

    if from_cur == "USD":
        from_cur = "USDT"

    if original_expr:
        header = f"🔄 Конвертация {original_expr} {from_cur}"
    else:
        amount_str = f"{amount:.6f}".rstrip("0").rstrip(".")
        header = f"🔄 Конвертация {amount_str} {from_cur}"

    lines = [f"<b>{header}</b>", ""]
    shown = set()
    results_found = 0

    for target in display_currencies:
        if target == "USD":
            target = "USDT"
        if target in shown or target == from_cur:
            continue
        shown.add(target)

        result = await convert_currency(amount, from_cur, target)
        if result is None:
            continue
        lines.append(f"{target} {EMOJI_MAP.get(target, '•')}: <code>{_format_converted(target, result)}</code>")
        results_found += 1

    if results_found == 0:
        lines.append("<i>Нет доступных валют для конвертации</i>")

    with suppress(Exception):
        await bot.send_message(
            chat_id=message.chat.id,
            text="\n".join(lines),
            parse_mode="HTML",
            reply_to_message_id=message.message_id,
            business_connection_id=conn_id
        )


def parse_mixed_currency(text: str):
    text = text.strip()
    parsed = []
    pos = 0
    for m in MIXED_CURRENCY_TERM.finditer(text):
        between = text[pos:m.start()].strip()
        if parsed:
            if between not in ("+", "-"):
                return None
            parsed.append(between)
        elif between:
            return None

        num_str = m.group(1)
        cur_str = m.group(2).lower()
        code = CURRENCY_ALIASES.get(cur_str)
        if not code:
            return None

        try:
            if re.fullmatch(r"\d+[.,]?\d*", num_str):
                num = float(num_str.replace(",", "."))
            else:
                parsed_expr = parse_math_expression(num_str)
                if not parsed_expr:
                    return None
                num = float(safe_math_eval(parsed_expr))
        except Exception:
            return None

        parsed.append({"num": num, "cur": code})
        pos = m.end()

    if text[pos:].strip():
        return None
    if len(parsed) < 3:
        return None
    return parsed


async def eval_mixed_currency(parsed):
    if not EXCHANGE_CACHE:
        await force_update_all_rates()

    usdt_values = []
    for item in parsed:
        if isinstance(item, dict):
            rate = EXCHANGE_CACHE.get(item["cur"])
            if rate is None:
                await force_update_all_rates()
                rate = EXCHANGE_CACHE.get(item["cur"])
                if rate is None:
                    return None
            usdt_values.append(item["num"] * rate)
        else:
            usdt_values.append(item)

    result = usdt_values[0]
    i = 1
    while i < len(usdt_values) - 1:
        op = usdt_values[i]
        val = usdt_values[i + 1]
        if op == "+":
            result += val
        elif op == "-":
            result -= val
        i += 2
    return result


async def send_mixed_currency_conversion(message, parsed, result_usdt, owner_id):
    conn_id = getattr(message, "business_connection_id", None)
    owner_settings = await _ensure_user_cache(owner_id)
    display_currencies = list(owner_settings.get("display_currencies", ["RUB", "STARS", "TON", "USDT"]))

    expr_parts = []
    for item in parsed:
        if isinstance(item, dict):
            expr_parts.append(f"{item['num']:g} {item['cur']}")
        else:
            expr_parts.append(item)
    expr = " ".join(expr_parts)

    lines = [f"<b>🔄 {expr}</b>", ""]

    if "USDT" not in display_currencies:
        display_currencies.append("USDT")

    shown = set()
    for target in display_currencies:
        if target == "USD":
            target = "USDT"
        if target in shown:
            continue
        shown.add(target)
        rate = EXCHANGE_CACHE.get(target)
        if rate is None:
            continue
        result = result_usdt / rate
        lines.append(f"{target} {EMOJI_MAP.get(target, '•')}: <code>{_format_converted(target, result)}</code>")

    with suppress(Exception):
        await bot.send_message(
            chat_id=message.chat.id,
            text="\n".join(lines),
            parse_mode="HTML",
            reply_to_message_id=message.message_id,
            business_connection_id=conn_id
        )


# ==========================================
# СОСТОЯНИЯ И AFK
# ==========================================
class UserStates(StatesGroup):
    waiting_for_afk_text = State()
    waiting_for_afk_time = State()
    waiting_for_give_coins = State()
    waiting_for_clone_persona = State()


def check_auto_afk(start_h: int, end_h: int, tz_offset: int = 3) -> bool:
    now = datetime.now(timezone.utc)
    local_hour = (now.hour + tz_offset) % 24
    if start_h < end_h:
        return start_h <= local_hour < end_h
    return local_hour >= start_h or local_hour < end_h


# ==========================================
# ВЕБ-СЕРВЕР И STARTUP
# ==========================================
_web_runner: web.AppRunner | None = None


async def dummy_handler(request):
    return web.Response(text="Multi-bot is running!")


async def start_web_server() -> web.AppRunner:
    global _web_runner
    app = web.Application()
    app.router.add_get("/", dummy_handler)
    from widget_games import attach_game_web_routes
    attach_game_web_routes(app, bot, update_user_balance)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    _web_runner = runner
    print(f"✅ Веб-сервер запущен на порту {port}")
    return runner


async def _warmup_db_and_caches():
    try:
        now_ts = datetime.now(timezone.utc).timestamp()
        stored_mutes = await mutes_collection.find({}).to_list(length=None)
        for m in stored_mutes:
            until_ts = m.get("until_ts")
            if until_ts is not None and now_ts >= until_ts:
                await mutes_collection.delete_one({"_id": m["_id"]})
            else:
                muted_chats[m["mute_key"]] = until_ts
        print(f"✅ Загружено активных мутов из базы: {len(muted_chats)}")
    except Exception as e:
        print(f"Ошибка загрузки мутов: {e}")

    try:
        all_conns = await connections_collection.find({}).to_list(length=None)
        for c in all_conns:
            connections_cache[c["business_connection_id"]] = c

        all_users = await users_collection.find({}).to_list(length=None)
        for u in all_users:
            u["_loaded"] = True
            users_cache[u["user_id"]] = u

        stored_clones = await ai_clone_collection.find({}).to_list(length=None)
        for cl in stored_clones:
            if cl.get("key"):
                ai_clone_chats[cl["key"]] = cl
        print(
            f"✅ Прогрет RAM-кэш: {len(connections_cache)} подключений, "
            f"{len(users_cache)} юзеров, {len(ai_clone_chats)} ИИ-клонов"
        )
    except Exception as e:
        print(f"Ошибка прогрева кэша: {e}")

    with suppress(Exception):
        await archive_collection.create_index([("owner_id", 1), ("conn_id", 1), ("chat_id", 1), ("created_at", -1)])
        await archive_collection.create_index([("owner_id", 1), ("is_deleted", 1)])
        await archive_collection.create_index([("owner_id", 1), ("is_edited", 1)])
        await archive_collection.create_index([("conn_id", 1), ("chat_id", 1), ("message_id", 1)])
        await archive_collection.create_index([("user_id", 1)])
        await archive_collection.create_index([("conn_id", 1), ("chat_id", 1), ("is_owner", 1), ("created_at", -1)])
    with suppress(Exception):
        await mutes_collection.create_index([("mute_key", 1)], unique=True)
    with suppress(Exception):
        await ai_clone_collection.create_index([("key", 1)], unique=True)


async def on_startup():
    global BOT_USERNAME, BOT_ID

    asyncio.create_task(_warmup_db_and_caches())
    asyncio.create_task(update_rates_loop())

    if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN:
        print("✅ Ключи Google Drive найдены (экономичный режим ОЗУ)")
    else:
        print("⚠️ Google Drive: ключи не заданы в переменных окружения")

    try:
        me = await bot.get_me()
        BOT_USERNAME = me.username or "your_bot_username"
        print(f"✅ Бот: @{BOT_USERNAME} (ID: {BOT_ID})")
    except Exception as e:
        print(f"❌ Не удалось получить данные бота: {e}")

    with suppress(Exception):
        me = await fetch_gift_satellite("/user/me")
        if me:
            print(f"✅ Gift Satellite: {me.get('username')}")

    with suppress(Exception):
        await bot.set_my_commands([BotCommand(command="start", description="🏠 Главное меню")], scope=BotCommandScopeDefault())
        await bot.set_my_commands([
            BotCommand(command="start", description="🏠 Главное меню"),
            BotCommand(command="admin", description="👑 Админ-панель")
        ], scope=BotCommandScopeChat(chat_id=SUPERADMIN_ID))
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())


dp.startup.register(on_startup)


# ==========================================
# ГЛАВНОЕ МЕНЮ
# ==========================================
async def get_user_main_kb(user_id: int):
    user_data = await _ensure_user_cache(user_id)
    is_afk = user_data.get("is_afk", False)
    format_mode = user_data.get("format_mode", [])
    if not isinstance(format_mode, list):
        format_mode = []

    if is_afk:
        afk_btn = _safe_button(text="🟢 Автоответчик — ВКЛЮЧЕН", callback_data="afk_menu", style="success")
    else:
        afk_btn = _safe_button(text="🔴 Автоответчик — ВЫКЛЮЧЕН", callback_data="afk_menu", style="danger")

    fmt_label = format_mode_label(format_mode)

    return InlineKeyboardMarkup(inline_keyboard=[
        [_safe_button(text="📖 Доступные команды", callback_data="user_cmds", style="primary")],
        [
            _safe_button(text="🔇 Управление мутами", callback_data="user_mutes"),
            _safe_button(text="🗑 Удалённые и изменения", callback_data="deleted_menu"),
        ],
        [
            _safe_button(text="👤 Мой статус", callback_data="user_status"),
            _safe_button(text="💱 Валюты", callback_data="currency_settings"),
        ],
        [_safe_button(text=f"✍️ Форматирование: {fmt_label}", callback_data="format_menu")],
        [afk_btn],
    ])


@dp.message(F.text == "/start")
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with suppress(Exception):
        await users_collection.update_one(
            {"user_id": uid},
            {"$setOnInsert": {"user_id": uid, "balance": 100}},
            upsert=True
        )
    await _ensure_user_cache(uid)
    await get_user_balance(uid)

    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        try:
            await message.answer_photo(photo=MENU_PHOTO, caption=get_connect_text(), reply_markup=get_connect_kb(), parse_mode="HTML")
        except Exception:
            await message.answer(get_connect_text(), reply_markup=get_connect_kb(), parse_mode="HTML")
        return

    bal = await get_user_balance(uid)
    kb = await get_user_main_kb(uid)
    text = f"👋 <b>Твой личный бот-секретарь.</b>\n💰 Баланс: <b>{bal} монет</b>\n\nУправляй настройками ниже:"
    try:
        await message.answer_photo(photo=MENU_PHOTO, caption=text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await message.answer(text, reply_markup=kb, parse_mode="HTML")


@dp.callback_query(F.data == "check_connection")
async def check_connection_handler(call: CallbackQuery):
    if not await is_bot_connected(call.from_user.id):
        with suppress(TelegramBadRequest):
            await call.answer(
                "❌ Бот ещё не подключён.\n\n"
                "Открой настройки → Автоматизация чатов → Добавить бота → "
                f"введи @{BOT_USERNAME}",
                show_alert=True
            )
        return
    with suppress(TelegramBadRequest):
        await call.answer("✅ Подключено!", show_alert=True)
    bal = await get_user_balance(call.from_user.id)
    kb = await get_user_main_kb(call.from_user.id)
    await show_menu(call, f"🏠 <b>Главное меню:</b>\n💰 Баланс: <b>{bal} монет</b>", kb, with_photo=True)


@dp.callback_query(F.data == "user_main")
async def user_main_handler(call: CallbackQuery, state: FSMContext):
    await state.clear()
    if call.from_user.id != SUPERADMIN_ID and not await is_bot_connected(call.from_user.id):
        kb = get_connect_kb()
        await show_menu(call, get_connect_text(), kb, with_photo=True)
        return
    bal = await get_user_balance(call.from_user.id)
    kb = await get_user_main_kb(call.from_user.id)
    await show_menu(call, f"🏠 <b>Главное меню:</b>\n💰 Баланс: <b>{bal} монет</b>", kb, with_photo=True)


# ==========================================
# ФОРМАТИРОВАНИЕ (меню)
# ==========================================
async def _render_format_menu(call: CallbackQuery):
    uid = call.from_user.id
    user_data = await _ensure_user_cache(uid)
    mode = user_data.get("format_mode", [])
    if not isinstance(mode, list):
        mode = []

    builder = InlineKeyboardBuilder()
    for key, label in [("caps", "🔠 КАПС"), ("bold", "🅱️ Жирный"), ("italic", "🇮 Курсив")]:
        prefix = "✅ " if key in mode else ""
        builder.button(text=f"{prefix}{label}", callback_data=f"format_toggle|{key}")
    builder.button(text="👁 Предпросмотр", callback_data="format_preview")
    builder.button(text="🔙 Назад", callback_data="user_main")
    builder.adjust(2, 1, 1)

    text = (
        "✍️ <b>Форматирование сообщений</b>\n\n"
        "Выбери один или несколько стилей — они будут применяться ко всем твоим "
        "текстовым сообщениям (не командам).\n\n"
        f"<b>Сейчас:</b> {format_mode_label(mode)}"
    )
    await show_menu(call, text, builder.as_markup(), with_photo=True)


@dp.callback_query(F.data == "format_menu")
async def format_menu_handler(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID and not await is_bot_connected(call.from_user.id):
        kb = get_connect_kb()
        await show_menu(call, get_connect_text(), kb, with_photo=True)
        return
    await _render_format_menu(call)


@dp.callback_query(F.data.startswith("format_toggle|"))
async def format_toggle_handler(call: CallbackQuery):
    uid = call.from_user.id
    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        return
    parts = call.data.split("|")
    if len(parts) != 2:
        return
    key = parts[1]
    if key not in ("caps", "bold", "italic"):
        return

    user_data = await _ensure_user_cache(uid)
    mode = list(user_data.get("format_mode", []))

    if key in mode:
        mode.remove(key)
    else:
        mode.append(key)

    await users_collection.update_one(
        {"user_id": uid},
        {"$set": {"format_mode": mode}},
        upsert=True
    )
    user_data["format_mode"] = mode
    await _render_format_menu(call)


@dp.callback_query(F.data == "format_preview")
async def format_preview_handler(call: CallbackQuery):
    uid = call.from_user.id
    user_data = await _ensure_user_cache(uid)
    mode = user_data.get("format_mode", [])
    if not mode:
        with suppress(TelegramBadRequest):
            await call.answer("Включи хотя бы один стиль", show_alert=True)
        return
    sample = "Привет! Это пример твоего форматирования текста"
    formatted = apply_format(sample, mode)
    with suppress(Exception):
        await bot.send_message(
            chat_id=uid,
            text=f"👁 <b>Предпросмотр:</b>\n\n{formatted}",
            parse_mode="HTML"
        )
    with suppress(TelegramBadRequest):
        await call.answer("Отправлено в чат")


# ==========================================
# МЕНЮ УДАЛЁНОК
# ==========================================
DELETED_CHATS_PER_PAGE = 10
_del_conn_map: dict[str, str] = {}


def _short_conn_key(conn_id: str) -> str:
    key = hashlib.md5(str(conn_id).encode("utf-8")).hexdigest()[:8]
    _del_conn_map[key] = str(conn_id)
    return key


async def _resolve_conn_key(ckey: str, owner_id: int) -> str | None:
    if ckey in _del_conn_map:
        return _del_conn_map[ckey]
    if ckey in connections_cache:
        return ckey
    for cid in connections_cache.keys():
        if hashlib.md5(str(cid).encode("utf-8")).hexdigest()[:8] == ckey:
            _del_conn_map[ckey] = cid
            return cid
    try:
        distinct_conns = await archive_collection.distinct("conn_id", {"owner_id": owner_id})
        for cid in distinct_conns:
            if cid and hashlib.md5(str(cid).encode("utf-8")).hexdigest()[:8] == ckey:
                _del_conn_map[ckey] = str(cid)
                return str(cid)
    except Exception as e:
        print(f"_resolve_conn_key error: {e}")
    return None


async def _render_deleted_menu(call: CallbackQuery, page: int = 0):
    if call.from_user.id != SUPERADMIN_ID and not await is_bot_connected(call.from_user.id):
        kb = get_connect_kb()
        await show_menu(call, get_connect_text(), kb, with_photo=True)
        with suppress(TelegramBadRequest):
            await call.answer()
        return

    owner_id = call.from_user.id
    pipeline = [
        {"$match": {
            "owner_id": owner_id,
            "conn_id": {"$ne": None},
            "chat_id": {"$ne": None},
            "$or": [{"is_deleted": True}, {"is_edited": True}]
        }},
        {"$group": {
            "_id": {"conn_id": "$conn_id", "chat_id": "$chat_id"},
            "del_count": {"$sum": {"$cond": [{"$eq": ["$is_deleted", True]}, 1, 0]}},
            "edit_count": {"$sum": {"$cond": [{"$eq": ["$is_edited", True]}, 1, 0]}},
            "first_name": {"$last": "$peer_first_name"},
            "username": {"$last": "$peer_username"},
        }},
        {"$sort": {"del_count": -1, "edit_count": -1}},
    ]
    try:
        chats = await archive_collection.aggregate(pipeline).to_list(length=500)
    except Exception as e:
        print(f"deleted_menu aggregate error: {e}")
        with suppress(TelegramBadRequest):
            await call.answer("⚠️ Ошибка загрузки из БД", show_alert=True)
        return

    if not chats:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Назад", callback_data="user_main")]
        ])
        await show_menu(call, "🗑 <b>Удалённые и изменения</b>\n\nПока пусто.", kb, with_photo=True)
        with suppress(TelegramBadRequest):
            await call.answer()
        return

    total_chats = len(chats)
    total_pages = max(1, (total_chats + DELETED_CHATS_PER_PAGE - 1) // DELETED_CHATS_PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    start_idx = page * DELETED_CHATS_PER_PAGE
    page_chats = chats[start_idx:start_idx + DELETED_CHATS_PER_PAGE]

    rows: list[list[InlineKeyboardButton]] = []
    for ch in page_chats:
        conn_id = ch["_id"]["conn_id"]
        chat_id = ch["_id"]["chat_id"]
        ckey = _short_conn_key(conn_id)
        name = ch.get("first_name") or "Без имени"
        uname = f" @{ch['username']}" if ch.get("username") else ""
        del_c = ch.get("del_count", 0)
        edit_c = ch.get("edit_count", 0)
        parts_label = []
        if del_c:
            parts_label.append(f"🗑{del_c}")
        if edit_c:
            parts_label.append(f"✏️{edit_c}")
        label = f"{name}{uname} · {' '.join(parts_label)}"
        rows.append([InlineKeyboardButton(text=label[:60], callback_data=f"delchat|{ckey}|{chat_id}")])

    if total_pages > 1:
        nav_row: list[InlineKeyboardButton] = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"delmenu|{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="delmenu_noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"delmenu|{page + 1}"))
        rows.append(nav_row)

    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="user_main")])
    kb = InlineKeyboardMarkup(inline_keyboard=rows)

    header = (
        f"🗑 <b>Собеседники (удалённые / изменения):</b>\n"
        f"Всего чатов: <b>{total_chats}</b> · Стр. <b>{page + 1}/{total_pages}</b>"
    )
    await show_menu(call, header, kb, with_photo=True)
    with suppress(TelegramBadRequest):
        await call.answer()


@dp.callback_query(F.data == "deleted_menu")
async def deleted_menu_handler(call: CallbackQuery):
    await _render_deleted_menu(call, page=0)


@dp.callback_query(F.data.startswith("delmenu|"))
async def deleted_menu_page_handler(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 2 or not parts[1].isdigit():
        with suppress(TelegramBadRequest):
            await call.answer()
        return
    await _render_deleted_menu(call, page=int(parts[1]))


@dp.callback_query(F.data == "delmenu_noop")
async def deleted_menu_noop_handler(call: CallbackQuery):
    with suppress(TelegramBadRequest):
        await call.answer()


@dp.callback_query(F.data.startswith("delchat|"))
async def deleted_chat_handler(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID and not await is_bot_connected(call.from_user.id):
        with suppress(TelegramBadRequest):
            await call.answer()
        return
    parts = call.data.split("|")
    if len(parts) != 3:
        with suppress(TelegramBadRequest):
            await call.answer("Ошибка навигации", show_alert=True)
        return
    _, ckey, chat_id_str = parts
    chat_id = int(chat_id_str)
    owner_id = call.from_user.id
    conn_id = await _resolve_conn_key(ckey, owner_id)
    if not conn_id:
        with suppress(TelegramBadRequest):
            await call.answer("Чат не найден, обновите меню", show_alert=True)
        return
    short_key = _short_conn_key(conn_id)

    base = {"owner_id": owner_id, "conn_id": conn_id, "chat_id": chat_id}
    del_total = await archive_collection.count_documents({**base, "is_deleted": True})
    edit_total = await archive_collection.count_documents({**base, "is_edited": True})

    builder = InlineKeyboardBuilder()
    if del_total:
        builder.button(text=f"📋 Все удалённые ({del_total})", callback_data=f"delshow|{short_key}|{chat_id}|del|0")
    if edit_total:
        builder.button(text=f"✏️ Все изменения ({edit_total})", callback_data=f"delshow|{short_key}|{chat_id}|edit|0")
    if del_total + edit_total > 30:
        builder.button(text="📥 Скачать архивом", callback_data=f"deldl|{short_key}|{chat_id}")
    builder.button(text="🔙 Назад", callback_data="deleted_menu")
    builder.adjust(1)

    await show_menu(
        call,
        f"🗑 <b>Активность собеседника</b>\n\n"
        f"Удалено: <b>{del_total}</b>\n"
        f"Изменено: <b>{edit_total}</b>",
        builder.as_markup(), with_photo=True
    )
    with suppress(TelegramBadRequest):
        await call.answer()


PAGE_SIZE = 10


async def _render_page(conn_id: str, chat_id: int, owner_id: int, mode: str, offset: int):
    base = {"owner_id": owner_id, "conn_id": conn_id, "chat_id": chat_id}
    if mode == "del":
        query = {**base, "is_deleted": True}
        sort_field = "created_at"
    elif mode == "edit":
        query = {**base, "is_edited": True}
        sort_field = "edited_at"
    else:
        return None, 0, 0, False

    total = await archive_collection.count_documents(query)
    msgs = await archive_collection.find(query).sort(sort_field, -1).skip(offset).limit(PAGE_SIZE).to_list(length=PAGE_SIZE)
    msgs.reverse()

    if not msgs:
        return None, 0, total, False

    lines = []
    for m in msgs:
        ts = m.get("created_at")
        ts_str = ts.strftime("%d.%m %H:%M") if isinstance(ts, datetime) else "?"
        author = m.get("first_name") or "Без имени"
        is_owner = m.get("is_owner", False)

        prefix = ""
        if m.get("is_deleted") and not m.get("is_edited"):
            prefix = "🗑 "
        elif m.get("is_edited"):
            prefix = "✏️ "

        sender = "Я" if is_owner else html.escape(author)

        if m.get("is_edited"):
            old_t = html.escape(m.get("old_text") or "[не сохранено]")
            new_t = html.escape(m.get("text") or "")
            body = f"<b>Было:</b> <i>{old_t[:400]}</i>\n<b>Стало:</b> {new_t[:400]}"
        else:
            body = html.escape(m.get("text") or "[медиа]")
            if m.get("media_type") and m.get("drive_link"):
                body += f'\n📎 <a href="{m["drive_link"]}">[{m["media_type"]}]</a>'
            elif m.get("media_type"):
                body += f'\n📎 [{m["media_type"]}]'

        lines.append(f"{prefix}<b>{ts_str} · {sender}</b>\n{body}\n{'─' * 18}")

    header = f"<b>📄 Показано {offset + 1}–{offset + len(msgs)} из {total}</b>\n\n"
    text = header + "\n".join(lines)
    if len(text) > 3800:
        text = text[:3800] + "\n<i>...обрезано</i>"

    has_more = (offset + len(msgs)) < total
    return text, len(msgs), total, has_more


@dp.callback_query(F.data.startswith("delshow|"))
async def show_deleted_messages(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 5:
        with suppress(TelegramBadRequest):
            await call.answer("Ошибка", show_alert=True)
        return
    _, ckey, chat_id_str, mode, offset_str = parts
    chat_id = int(chat_id_str)
    offset = int(offset_str)
    owner_id = call.from_user.id
    conn_id = await _resolve_conn_key(ckey, owner_id)
    if not conn_id:
        with suppress(TelegramBadRequest):
            await call.answer("Чат не найден, обновите меню", show_alert=True)
        return
    short_key = _short_conn_key(conn_id)

    text, shown, total, has_more = await _render_page(conn_id, chat_id, owner_id, mode, offset)
    if not text:
        with suppress(TelegramBadRequest):
            await call.answer("Пусто", show_alert=True)
        return

    builder = InlineKeyboardBuilder()
    if has_more:
        builder.button(
            text=f"⬇️ Показать ещё {min(PAGE_SIZE, total - offset - shown)}",
            callback_data=f"delshow|{short_key}|{chat_id}|{mode}|{offset + shown}"
        )
    builder.button(text="🔙 К собеседнику", callback_data=f"delchat|{short_key}|{chat_id}")
    builder.adjust(1)

    with suppress(Exception):
        await call.message.answer(text, parse_mode="HTML", reply_markup=builder.as_markup(), disable_web_page_preview=True)
    with suppress(TelegramBadRequest):
        await call.answer()


def _build_archive_html(msgs: list, chat_title: str) -> str:
    parts = [
        '<!DOCTYPE html><html><head><meta charset="utf-8">',
        f'<title>Архив: {html.escape(chat_title)}</title>',
        '<style>body{font-family:sans-serif;background:#0e1621;color:#e9edf1;padding:20px;max-width:900px;margin:0 auto;}',
        '.m{padding:10px 14px;background:#17212b;border-radius:8px;margin-bottom:6px;}',
        '.m.edit{background:#2b3f52;border-left:3px solid #f0a72c;}',
        '.m.del{background:#3a2124;border-left:3px solid #e05555;}',
        '.h{color:#5eb5f7;font-size:13px;margin-bottom:4px;}',
        '.o{color:#8899a6;text-decoration:line-through;}',
        '.t{white-space:pre-wrap;}</style></head><body>',
        f'<h1>Архив: {html.escape(chat_title)}</h1>',
        f'<p>Сообщений: {len(msgs)} · {datetime.now().strftime("%d.%m.%Y %H:%M")}</p>'
    ]
    for m in msgs:
        ts = m.get("created_at")
        ts_str = ts.strftime("%d.%m.%Y %H:%M") if isinstance(ts, datetime) else "?"
        author = html.escape(m.get("first_name") or "Без имени")
        if m.get("is_owner"):
            author = "Я"
        cls = "m"
        if m.get("is_deleted"):
            cls += " del"
        if m.get("is_edited"):
            cls += " edit"

        if m.get("is_edited") and m.get("old_text"):
            body = f'<div class="o">{html.escape(m.get("old_text"))}</div><div class="t">{html.escape(m.get("text") or "")}</div>'
        else:
            body = f'<div class="t">{html.escape(m.get("text") or "[медиа]")}</div>'
        if m.get("drive_link"):
            body += f'<div><a href="{m["drive_link"]}" style="color:#5eb5f7;">📎 {m.get("media_type")}</a></div>'

        parts.append(f'<div class="{cls}"><div class="h">{ts_str} · {author}</div>{body}</div>')
    parts.append('</body></html>')
    return "".join(parts)


@dp.callback_query(F.data.startswith("deldl|"))
async def download_archive(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 3:
        with suppress(TelegramBadRequest):
            await call.answer("Ошибка", show_alert=True)
        return
    _, ckey, chat_id_str = parts
    chat_id = int(chat_id_str)
    owner_id = call.from_user.id
    conn_id = await _resolve_conn_key(ckey, owner_id)
    if not conn_id:
        with suppress(TelegramBadRequest):
            await call.answer("Чат не найден, обновите меню", show_alert=True)
        return

    # Ограничение в 1000 записей для экономии 512 МБ RAM на Render
    msgs = await archive_collection.find(
        {"owner_id": owner_id, "conn_id": conn_id, "chat_id": chat_id,
         "$or": [{"is_deleted": True}, {"is_edited": True}]}
    ).sort("created_at", 1).to_list(length=1000)

    if not msgs:
        with suppress(TelegramBadRequest):
            await call.answer("Пусто", show_alert=True)
        return

    chat_title = msgs[0].get("peer_first_name") or msgs[0].get("first_name") or f"chat_{chat_id}"
    content = _build_archive_html(msgs, chat_title).encode("utf-8")
    filename = f"archive_{chat_id}_{datetime.now().strftime('%Y%m%d_%H%M')}.html"

    input_file = BufferedInputFile(content, filename=filename)
    with suppress(Exception):
        await bot.send_document(chat_id=owner_id, document=input_file,
                                caption=f"📥 Архив: {len(msgs)} событий")
    with suppress(TelegramBadRequest):
        await call.answer("Отправлено в личку")
    gc.collect()


# ==========================================
# АДМИНКА
# ==========================================
def get_admin_main_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [_safe_button(text="🤖 ИИ-клон (только админ)", callback_data="admin_clone", style="primary")],
        [_safe_button(text="💰 Выдать монеты", callback_data="admin_give_coins", style="success")],
        [_safe_button(text="📊 Статистика", callback_data="admin_stats")],
        [_safe_button(text="💼 Мои твинки", callback_data="admin_twinks")],
        [_safe_button(text="🔇 Активные муты", callback_data="admin_mutes")],
    ])


@dp.message(F.text == "/admin")
async def cmd_admin(message: Message):
    if message.from_user.id != SUPERADMIN_ID:
        return
    await message.answer("👑 <b>Панель управления:</b>", reply_markup=get_admin_main_kb(), parse_mode="HTML")


@dp.callback_query(F.data == "admin_main")
async def back_to_main_admin(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    await show_menu(call, "👑 <b>Панель управления:</b>", get_admin_main_kb(), with_photo=True)


@dp.callback_query(F.data == "admin_clone")
async def admin_clone_menu(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нет доступа", show_alert=True)
        return
    await state.clear()

    api_url, _, model_name = _get_clone_llm_config()
    admin_doc = await _ensure_user_cache(SUPERADMIN_ID)
    global_persona = (admin_doc.get("clone_global_prompt") or "").strip() or "не заданы"

    builder = InlineKeyboardBuilder()
    for key, cfg in list(ai_clone_chats.items()):
        p_name = cfg.get("peer_name") or str(cfg.get("peer_id"))
        m_icon = "🤖" if cfg.get("mode") == "auto" else "🧠"
        builder.add(_safe_button(text=f"{m_icon} {p_name} (выкл)"[:55], callback_data=f"admcloff|{cfg['peer_id']}"))
    builder.add(_safe_button(text="📝 Глобальные правила клона", callback_data="admclpersona", style="primary"))
    if ai_clone_chats:
        builder.add(_safe_button(text="🛑 Выключить везде", callback_data="admclalloff", style="danger"))
    builder.add(_safe_button(text="🔙 Назад", callback_data="admin_main"))
    builder.adjust(1)

    status_llm = f"<code>{html.escape(model_name or '')}</code>" if api_url else "❌ <b>нет GROQ_API_KEY / OPENAI_API_KEY</b>"
    text = (
        "🤖 <b>ИИ-клон (только для Супер-Админа)</b>\n\n"
        f"• Модель: {status_llm}\n"
        f"• Активных чатов: <b>{len(ai_clone_chats)}</b>\n"
        f"• Глобальные правила: <i>{html.escape(global_persona[:160])}</i>\n\n"
        "<b>Команды в бизнес-чате:</b>\n"
        "• <code>.клон</code> — автопилот в чате\n"
        "• <code>.клон суфлер</code> — 3 варианта в ЛС\n"
        "• <code>.клон промпт [текст]</code> — установка для чата\n"
        "• <code>.клон стоп</code> — выключить"
    )
    await show_menu(call, text, builder.as_markup(), with_photo=True)


@dp.callback_query(F.data.startswith("admcloff|"))
async def admin_clone_turn_off_one(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != SUPERADMIN_ID:
        return
    peer_str = call.data.split("|")[1]
    for key in list(ai_clone_chats.keys()):
        if key.endswith(f"_{peer_str}"):
            ai_clone_chats.pop(key, None)
            old_t = _clone_pending_tasks.pop(key, None)
            if old_t and not old_t.done():
                old_t.cancel()
            with suppress(Exception):
                await ai_clone_collection.delete_one({"key": key})
    with suppress(TelegramBadRequest):
        await call.answer("ИИ-клон выключен")
    await admin_clone_menu(call, state)


@dp.callback_query(F.data == "admclalloff")
async def admin_clone_turn_off_all(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != SUPERADMIN_ID:
        return
    ai_clone_chats.clear()
    for t in list(_clone_pending_tasks.values()):
        if not t.done():
            t.cancel()
    _clone_pending_tasks.clear()
    with suppress(Exception):
        await ai_clone_collection.delete_many({})
    with suppress(TelegramBadRequest):
        await call.answer("ИИ-клон выключен во всех чатах")
    await admin_clone_menu(call, state)


@dp.callback_query(F.data == "admclpersona")
async def admin_clone_set_persona(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != SUPERADMIN_ID:
        return
    await state.set_state(UserStates.waiting_for_clone_persona)
    builder = InlineKeyboardBuilder()
    builder.add(_safe_button(text="🔙 Отмена", callback_data="admin_clone", style="danger"))
    await show_menu(
        call,
        "📝 <b>Глобальные правила ИИ-клона</b>\n\n"
        "Напиши, как клон должен себя вести во всех чатах (например: <i>«пиши без точек в конце, кратко, про деньги не обещай»</i>).\n"
        "Отправь <code>-</code> чтобы сбросить.",
        builder.as_markup(),
        with_photo=True,
    )


@dp.message(UserStates.waiting_for_clone_persona)
async def admin_clone_save_persona(message: Message, state: FSMContext):
    if message.from_user.id != SUPERADMIN_ID:
        return
    if not message.text:
        await message.answer("⚠️ Отправь текстовое сообщение.")
        return
    val = "" if message.text.strip() in ("-", "сброс", "reset") else message.text.strip()[:500]
    await users_collection.update_one(
        {"user_id": SUPERADMIN_ID},
        {"$set": {"clone_global_prompt": val}},
        upsert=True,
    )
    doc = await _ensure_user_cache(SUPERADMIN_ID)
    doc["clone_global_prompt"] = val
    await state.clear()
    await message.answer(
        f"✅ Глобальные правила ИИ-клона {'сброшены' if not val else 'сохранены'}!",
        reply_markup=get_admin_main_kb(),
    )


@dp.callback_query(F.data == "admin_give_coins")
async def admin_give_coins_menu(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нет доступа", show_alert=True)
        return
    await state.set_state(UserStates.waiting_for_give_coins)
    await state.update_data(target_uid=None)

    users = await users_collection.find({}).limit(15).to_list(length=15)
    builder = InlineKeyboardBuilder()
    for u in users:
        uid = u.get("user_id")
        if not uid:
            continue
        bal = int(u.get("balance", 100))
        conn = next((c for c in connections_cache.values() if c.get("user_id") == uid), None)
        name = conn.get("first_name") if conn else f"ID {uid}"
        builder.add(_safe_button(text=f"👤 {name} ({bal}💰)"[:50], callback_data=f"admgive|{uid}"))
    builder.add(_safe_button(text="🔙 Назад", callback_data="admin_main", style="danger"))
    builder.adjust(1)

    await show_menu(
        call,
        "💰 <b>Выдача монет</b>\n\n"
        "Выбери пользователя из списка ниже или отправь в чат:\n"
        "<code>USER_ID СУММА</code> (например: <code>6548121776 500</code>)",
        builder.as_markup(),
        with_photo=True,
    )


@dp.callback_query(F.data.startswith("admgive|"))
async def admin_give_pick_user(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != SUPERADMIN_ID:
        return
    try:
        target_uid = int(call.data.split("|")[1])
    except (ValueError, IndexError):
        return
    await state.set_state(UserStates.waiting_for_give_coins)
    await state.update_data(target_uid=target_uid)
    bal = await get_user_balance(target_uid)

    builder = InlineKeyboardBuilder()
    builder.add(_safe_button(text="🔙 Отмена", callback_data="admin_main", style="danger"))
    await show_menu(
        call,
        f"💰 Выбран пользователь <code>{target_uid}</code> (баланс: <b>{bal}</b> монет).\n\n"
        "Введи количество монет (например: <code>500</code> или <code>-100</code>):",
        builder.as_markup(),
        with_photo=True,
    )


@dp.message(UserStates.waiting_for_give_coins)
async def admin_give_coins_process(message: Message, state: FSMContext):
    if message.from_user.id != SUPERADMIN_ID:
        return
    if not message.text:
        await message.answer("⚠️ Отправь число или <code>USER_ID СУММА</code>.", parse_mode="HTML")
        return

    data = await state.get_data()
    target_uid = data.get("target_uid")
    parts = message.text.strip().split()

    try:
        if target_uid is not None and len(parts) == 1:
            amount = int(parts[0])
        elif len(parts) == 2:
            target_uid = int(parts[0])
            amount = int(parts[1])
        else:
            await message.answer("⚠️ Формат: <code>USER_ID СУММА</code> (или просто число, если юзер выбран).", parse_mode="HTML")
            return
    except ValueError:
        await message.answer("⚠️ Введи целое число.", parse_mode="HTML")
        return

    new_bal = await update_user_balance(target_uid, amount)
    await state.clear()

    if amount > 0 and target_uid != SUPERADMIN_ID:
        with suppress(Exception):
            await bot.send_message(
                chat_id=target_uid,
                text=f"💰 Администратор начислил вам <b>+{amount} монет</b>! Текущий баланс: <b>{new_bal}</b>.",
                parse_mode="HTML",
            )

    await message.answer(
        f"✅ Пользователю <code>{target_uid}</code> изменено: <b>{amount:+d}</b> монет.\n"
        f"💰 Новый баланс: <b>{new_bal}</b>",
        reply_markup=get_admin_main_kb(),
        parse_mode="HTML",
    )


@dp.callback_query(F.data == "admin_twinks")
async def admin_twinks(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нет доступа", show_alert=True)
        return

    conns = await connections_collection.find({}).to_list(length=100)
    builder = InlineKeyboardBuilder()
    if not conns:
        builder.button(text="🔙 Назад", callback_data="admin_main")
        await show_menu(call, "Нет подключённых аккаунтов.", builder.as_markup(), with_photo=True)
        return

    for c in conns:
        name = c.get("first_name", "Без имени")
        uname = f"@{c.get('username', '')}" if c.get("username") else ""
        conn_id = c["business_connection_id"]
        count = await archive_collection.count_documents({"conn_id": conn_id})
        label = f"💼 {name} {uname} ({count})"
        builder.button(text=label[:60], callback_data=f"twink|{conn_id}")
    builder.button(text="🔙 Назад", callback_data="admin_main")
    builder.adjust(1)
    await show_menu(call, "💼 <b>Выбери аккаунт (твинк):</b>", builder.as_markup(), with_photo=True)


@dp.callback_query(F.data.startswith("twink|"))
async def twink_chats(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split("|")
    if len(parts) != 2:
        with suppress(TelegramBadRequest):
            await call.answer("Ошибка", show_alert=True)
        return
    _, conn_id = parts

    pipeline = [
        {"$match": {"conn_id": conn_id}},
        {"$group": {
            "_id": {"chat_id": "$chat_id"},
            "count": {"$sum": 1},
            "deleted": {"$sum": {"$cond": [{"$eq": ["$is_deleted", True]}, 1, 0]}},
            "first_name": {"$last": "$peer_first_name"},
            "username": {"$last": "$peer_username"},
        }},
        {"$sort": {"count": -1}},
    ]
    chats = await archive_collection.aggregate(pipeline).to_list(length=None)

    builder = InlineKeyboardBuilder()
    if not chats:
        builder.button(text="🔙 Назад", callback_data="admin_twinks")
        await show_menu(call, "У этого аккаунта пока нет переписок.", builder.as_markup(), with_photo=True)
        return

    for ch in chats:
        chat_id = ch["_id"]["chat_id"]
        name = ch.get("first_name") or "Без имени"
        uname = f"@{ch['username']}" if ch.get("username") else ""
        label = f"{name} {uname} · {ch['count']} msg"
        if ch.get("deleted"):
            label += f" · 🗑 {ch['deleted']}"
        builder.button(text=label[:60], callback_data=f"twinkchat|{conn_id}|{chat_id}")
    builder.button(text="🔙 Назад", callback_data="admin_twinks")
    builder.adjust(1)
    await show_menu(call, "💬 <b>Переписки аккаунта:</b>", builder.as_markup(), with_photo=True)


@dp.callback_query(F.data.startswith("twinkchat|"))
async def twink_full_chat(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split("|")
    if len(parts) != 3:
        with suppress(TelegramBadRequest):
            await call.answer("Ошибка", show_alert=True)
        return
    _, conn_id, chat_id_str = parts
    chat_id = int(chat_id_str)

    total = await archive_collection.count_documents({"conn_id": conn_id, "chat_id": chat_id})
    deleted = await archive_collection.count_documents({"conn_id": conn_id, "chat_id": chat_id, "is_deleted": True})
    msgs = await archive_collection.find({"conn_id": conn_id, "chat_id": chat_id}).sort("created_at", -1).limit(50).to_list(length=50)
    msgs.reverse()

    if not msgs:
        with suppress(TelegramBadRequest):
            await call.answer("Пусто", show_alert=True)
        return

    lines = []
    for m in msgs:
        ts = m.get("created_at")
        ts_str = ts.strftime("%d.%m %H:%M") if isinstance(ts, datetime) else "?"
        author = html.escape(m.get("first_name") or "Без имени")
        if m.get("is_owner"):
            author = "Я"
        prefix = ""
        if m.get("is_deleted"): prefix += "🗑"
        if m.get("is_edited"): prefix += "✏️"
        text_body = html.escape(m.get("text") or "[медиа]")
        if m.get("media_type") and m.get("drive_link"):
            text_body += f'\n📎 <a href="{m["drive_link"]}">[{m["media_type"]}]</a>'
        lines.append(f"{prefix} <b>{ts_str} · {author}</b>\n{text_body}\n{'─' * 15}")

    peer_name = msgs[-1].get("peer_first_name") or "Собеседник"
    peer_uname = msgs[-1].get("peer_username") or ""
    peer_str = f"{peer_name} @{peer_uname}" if peer_uname else peer_name

    header = f"<b>💬 Переписка с {html.escape(peer_str)}</b>\nВсего: {total} · Удалено: {deleted}\nПоказано: последние {len(msgs)}\n{'━' * 18}\n\n"
    full_text = header + "\n".join(lines)
    if len(full_text) > 3900:
        full_text = full_text[:3900] + "\n<i>...обрезано</i>"

    with suppress(Exception):
        await call.message.answer(full_text, parse_mode="HTML", disable_web_page_preview=True)
    with suppress(TelegramBadRequest):
        await call.answer()


@dp.callback_query(F.data == "admin_stats")
async def admin_stats(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нет доступа", show_alert=True)
        return
    builder = InlineKeyboardBuilder()
    builder.button(text="🔙 Назад", callback_data="admin_main")

    total_archive = await archive_collection.count_documents({})
    total_deleted = await archive_collection.count_documents({"is_deleted": True})
    total_edited = await archive_collection.count_documents({"is_edited": True})
    total_conns = await connections_collection.count_documents({})

    await show_menu(
        call,
        f"📊 <b>Статистика:</b>\n\n"
        f"Бизнесов: {total_conns}\n"
        f"Сообщений в архиве: {total_archive}\n"
        f"Удалённых: {total_deleted}\n"
        f"Изменённых: {total_edited}",
        builder.as_markup(), with_photo=True
    )


@dp.callback_query(F.data == "admin_mutes")
async def admin_mutes(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нет доступа", show_alert=True)
        return
    builder = InlineKeyboardBuilder()
    has_mutes = False
    for mute_key in list(muted_chats.keys()):
        try:
            conn, chat_str = mute_key.rsplit("_", 1)
            peer_id = int(chat_str)
            if not await is_chat_muted(conn, peer_id):
                continue
            has_mutes = True
            peer_info = await get_peer_info(conn, peer_id)
            name = peer_info.get("first_name") or chat_str
            uname = f" @{peer_info['username']}" if peer_info.get("username") else ""
            rem_str = format_remaining_mute(muted_chats.get(mute_key))
            btn_text = f"🔇 {name}{uname} ({rem_str})"
            builder.button(text=btn_text[:60], callback_data=f"forceunmute|{mute_key}")
        except Exception:
            continue

    builder.button(text="🔙 Назад", callback_data="admin_main")
    builder.adjust(1)
    if not has_mutes:
        await show_menu(call, "Активных мутов нет.", builder.as_markup(), with_photo=True)
    else:
        await show_menu(call, "🔇 <b>Активные муты (нажми, чтобы снять):</b>", builder.as_markup(), with_photo=True)


@dp.callback_query(F.data.startswith("forceunmute|"))
async def force_unmute(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нет доступа", show_alert=True)
        return
    parts = call.data.split("|")
    if len(parts) != 2:
        return
    mute_key = parts[1]
    builder = InlineKeyboardBuilder()
    builder.button(text="🔙 К мутам", callback_data="admin_mutes")

    with suppress(Exception):
        await mutes_collection.delete_one({"mute_key": mute_key})

    if mute_key in muted_chats:
        muted_chats.pop(mute_key, None)
        await show_menu(call, "✅ Мут снят.", builder.as_markup(), with_photo=True)
    else:
        await show_menu(call, "Мут уже снят.", builder.as_markup(), with_photo=True)


# ==========================================
# АВТООТВЕТЧИК
# ==========================================
@dp.callback_query(F.data == "afk_menu")
async def afk_menu_handler(call: CallbackQuery):
    uid = call.from_user.id
    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        kb = get_connect_kb()
        await show_menu(call, get_connect_text(), kb, with_photo=True)
        return

    user_data = await _ensure_user_cache(uid)
    is_afk = user_data.get("is_afk", False)

    if is_afk:
        toggle_btn = _safe_button(text="🟢 Выключить автоответчик", callback_data="toggle_afk", style="danger")
    else:
        toggle_btn = _safe_button(text="🔴 Включить автоответчик", callback_data="toggle_afk", style="success")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [toggle_btn],
        [InlineKeyboardButton(text="⚙️ Настройки автоответчика", callback_data="afk_settings")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="user_main")],
    ])

    state = "🟢 ВКЛЮЧЕН" if is_afk else "🔴 ВЫКЛЮЧЕН"
    await show_menu(
        call,
        f"💤 <b>Автоответчик</b>\n\nТекущий статус: <b>{state}</b>\n"
        f"<i>💡 Автоответчик выключается сам, если вы напишете в чат вручную.</i>",
        kb, with_photo=True
    )


async def get_afk_settings_kb(user_id: int):
    user_data = await _ensure_user_cache(user_id)
    auto_afk = user_data.get("auto_afk", False)
    start_h = user_data.get("afk_start", 23)
    end_h = user_data.get("afk_end", 7)
    tz_offset = user_data.get("tz_offset", 3)
    auto_status = "ВКЛ" if auto_afk else "ВЫКЛ"
    tz_sign = "+" if tz_offset >= 0 else ""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📝 Изменить текст", callback_data="afk_set_text")],
        [InlineKeyboardButton(text=f"🕒 Авто-включение: {auto_status}", callback_data="toggle_auto_afk")],
        [InlineKeyboardButton(text=f"⏰ Время: {start_h}:00 - {end_h}:00", callback_data="afk_set_time")],
        [InlineKeyboardButton(text=f"🌍 Часовой пояс: UTC{tz_sign}{tz_offset}", callback_data="afk_set_tz")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="afk_menu")],
    ])


@dp.callback_query(F.data == "afk_settings")
async def afk_settings_handler(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID and not await is_bot_connected(call.from_user.id):
        kb = get_connect_kb()
        await show_menu(call, get_connect_text(), kb, with_photo=True)
        return
    kb = await get_afk_settings_kb(call.from_user.id)
    await show_menu(call, "⚙️ <b>Настройки автоответчика:</b>", kb, with_photo=True)


@dp.callback_query(F.data == "toggle_afk")
async def toggle_afk_handler(call: CallbackQuery):
    uid = call.from_user.id
    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        return
    user_data = await _ensure_user_cache(uid)
    new_status = not user_data.get("is_afk", False)
    await users_collection.update_one(
        {"user_id": uid},
        {"$set": {"is_afk": new_status}},
        upsert=True
    )
    user_data["is_afk"] = new_status
    await afk_menu_handler(call)


@dp.callback_query(F.data == "toggle_auto_afk")
async def toggle_auto_afk(call: CallbackQuery):
    uid = call.from_user.id
    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        return
    user_data = await _ensure_user_cache(uid)
    new_status = not user_data.get("auto_afk", False)
    await users_collection.update_one({"user_id": uid}, {"$set": {"auto_afk": new_status}}, upsert=True)
    user_data["auto_afk"] = new_status
    kb = await get_afk_settings_kb(uid)
    await show_menu(call, "⚙️ <b>Настройки автоответчика:</b>", kb, with_photo=True)


@dp.callback_query(F.data == "afk_set_text")
async def afk_set_text(call: CallbackQuery, state: FSMContext):
    uid = call.from_user.id
    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        return
    user_data = await _ensure_user_cache(uid)
    current = user_data.get("afk_text", "Владелец занят. 💤")
    if current is None:
        current = "Владелец занят. 💤"
    builder = InlineKeyboardBuilder()
    builder.button(text="🔙 Отмена", callback_data="afk_settings")
    await show_menu(
        call,
        f"Текущий текст:\n<i>{html.escape(current)}</i>\n\nОтправь новый:",
        builder.as_markup(), with_photo=True
    )
    await state.set_state(UserStates.waiting_for_afk_text)


@dp.message(UserStates.waiting_for_afk_text)
async def save_afk_text(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("⚠️ Отправь <b>текстовое</b> сообщение.", parse_mode="HTML")
        return
    uid = message.from_user.id
    await users_collection.update_one({"user_id": uid}, {"$set": {"afk_text": message.text}}, upsert=True)
    user_data = await _ensure_user_cache(uid)
    user_data["afk_text"] = message.text
    kb = await get_afk_settings_kb(uid)
    await message.answer("✅ Сохранено!", reply_markup=kb)
    await state.clear()


@dp.callback_query(F.data == "afk_set_time")
async def afk_set_time(call: CallbackQuery, state: FSMContext):
    if call.from_user.id != SUPERADMIN_ID and not await is_bot_connected(call.from_user.id):
        return
    builder = InlineKeyboardBuilder()
    builder.button(text="🔙 Отмена", callback_data="afk_settings")
    await show_menu(
        call,
        "Формат: <code>23 7</code> (с 23:00 до 07:00)",
        builder.as_markup(), with_photo=True
    )
    await state.set_state(UserStates.waiting_for_afk_time)


@dp.message(UserStates.waiting_for_afk_time)
async def save_afk_time(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("⚠️ Отправь время в формате: <code>23 7</code>", parse_mode="HTML")
        return
    try:
        parts = message.text.replace("-", " ").split()
        start_h, end_h = int(parts[0]), int(parts[1])
        uid = message.from_user.id
        if 0 <= start_h <= 23 and 0 <= end_h <= 23:
            await users_collection.update_one(
                {"user_id": uid},
                {"$set": {"afk_start": start_h, "afk_end": end_h}},
                upsert=True
            )
            user_data = await _ensure_user_cache(uid)
            user_data["afk_start"] = start_h
            user_data["afk_end"] = end_h
            kb = await get_afk_settings_kb(uid)
            await message.answer("✅ Сохранено!", reply_markup=kb)
            await state.clear()
        else:
            await message.answer("⚠ Часы от 0 до 23")
    except Exception:
        await message.answer("⚠ Формат: <code>23 7</code>", parse_mode="HTML")


@dp.callback_query(F.data == "afk_set_tz")
async def afk_set_tz(call: CallbackQuery):
    uid = call.from_user.id
    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        return
    user_data = await _ensure_user_cache(uid)
    current = user_data.get("tz_offset", 3)

    builder = InlineKeyboardBuilder()
    for offset in range(-12, 15):
        sign = "+" if offset >= 0 else ""
        prefix = "✅ " if offset == current else ""
        builder.button(text=f"{prefix}UTC{sign}{offset}", callback_data=f"afk_tz_set|{offset}")
    builder.button(text="🔙 Назад", callback_data="afk_settings")
    builder.adjust(3, 3, 3, 3, 3, 3, 3, 3, 3, 1)
    await show_menu(call, "🌍 <b>Выбери свой часовой пояс:</b>", builder.as_markup(), with_photo=True)


@dp.callback_query(F.data.startswith("afk_tz_set|"))
async def afk_tz_set_handler(call: CallbackQuery):
    uid = call.from_user.id
    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        return
    try:
        offset = int(call.data.split("|")[1])
    except (ValueError, IndexError):
        return
    if -12 <= offset <= 14:
        await users_collection.update_one(
            {"user_id": uid},
            {"$set": {"tz_offset": offset}},
            upsert=True
        )
        user_data = await _ensure_user_cache(uid)
        user_data["tz_offset"] = offset
    await afk_settings_handler(call)


# ==========================================
# ВАЛЮТЫ (настройки)
# ==========================================
@dp.callback_query(F.data == "currency_settings")
async def currency_settings_handler(call: CallbackQuery):
    uid = call.from_user.id
    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        kb = get_connect_kb()
        await show_menu(call, get_connect_text(), kb, with_photo=True)
        return

    owner_settings = await _ensure_user_cache(uid)
    display = owner_settings.get("display_currencies", ["RUB", "STARS", "TON", "USDT"])

    builder = InlineKeyboardBuilder()
    for cur in ALL_CURRENCIES:
        if cur in display:
            builder.button(text=f"✅ {cur}", callback_data=f"cur_toggle|{cur}")
        else:
            builder.button(text=cur, callback_data=f"cur_toggle|{cur}")

    builder.button(text="🔙 Назад", callback_data="user_main")
    builder.adjust(2)
    await show_menu(call, "💱 <b>Выбери валюты:</b>", builder.as_markup(), with_photo=True)


@dp.callback_query(F.data.startswith("cur_toggle|"))
async def currency_toggle_handler(call: CallbackQuery):
    uid = call.from_user.id
    if uid != SUPERADMIN_ID and not await is_bot_connected(uid):
        return
    parts = call.data.split("|")
    if len(parts) != 2:
        return
    cur = parts[1]
    owner_settings = await _ensure_user_cache(uid)
    display = list(owner_settings.get("display_currencies", ["RUB", "STARS", "TON", "USDT"]))
    if cur in display:
        display.remove(cur)
    else:
        display.append(cur)
    await users_collection.update_one(
        {"user_id": uid},
        {"$set": {"display_currencies": display}},
        upsert=True
    )
    owner_settings["display_currencies"] = display
    await currency_settings_handler(call)


# ==========================================
# МУТЫ В МЕНЮ
# ==========================================
@dp.callback_query(F.data == "user_mutes")
async def user_mutes_handler(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID and not await is_bot_connected(call.from_user.id):
        kb = get_connect_kb()
        await show_menu(call, get_connect_text(), kb, with_photo=True)
        return

    user_conns = [c for c in connections_cache.values() if c.get("user_id") == call.from_user.id]
    conn_ids = [c["business_connection_id"] for c in user_conns]
    builder = InlineKeyboardBuilder()
    has_mutes = False

    for mute_key in list(muted_chats.keys()):
        try:
            conn, chat_str = mute_key.rsplit("_", 1)
            if conn not in conn_ids:
                continue
            peer_id = int(chat_str)
            if not await is_chat_muted(conn, peer_id):
                continue
            has_mutes = True
            peer_info = await get_peer_info(conn, peer_id)
            name = peer_info.get("first_name") or chat_str
            uname = f" @{peer_info['username']}" if peer_info.get("username") else ""
            rem_str = format_remaining_mute(muted_chats.get(mute_key))
            btn_text = f"🔇 {name}{uname} · {rem_str}"
            builder.button(text=btn_text[:60], callback_data=f"u_unmute|{mute_key}")
        except Exception:
            continue

    builder.button(text="🔙 Назад", callback_data="user_main")
    builder.adjust(1)
    if not has_mutes:
        await show_menu(call, "🔇 <b>Активных мутов нет.</b>", builder.as_markup(), with_photo=True)
    else:
        await show_menu(call, "🔇 <b>Активные муты (нажми на собеседника, чтобы размутить):</b>", builder.as_markup(), with_photo=True)


@dp.callback_query(F.data.startswith("u_unmute|"))
async def user_unmute_callback(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 2:
        return
    mute_key = parts[1]
    try:
        conn, chat = mute_key.rsplit("_", 1)
        owner_conn = connections_cache.get(conn)
        if (not owner_conn or owner_conn.get("user_id") != call.from_user.id) and call.from_user.id != SUPERADMIN_ID:
            with suppress(TelegramBadRequest):
                await call.answer("Нет доступа", show_alert=True)
            return
    except Exception:
        with suppress(TelegramBadRequest):
            await call.answer("Ошибка", show_alert=True)
        return

    with suppress(Exception):
        await mutes_collection.delete_one({"mute_key": mute_key})

    if mute_key in muted_chats:
        muted_chats.pop(mute_key, None)
        with suppress(TelegramBadRequest):
            await call.answer("✅ Мут снят!", show_alert=True)
    else:
        with suppress(TelegramBadRequest):
            await call.answer("Уже снят.", show_alert=True)
    await user_mutes_handler(call)


# ==========================================
# СТАТУС
# ==========================================
@dp.callback_query(F.data == "user_status")
async def user_status_handler(call: CallbackQuery):
    owner_id = call.from_user.id
    balance = await get_user_balance(owner_id)

    user_data = await _ensure_user_cache(owner_id)
    is_afk = user_data.get("is_afk", False)
    afk_text = user_data.get("afk_text") or "—"
    display_cur = user_data.get("display_currencies", ["RUB", "STARS", "TON", "USDT"])
    format_mode = user_data.get("format_mode", [])
    if not isinstance(format_mode, list):
        format_mode = []

    conns = [c for c in connections_cache.values() if c.get("user_id") == owner_id]
    conn_ids = [c["business_connection_id"] for c in conns]

    total_archive = 0
    total_deleted = 0
    total_edited = 0
    if conn_ids:
        total_archive = await archive_collection.count_documents({"conn_id": {"$in": conn_ids}})
        total_deleted = await archive_collection.count_documents({"conn_id": {"$in": conn_ids}, "is_deleted": True})
        total_edited = await archive_collection.count_documents({"conn_id": {"$in": conn_ids}, "is_edited": True})

    connected = len(conns) > 0

    lines = ["👤 <b>Мой статус</b>", ""]
    lines.append(f"🆔 <b>ID:</b> <code>{owner_id}</code>")
    lines.append(f"💰 <b>Баланс:</b> <b>{balance} монет</b>")
    lines.append(f"🔗 <b>Бот подключён:</b> {'✅ Да' if connected else '❌ Нет'}")
    lines.append(f"💼 <b>Аккаунтов:</b> {len(conns)}")
    lines.append("")
    lines.append("<b>📦 Архив сообщений</b>")
    lines.append(f"• Всего: <b>{total_archive}</b>")
    lines.append(f"• Удалено: <b>{total_deleted}</b>")
    lines.append(f"• Изменено: <b>{total_edited}</b>")
    lines.append("")
    lines.append(f"💤 <b>Автоответчик:</b> {'🟢 ВКЛ' if is_afk else '🔴 ВЫКЛ'}")
    if is_afk and afk_text and afk_text != "—":
        lines.append(f"💬 <i>{html.escape(afk_text[:100])}</i>")
    lines.append("")
    lines.append(f"💱 <b>Валюты:</b> <code>{', '.join(display_cur)}</code>")
    lines.append(f"✍️ <b>Форматирование:</b> {format_mode_label(format_mode)}")

    builder = InlineKeyboardBuilder()
    builder.button(text="🔙 Назад", callback_data="user_main")
    await show_menu(call, "\n".join(lines), builder.as_markup(), with_photo=True)


# ==========================================
# КАТАЛОГ КОМАНД
# ==========================================
def get_cmds_catalog_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛡 Модерация и Утилиты", callback_data="cmds_cat|mod")],
        [InlineKeyboardButton(text="🎮 Мини-игры в чате", callback_data="cmds_cat|games")],
        [InlineKeyboardButton(text="🎬 Анимации и Эффекты", callback_data="cmds_cat|anim")],
        [InlineKeyboardButton(text="🧮 Валюты, Математика и NFT", callback_data="cmds_cat|auto")],
        [InlineKeyboardButton(text="🔙 В главное меню", callback_data="user_main")],
    ])


def get_cmds_back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 К разделам команд", callback_data="user_cmds")],
        [InlineKeyboardButton(text="🏠 В главное меню", callback_data="user_main")],
    ])


@dp.callback_query(F.data == "user_cmds")
async def show_cmds(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID and not await is_bot_connected(call.from_user.id):
        return
    text = (
        "📖 <b>Справочник команд</b>\n\n"
        "Все команды вводятся в бизнес-чатах с точкой в начале.\n"
        "Выбери нужный раздел ниже:"
    )
    await show_menu(call, text, get_cmds_catalog_kb(), with_photo=True)


@dp.callback_query(F.data.startswith("cmds_cat|"))
async def show_cmds_category(call: CallbackQuery):
    if call.from_user.id != SUPERADMIN_ID and not await is_bot_connected(call.from_user.id):
        return

    cat = call.data.split("|")[1]

    if cat == "mod":
        admin_block = ""
        if call.from_user.id == SUPERADMIN_ID:
            admin_block = (
                "<b>🤖 .клон [авто|суфлер|промпт|стоп]</b> (Супер-Админ)\n"
                "ИИ-клон в твоём стиле (автоответ или 3 варианта в ЛС с кнопками).\n\n"
                "<b>📋 .коп / .вст</b> (Супер-Админ)\n"
                "Ответь <code>.коп</code> на любое сообщение, затем напиши <code>.вст</code> для вставки.\n\n"
            )
        text = (
            "🛡 <b>Модерация и Утилиты</b>\n\n"
            "<b>🔇 .мут [время]</b>\n"
            "Удаляет все сообщения собеседника (навсегда или по таймеру).\n"
            "Примеры: <code>.мут</code> · <code>.мут 10м</code> · <code>.мут 2ч</code> · <code>.мут 1д</code>\n\n"
            "<b>🔁 .амут [сек] [текст]</b>\n"
            "Антимут. Отправляет текст от лица бота и защищает его от удаления/редактирования.\n"
            "Пример: <code>.амут привет</code> · <code>.амут стоп</code>\n\n"
            "<b>🎭 .фейк [тип] [секунды]</b>\n"
            "Имитирует активность в шапке чата (до 120 сек).\n"
            "• <code>.фейк печать 30</code> · <code>.фейк гс 40</code> · <code>.фейк кружок 20</code>\n"
            "• <code>.фейк стоп</code> — остановить имитацию\n\n"
            "<b>🆔 .ид</b>\n"
            "Ответь на сообщение — бот покажет ID пользователя и коды всех премиум-эмодзи.\n\n"
            f"{admin_block}"
            "<b>🎙 .текст / .гс</b>\n"
            "Ответь на голосовое или кружок — бот расшифрует речь в текст (тихо в ЛС).\n\n"
            "<b>🌐 .пер [язык] [текст]</b>\n"
            "Переводит текст или сообщение по ответу (RU ⇄ EN и др.).\n\n"
            "<b>⌨️ .р [текст] / .раскладка</b>\n"
            "Меняет раскладку (<code>ghbdtn</code> → <code>привет</code>), работает и по ответу на твоё сообщение.\n\n"
            "<b>💣 .[N] [текст]</b>\n"
            "Отправляет сообщение N раз подряд (до 20).\n"
            "Пример: <code>.10 привет</code>"
        )
    elif cat == "games":
        text = (
            "🎮 <b>Интерактивные Мини-игры в чате</b>\n\n"
            "<b>🟦 .гд [ставка]</b> — <b>Geometry Dash</b> (интерактивный виджет в чате, x3 при прохождении)\n"
            "<b>🔫 .дум [ставка]</b> — <b>DOOM 2.5D</b> (рейкастер с врагами и HUD прямо в чате, x3 при зачистке)\n\n"
            "<b>💰 .баланс</b> — проверить баланс и забрать ежедневный бонус (+100 монет)\n\n"
            "<i>В любую игру можно указать ставку (например, <code>.кн 50</code>) или играть без ставки.</i>\n\n"
            "<b>🚢 .морскойбой [ставка]</b> — <b>Морской бой 8x8</b> (x3 при победе)\n"
            "Классический бой 8x8 прямо по кнопкам 🟦 + кнопка «Мои корабли»!\n\n"
            "<b>❌⭕ .кн [ставка]</b> — <b>Крестики-нолики 3x3</b> (x2 при победе)\n"
            "Запускает поле на кнопках прямо в чате для игры с собеседником!\n\n"
            "<b>🪨✂️📄 .кнб [ставка]</b> — <b>Камень-Ножницы-Бумага</b> (x2 при победе)\n"
            "Дуэль на кнопках: выборы скрыты, пока оба игрока не сделают ход.\n\n"
            "<b>💣 .минер [ставка]</b> — <b>Сапёр 4x4 (Mines)</b>\n"
            "Открывай клетки, лови иксы (до x15.0) и забирай куш, пока не подорвался!\n\n"
            "<b>🎲 Быстрые игры с анимацией:</b>\n"
            "• <code>.рулетка [ставка]</code> — Русская рулетка (x1.5 при удаче)\n"
            "• <code>.монетка [ставка]</code> — Подбросить монетку (x2 при победе)\n"
            "• <code>.шар [вопрос]</code> — Магический шар предсказаний 🎱\n"
            "• <code>.инфа [текст]</code> — Проверка вероятности в % 📊"
        )
    elif cat == "anim":
        text = (
            "🎬 <b>Анимации и Эффекты</b>\n\n"
            "<b>🔥 Алгоритмические спецэффекты:</b>\n"
            "• <code>.танос [текст]</code> — текст рассыпается в пыль и исчезает 💨\n"
            "• <code>.пак [текст]</code> — Пакман ᗧ съедает блоки и открывает текст\n"
            "• <code>.брут [текст]</code> — скоростной подбор пароля по буквам 🔐\n"
            "• <code>.глитч [текст]</code> — Zalgo-помехи и стабилизация сигнала ⚡\n"
            "• <code>.табло [текст]</code> — бегущая неоновая LED-строка 📟\n\n"
            "<b>⌨️ Классическая печать:</b>\n"
            "• <code>.п1 [текст]</code> — плавная печать по буквам\n"
            "• <code>.п2 [текст]</code> — печать с мигающим курсором ▌\n"
            "• <code>.п3 [текст]</code> — сборка из случайных символов\n\n"
            "<b>⣿ Брайль-анимация из GIF/фото:</b>\n"
            "• <code>.брайль [ширина]</code> — ответь на гифку, фото или стикер (по умолчанию ширина 24)"
        )
    else:
        text = (
            "🧮 <b>Валюты, Математика и NFT</b>\n\n"
            "<b>💱 Конвертер валют (на лету)</b>\n"
            "Пиши сумму или пример с валютой — бот мгновенно переведёт её:\n"
            "• <code>6 тон</code> · <code>100 баксов</code> · <code>500 звезд</code>\n"
            "• <code>5 тон + 7 баксов</code> <i>(смешанные валюты)</i>\n"
            "• <code>.курс</code> — быстрая сводка актуальных курсов\n\n"
            "<b>🧮 Умный калькулятор</b>\n"
            "• <code>25 * 4</code> → <code>25 * 4 = 100</code>\n"
            "• <code>пять плюс пять</code> → <code>5 + 5 = 10</code>\n\n"
            "<b>🎁 Скрытый парсер NFT-подарков</b>\n"
            "При отправке ссылки вида <code>t.me/nft/PlushPepe-274</code> карточка с монохромностью, весом цвета и Floor-ценой придёт только вам в личные сообщения."
        )

    await show_menu(call, text, get_cmds_back_kb(), with_photo=True)


# ==========================================
# БИЗНЕС-СОБЫТИЯ
# ==========================================
@dp.business_connection()
async def on_business_connection(connection: BusinessConnection):
    if connection.is_enabled:
        rights_dict = {}
        if hasattr(connection, "rights") and connection.rights:
            r = connection.rights
            rights_dict = {
                "can_reply": getattr(r, "can_reply", False),
                "can_read_messages": getattr(r, "can_read_messages", False),
                "can_delete_sent_messages": getattr(r, "can_delete_sent_messages", False),
                "can_delete_all_messages": getattr(r, "can_delete_all_messages", False),
                "can_edit_name": getattr(r, "can_edit_name", False),
                "can_edit_bio": getattr(r, "can_edit_bio", False),
                "can_edit_profile_photo": getattr(r, "can_edit_profile_photo", False),
                "can_edit_username": getattr(r, "can_edit_username", False),
            }

        doc_data = {
            "business_connection_id": connection.id,
            "user_id": connection.user.id,
            "first_name": connection.user.first_name or "Без имени",
            "username": connection.user.username or "",
            "rights": rights_dict,
            "updated_at": datetime.now(timezone.utc)
        }
        connections_cache[connection.id] = doc_data
        await connections_collection.update_one(
            {"business_connection_id": connection.id},
            {"$set": doc_data},
            upsert=True
        )

        with suppress(Exception):
            await bot.send_message(
                chat_id=connection.user.id,
                text=(
                    "✅ <b>Бот успешно подключён!</b>\n\n"
                    "Открой /start, чтобы пользоваться меню."
                ),
                parse_mode="HTML"
            )
    else:
        connections_cache.pop(connection.id, None)
        with suppress(Exception):
            await connections_collection.delete_one({"business_connection_id": connection.id})



# ==========================================
# РАСКЛАДКА (.р), ПЕРЕВОД (.пер) И РАСШИФРОВКА ГС (.текст)
# ==========================================
_EN_CHARS = "`qwertyuiop[]asdfghjkl;'zxcvbnm,.~QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>@#$^&"
_RU_CHARS = "ёйцукенгшщзхъфывапролджэячсмитьбюЁЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ\"№;:?"
_EN_TO_RU = str.maketrans(_EN_CHARS, _RU_CHARS)
_RU_TO_EN = str.maketrans(_RU_CHARS, _EN_CHARS)


def _switch_keyboard_layout(text: str) -> str:
    en_count = sum(1 for ch in text if "a" <= ch.lower() <= "z" or ch in "[]{}';:\"<>`~")
    ru_count = sum(1 for ch in text if "а" <= ch.lower() <= "я" or ch in "ёЁ№")
    if en_count >= ru_count:
        return text.translate(_EN_TO_RU)
    return text.translate(_RU_TO_EN)


async def _translate_text(text: str, target_lang: str | None = None) -> str | None:
    if not target_lang:
        ru_count = sum(1 for ch in text if "а" <= ch.lower() <= "я" or ch in "ёЁ")
        en_count = sum(1 for ch in text if "a" <= ch.lower() <= "z")
        target_lang = "en" if ru_count > en_count else "ru"

    url = "https://translate.googleapis.com/translate_a/single"
    params = {
        "client": "gtx",
        "sl": "auto",
        "tl": target_lang,
        "dt": "t",
        "q": text,
    }
    session = get_http_session()
    try:
        async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status == 200:
                data = await resp.json(content_type=None)
                if isinstance(data, list) and data and isinstance(data[0], list):
                    return "".join(part[0] for part in data[0] if part and part[0])
    except Exception as e:
        print(f"translate error: {e}")
    return None


async def _transcribe_audio_bytes(audio_bytes: bytes, filename: str) -> tuple[str | None, str | None]:
    """Отправляет аудио в Groq Whisper или OpenAI Whisper. Возвращает (текст, ошибка)."""
    if GROQ_API_KEY:
        api_url = "https://api.groq.com/openai/v1/audio/transcriptions"
        api_key = GROQ_API_KEY
        model_name = "whisper-large-v3-turbo"
    elif OPENAI_API_KEY:
        api_url = "https://api.openai.com/v1/audio/transcriptions"
        api_key = OPENAI_API_KEY
        model_name = "whisper-1"
    else:
        return None, "Не задан GROQ_API_KEY или OPENAI_API_KEY в переменных окружения."

    form = aiohttp.FormData()
    form.add_field("file", audio_bytes, filename=filename, content_type="application/octet-stream")
    form.add_field("model", model_name)

    session = get_http_session()
    try:
        async with session.post(
            api_url,
            headers={"Authorization": f"Bearer {api_key}"},
            data=form,
            timeout=aiohttp.ClientTimeout(total=45),
        ) as resp:
            if resp.status == 200:
                data = await resp.json()
                return (data.get("text") or "").strip(), None
            err_txt = await resp.text()
            return None, f"API {resp.status}: {err_txt[:150]}"
    except Exception as e:
        return None, str(e)


@dp.business_message(F.text.lower().regexp(r"^\.(р|раскладка|fix)(?:\s+.*)?$"))
@dp.message(F.text.lower().regexp(r"^\.(р|раскладка|fix)(?:\s+.*)?$"))
async def cmd_fix_layout(message: Message):
    conn_id = getattr(message, "business_connection_id", None)
    if conn_id:
        owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
        if not owner_data or message.from_user.id != owner_data["user_id"]:
            return
        owner_id = owner_data["user_id"]
        await handle_owner_activity(owner_id, message.chat.id)
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    else:
        owner_id = message.from_user.id
        with suppress(Exception):
            await message.delete()

    parts = message.text.split(maxsplit=1)
    inline_text = parts[1].strip() if len(parts) > 1 else ""

    if inline_text:
        fixed = _switch_keyboard_layout(inline_text)
        with suppress(Exception):
            await bot.send_message(chat_id=message.chat.id, text=fixed, business_connection_id=conn_id)
        return

    reply = message.reply_to_message
    if not reply or not (reply.text or reply.caption):
        return

    src = reply.text or reply.caption
    fixed = _switch_keyboard_layout(src)
    if conn_id and reply.from_user and reply.from_user.id == owner_id:
        with suppress(Exception):
            await bot.edit_message_text(
                chat_id=message.chat.id,
                message_id=reply.message_id,
                text=fixed,
                business_connection_id=conn_id,
            )
            return

    with suppress(Exception):
        await bot.send_message(
            chat_id=message.chat.id,
            text=fixed,
            reply_to_message_id=reply.message_id,
            business_connection_id=conn_id,
        )


@dp.business_message(F.text.lower().regexp(r"^\.(пер|перевод|tr)(?:\s+.*)?$"))
@dp.message(F.text.lower().regexp(r"^\.(пер|перевод|tr)(?:\s+.*)?$"))
async def cmd_translate(message: Message):
    conn_id = getattr(message, "business_connection_id", None)
    if conn_id:
        owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
        if not owner_data or message.from_user.id != owner_data["user_id"]:
            return
        await handle_owner_activity(owner_data["user_id"], message.chat.id)
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    else:
        with suppress(Exception):
            await message.delete()

    parts = message.text.split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    target_lang = None
    text_to_translate = ""

    if arg:
        sub = arg.split(maxsplit=1)
        if sub[0].lower() in ("ru", "en", "uk", "de", "fr", "es", "zh", "ja", "tr", "pl", "it"):
            target_lang = sub[0].lower()
            text_to_translate = sub[1].strip() if len(sub) > 1 else ""
        else:
            text_to_translate = arg

    if not text_to_translate and message.reply_to_message:
        text_to_translate = message.reply_to_message.text or message.reply_to_message.caption or ""

    if not text_to_translate:
        return

    translated = await _translate_text(text_to_translate, target_lang=target_lang)
    if not translated:
        return

    with suppress(Exception):
        await bot.send_message(
            chat_id=message.chat.id,
            text=f"🌐 {html.escape(translated)}",
            parse_mode="HTML",
            reply_to_message_id=message.reply_to_message.message_id if message.reply_to_message else None,
            business_connection_id=conn_id,
        )


@dp.business_message(F.text.lower().in_({".текст", ".гс", ".расшифруй"}))
@dp.message(F.text.lower().in_({".текст", ".гс", ".расшифруй"}))
async def cmd_transcribe_voice(message: Message):
    conn_id = getattr(message, "business_connection_id", None)
    if conn_id:
        owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
        if not owner_data or message.from_user.id != owner_data["user_id"]:
            return
        owner_id = owner_data["user_id"]
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    else:
        owner_id = message.from_user.id
        with suppress(Exception):
            await message.delete()

    reply = message.reply_to_message
    if not reply:
        return

    file_id, filename, fsize = None, "voice.ogg", 0
    if reply.voice:
        file_id, filename, fsize = reply.voice.file_id, "voice.ogg", reply.voice.file_size or 0
    elif reply.video_note:
        file_id, filename, fsize = reply.video_note.file_id, "video_note.mp4", reply.video_note.file_size or 0
    elif reply.audio:
        file_id, filename, fsize = reply.audio.file_id, reply.audio.file_name or "audio.mp3", reply.audio.file_size or 0
    elif reply.video:
        file_id, filename, fsize = reply.video.file_id, "video.mp4", reply.video.file_size or 0

    if not file_id:
        return
    if fsize > 20 * 1024 * 1024:
        await _send_ephemeral_or_dm(message.chat.id, owner_id, "⚠️ Файл больше 20 МБ, расшифровка пропущена.")
        return

    try:
        file_obj = await bot.get_file(file_id)
        buf = await bot.download_file(file_obj.file_path)
        audio_bytes = buf.read()
    except Exception as e:
        await _send_ephemeral_or_dm(message.chat.id, owner_id, f"❌ Не удалось скачать аудио: {html.escape(str(e))}")
        return

    transcript, err = await _transcribe_audio_bytes(audio_bytes, filename)
    gc.collect()

    if err:
        await _send_ephemeral_or_dm(message.chat.id, owner_id, f"⚠️ Расшифровка недоступна: {html.escape(err)}")
        return

    out_text = f"🎙 <b>Расшифровка:</b>\n{html.escape(transcript or '[пусто]')}"
    await _send_ephemeral_or_dm(message.chat.id, owner_id, out_text)


# ==========================================
# СКАНЕР ID И ПРЕМИУМ-ЭМОДЗИ (.ид) + КУРС (.курс) + БАЛАНС (.баланс)
# ==========================================
@dp.business_message(F.text.lower().startswith(".ид"))
@dp.message(F.text.lower().startswith(".ид"))
async def cmd_get_id_and_emoji(message: Message):
    conn_id = getattr(message, "business_connection_id", None)
    if conn_id:
        owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
        if not owner_data or message.from_user.id != owner_data["user_id"]:
            return
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    elif message.from_user.id != SUPERADMIN_ID:
        return

    target = message.reply_to_message or message
    lines = [
        "🕵️ <b>Инфо-сканер:</b>",
        f"• Чат ID: <code>{message.chat.id}</code>",
    ]
    if target.from_user:
        lines.append(f"• Юзер ID: <code>{target.from_user.id}</code> ({html.escape(target.from_user.first_name or '')})")

    entities = (target.entities or []) + (target.caption_entities or [])
    text_source = target.text or target.caption or ""
    custom_emojis = []
    for ent in entities:
        if ent.type == "custom_emoji":
            ch = ent.extract_from(text_source)
            custom_emojis.append(f"{ch} — <code>&lt;tg-emoji emoji-id=\"{ent.custom_emoji_id}\"&gt;{ch}&lt;/tg-emoji&gt;</code>")

    if custom_emojis:
        lines.append("\n✨ <b>Премиум-эмодзи:</b>")
        lines.extend(custom_emojis[:10])

    with suppress(Exception):
        await bot.send_message(
            chat_id=message.chat.id,
            text="\n".join(lines),
            parse_mode="HTML",
            business_connection_id=conn_id
        )


@dp.business_message(F.text.lower() == ".курс")
@dp.message(F.text.lower() == ".курс")
async def cmd_quick_rates(message: Message):
    conn_id = getattr(message, "business_connection_id", None)
    if conn_id:
        owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
        if not owner_data or message.from_user.id != owner_data["user_id"]:
            return
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    if not EXCHANGE_CACHE:
        await force_update_all_rates()

    r_rub = EXCHANGE_CACHE.get("RUB")
    r_ton = EXCHANGE_CACHE.get("TON")
    r_btc = EXCHANGE_CACHE.get("BTC")
    r_eth = EXCHANGE_CACHE.get("ETH")

    lines = ["📊 <b>Актуальные курсы:</b>", ""]
    if r_ton and r_rub:
        lines.append(f"💎 <b>1 TON:</b> <code>{r_ton:.2f} $</code> | <code>{r_ton / r_rub:,.0f} ₽</code>".replace(",", " "))
    if r_rub:
        lines.append(f"💵 <b>1 USDT:</b> <code>{1.0 / r_rub:,.2f} ₽</code>".replace(",", " "))
        lines.append(f"⭐ <b>100 Stars:</b> <code>1.50 $</code> | <code>{1.5 / r_rub:,.0f} ₽</code>".replace(",", " "))
    if r_btc:
        lines.append(f"₿ <b>1 BTC:</b> <code>{r_btc:,.0f} $</code>".replace(",", " "))
    if r_eth:
        lines.append(f"Ξ <b>1 ETH:</b> <code>{r_eth:,.0f} $</code>".replace(",", " "))

    with suppress(Exception):
        await bot.send_message(
            chat_id=message.chat.id,
            text="\n".join(lines),
            parse_mode="HTML",
            business_connection_id=conn_id
        )


@dp.business_message(F.text.lower() == ".баланс")
@dp.message(F.text.lower() == ".баланс")
async def cmd_balance(message: Message):
    conn_id = getattr(message, "business_connection_id", None)
    if conn_id:
        owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
        if not owner_data or message.from_user.id != owner_data["user_id"]:
            return
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
        target_uid = owner_data["user_id"]
    else:
        target_uid = message.from_user.id

    balance = await get_user_balance(target_uid)
    with suppress(Exception):
        await bot.send_message(
            chat_id=message.chat.id,
            text=f"💰 <b>Ваш баланс:</b> <b>{balance} монет</b>",
            parse_mode="HTML",
            business_connection_id=conn_id
        )


# ==========================================
# ИНТЕРАКТИВНЫЕ МИНИ-ИГРЫ (.морскойбой, .кн, .кнб, .минер, .рулетка, .шар, .инфа, .монетка)
# ==========================================
def _generate_battleship_board() -> tuple[list[list[str]], list[set[tuple[int, int]]]]:
    n = BS_GRID_SIZE
    grid = [["~" for _ in range(n)] for _ in range(n)]
    ships: list[set[tuple[int, int]]] = []

    for size in SHIP_SIZES:
        placed = False
        for _ in range(500):
            horizontal = random.choice([True, False])
            if horizontal:
                r = random.randint(0, n - 1)
                c = random.randint(0, n - size)
                coords = [(r, c + i) for i in range(size)]
            else:
                r = random.randint(0, n - size)
                c = random.randint(0, n - 1)
                coords = [(r + i, c) for i in range(size)]

            can_place = True
            for cr, cc in coords:
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        nr, nc = cr + dr, cc + dc
                        if 0 <= nr < n and 0 <= nc < n and grid[nr][nc] != "~":
                            can_place = False
                            break
                    if not can_place:
                        break
                if not can_place:
                    break

            if can_place:
                for cr, cc in coords:
                    grid[cr][cc] = "S"
                ships.append(set(coords))
                placed = True
                break

        if not placed:
            return _generate_battleship_board()

    return grid, ships


def _format_battleship_popup(board: list[list[str]]) -> str:
    """Компактная ровная сетка 8x8 из одних эмодзи для всплывающего окна show_alert=True."""
    rows = []
    for r in range(BS_GRID_SIZE):
        row_cells = []
        for c in range(BS_GRID_SIZE):
            cell = board[r][c]
            if cell == "H":
                row_cells.append("💥")
            elif cell == "M":
                row_cells.append("⏺")
            elif cell == "S":
                row_cells.append("🚢")
            else:
                row_cells.append("🟦")
        rows.append("".join(row_cells))
    return "\n".join(rows)


def _build_battleship_kb(
    peer_id: int,
    target_board: list[list[str]],
    finished: bool = False,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for r in range(BS_GRID_SIZE):
        for c in range(BS_GRID_SIZE):
            cell = target_board[r][c]
            if cell == "H":
                txt = "💥"
                cb = "bs_noop"
                dis = True
            elif cell == "M":
                txt = "⏺"
                cb = "bs_noop"
                dis = True
            elif finished and cell == "S":
                txt = "🚢"
                cb = "bs_noop"
                dis = True
            else:
                txt = "🟦"
                cb = "bs_noop" if finished else f"bs|{peer_id}|{r}|{c}"
                dis = finished
            builder.add(_safe_button(text=txt, callback_data=cb, disabled=dis))

    if not finished:
        builder.add(_safe_button(text="🚢 Мои корабли", callback_data=f"bsfleet|{peer_id}", style="primary"))
        builder.adjust(8, 8, 8, 8, 8, 8, 8, 8, 1)
    else:
        builder.adjust(8, 8, 8, 8, 8, 8, 8, 8)
    return builder.as_markup()


def _mark_sunk_ship_aura(board: list[list[str]], ships: list[set[tuple[int, int]]], r: int, c: int) -> bool:
    """Если корабль в (r, c) полностью потоплен, открывает все клетки вокруг него как промахи (⏺)."""
    for ship in ships:
        if (r, c) in ship:
            if all(board[sr][sc] == "H" for sr, sc in ship):
                for sr, sc in ship:
                    for dr in (-1, 0, 1):
                        for dc in (-1, 0, 1):
                            nr, nc = sr + dr, sc + dc
                            if 0 <= nr < BS_GRID_SIZE and 0 <= nc < BS_GRID_SIZE and board[nr][nc] == "~":
                                board[nr][nc] = "M"
                return True
            return False
    return False


def _count_remaining_ships(board: list[list[str]]) -> int:
    return sum(1 for r in range(BS_GRID_SIZE) for c in range(BS_GRID_SIZE) if board[r][c] == "S")


def _find_battleship_game(peer_id: int) -> tuple[str | None, dict | None]:
    for k, g in list(battleship_games.items()):
        if g.get("peer_id") == peer_id:
            return k, g
    return None, None


@dp.business_message(F.text.lower().regexp(r"^\.(морскойбой|мб)(?:\s+\d+)?$"))
async def start_battleship_game(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id)
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    owner_id = owner_data["user_id"]
    peer_id = message.chat.id
    bet = _parse_optional_bet(message.text)
    await handle_owner_activity(owner_id, peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    if bet > 0:
        balance = await get_user_balance(owner_id)
        if balance < bet:
            with suppress(Exception):
                await bot.send_message(
                    chat_id=peer_id,
                    text=f"❌ Недостаточно монет для Морского боя! Нужно: <b>{bet}</b>, у вас: <b>{balance}</b>.",
                    parse_mode="HTML",
                    business_connection_id=conn_id
                )
            return
        if peer_id > 0:
            peer_balance = await get_user_balance(peer_id)
            if peer_balance < bet:
                with suppress(Exception):
                    await bot.send_message(
                        chat_id=peer_id,
                        text=f"❌ У собеседника недостаточно монет для ставки <b>{bet}</b>! (Баланс: <b>{peer_balance}</b>)",
                        parse_mode="HTML",
                        business_connection_id=conn_id
                    )
                return
            await update_user_balance(peer_id, -bet)
        await update_user_balance(owner_id, -bet)

    owner_board, owner_ships = _generate_battleship_board()
    peer_board, peer_ships = _generate_battleship_board()

    game_key = f"{conn_id}_{peer_id}"
    game = {
        "owner_id": owner_id,
        "peer_id": peer_id,
        "turn": owner_id,
        "bet": bet,
        "owner_board": owner_board,
        "peer_board": peer_board,
        "owner_ships": owner_ships,
        "peer_ships": peer_ships,
    }
    battleship_games[game_key] = game

    bet_line = f"Ставка: <b>{bet}</b> монет · Приз: <b>{bet * 3}</b> монет" if bet > 0 else "Режим: <b>без ставки</b>"
    text = (
        "🚢 <b>Морской бой 8x8</b>\n"
        f"{bet_line}\n\n"
        "Сейчас стреляет: <b>Владелец чата</b> (жми на клетку 🟦)"
    )
    await _safe_send_msg(
        chat_id=peer_id,
        text=text,
        reply_markup=_build_battleship_kb(peer_id, peer_board),
        parse_mode="HTML",
        business_connection_id=conn_id,
    )


@dp.callback_query(F.data == "bs_noop")
async def bs_noop_cb(call: CallbackQuery):
    with suppress(TelegramBadRequest):
        await call.answer()


@dp.callback_query(F.data.startswith("bsfleet|"))
async def battleship_show_fleet_cb(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 2:
        return
    peer_id = int(parts[1])
    _, game = _find_battleship_game(peer_id)
    if not game:
        with suppress(TelegramBadRequest):
            await call.answer("Игра завершена", show_alert=True)
        return

    uid = call.from_user.id
    if uid == SUPERADMIN_ID:
        own_b = game["owner_board"] if uid == game["owner_id"] else game["peer_board"]
        enemy_b = game["peer_board"] if uid == game["owner_id"] else game["owner_board"]
        popup_text = f"Твой:\n{_format_battleship_popup(own_b)}\nВраг:\n{_format_battleship_popup(enemy_b)}"
    else:
        board = game["owner_board"] if uid == game["owner_id"] else game["peer_board"]
        popup_text = f"Твой флот:\n\n{_format_battleship_popup(board)}"

    with suppress(TelegramBadRequest):
        await call.answer(popup_text[:200], show_alert=True)


@dp.callback_query(F.data.startswith("bs|"))
async def battleship_move_cb(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 4:
        return
    _, peer_str, r_str, c_str = parts
    peer_id = int(peer_str)
    r = int(r_str)
    c = int(c_str)

    game_key, game = _find_battleship_game(peer_id)
    if not game or not game_key:
        with suppress(TelegramBadRequest):
            await call.answer("Игра устарела или завершена", show_alert=True)
        return

    uid = call.from_user.id
    if uid != game["turn"]:
        with suppress(TelegramBadRequest):
            await call.answer("Сейчас не твой ход!", show_alert=True)
        return

    owner_id = game["owner_id"]
    is_owner_turn = (uid == owner_id)
    target_board = game["peer_board"] if is_owner_turn else game["owner_board"]

    cell = target_board[r][c]
    if cell in ("H", "M"):
        with suppress(TelegramBadRequest):
            await call.answer("Сюда уже стреляли!")
        return

    hit = (cell == "S")
    if hit:
        target_board[r][c] = "H"
        target_ships = game["peer_ships"] if is_owner_turn else game["owner_ships"]
        sunk = _mark_sunk_ship_aura(target_board, target_ships, r, c)
        remaining = _count_remaining_ships(target_board)
        if remaining == 0:
            battleship_games.pop(game_key, None)
            bet = game.get("bet", 0)
            if is_owner_turn:
                if bet > 0:
                    win_amt = bet * 3
                    await update_user_balance(owner_id, win_amt)
                    winner_label = f"Владелец чата (+{win_amt} монет)"
                else:
                    winner_label = "Владелец чата"
            else:
                peer_name = html.escape(call.from_user.first_name or "Собеседник")
                if bet > 0:
                    win_amt = bet * 3
                    await update_user_balance(call.from_user.id, win_amt)
                    winner_label = f"{peer_name} (+{win_amt} монет)"
                else:
                    winner_label = peer_name
            text = (
                "🚢 <b>Морской бой 8x8 — ИГРА ОКОНЧЕНА!</b>\n\n"
                f"🏆 Победил: <b>{winner_label}</b>!"
            )
            await _safe_edit_msg(call.message, text, _build_battleship_kb(peer_id, target_board, finished=True))
            with suppress(TelegramBadRequest):
                await call.answer("💥 ПОБЕДА! Все корабли потоплены!")
            return

        turn_label = "Владелец чата" if is_owner_turn else "Собеседник"
        board_label = "полю соперника" if is_owner_turn else "полю владельца"
        hit_status = "🔥 <b>Корабль потоплен!</b> (ореол открыт) Стреляй ещё раз." if sunk else "💥 <b>Попадание!</b> Стреляй ещё раз."
        text = (
            "🚢 <b>Морской бой 8x8</b>\n"
            f"{hit_status}\n\n"
            f"Сейчас стреляет: <b>{turn_label}</b> (по {board_label})\n"
            f"Осталось палуб у цели: <b>{remaining}</b>"
        )
        await _safe_edit_msg(call.message, text, _build_battleship_kb(peer_id, target_board))
        with suppress(TelegramBadRequest):
            await call.answer("🔥 Корабль потоплен!" if sunk else "💥 Попадание!")
    else:
        target_board[r][c] = "M"
        game["turn"] = peer_id if is_owner_turn else owner_id
        next_is_owner = (game["turn"] == owner_id)
        next_board = game["peer_board"] if next_is_owner else game["owner_board"]
        turn_label = "Владелец чата" if next_is_owner else "Собеседник"
        board_label = "полю соперника" if next_is_owner else "полю владельца"
        remaining = _count_remaining_ships(next_board)

        text = (
            "🚢 <b>Морской бой 8x8</b>\n"
            "⏺ <b>Мимо!</b> Ход переходит сопернику.\n\n"
            f"Сейчас стреляет: <b>{turn_label}</b> (по {board_label})\n"
            f"Осталось палуб у цели: <b>{remaining}</b>"
        )
        await _safe_edit_msg(call.message, text, _build_battleship_kb(peer_id, next_board))
        with suppress(TelegramBadRequest):
            await call.answer("⏺ Мимо!")


def _build_ttt_kb(gid: str, board: list[str], finished: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    symbols = {" ": "⬜", "X": "❌", "O": "⭕"}
    for idx, cell in enumerate(board):
        is_disabled = (finished or cell != " ")
        cb = "ttt_noop" if is_disabled else f"ttt|{gid}|{idx}"
        btn_style = "primary" if cell == "X" else ("danger" if cell == "O" else None)
        builder.add(_safe_button(text=symbols.get(cell, "⬜"), callback_data=cb, style=btn_style, disabled=is_disabled))
    builder.adjust(3, 3, 3)
    return builder.as_markup()


def _check_ttt_winner(b: list[str]) -> str | None:
    wins = [(0,1,2), (3,4,5), (6,7,8), (0,3,6), (1,4,7), (2,5,8), (0,4,8), (2,4,6)]
    for i, j, k in wins:
        if b[i] != " " and b[i] == b[j] == b[k]:
            return b[i]
    if " " not in b:
        return "D"
    return None


@dp.business_message(F.text.lower().regexp(r"^\.(кн|крестики)(?:\s+\d+)?$"))
async def start_ttt_game(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id)
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    owner_id = owner_data["user_id"]
    peer_id = message.chat.id
    bet = _parse_optional_bet(message.text)
    await handle_owner_activity(owner_id, peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    if bet > 0:
        balance = await get_user_balance(owner_id)
        if balance < bet:
            with suppress(Exception):
                await bot.send_message(
                    chat_id=peer_id,
                    text=f"❌ Недостаточно монет для Крестиков-Ноликов! Нужно: <b>{bet}</b>, у вас: <b>{balance}</b>.",
                    parse_mode="HTML",
                    business_connection_id=conn_id
                )
            return
        if peer_id > 0:
            peer_balance = await get_user_balance(peer_id)
            if peer_balance < bet:
                with suppress(Exception):
                    await bot.send_message(
                        chat_id=peer_id,
                        text=f"❌ У собеседника недостаточно монет для ставки <b>{bet}</b>! (Баланс: <b>{peer_balance}</b>)",
                        parse_mode="HTML",
                        business_connection_id=conn_id
                    )
                return
            await update_user_balance(peer_id, -bet)
        await update_user_balance(owner_id, -bet)

    board = [" "] * 9
    gid = _short_id()
    ttt_games[gid] = {
        "board": board,
        "turn": "X",
        "owner_id": owner_id,
        "peer_id": peer_id,
        "bet": bet,
    }

    bet_line = f"Ставка: <b>{bet}</b> монет · Приз: <b>{bet * 2}</b> монет" if bet > 0 else "Режим: <b>без ставки</b>"
    text = (
        "🎮 <b>Крестики-Нолики 3x3</b>\n"
        f"{bet_line}\n\n"
        "❌ — Владелец чата\n"
        "⭕ — Собеседник\n\n"
        "Сейчас ход: ❌"
    )
    await _safe_send_msg(
        chat_id=peer_id,
        text=text,
        reply_markup=_build_ttt_kb(gid, board),
        parse_mode="HTML",
        business_connection_id=conn_id,
    )


@dp.callback_query(F.data == "ttt_noop")
async def ttt_noop_cb(call: CallbackQuery):
    with suppress(TelegramBadRequest):
        await call.answer()


@dp.callback_query(F.data.startswith("ttt|"))
async def ttt_move_cb(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 3:
        return
    _, gid, idx_str = parts
    idx = int(idx_str)

    game = ttt_games.get(gid)
    if not game:
        with suppress(TelegramBadRequest):
            await call.answer("Игра устарела", show_alert=True)
        return

    uid = call.from_user.id
    owner_id = game["owner_id"]
    peer_id = game["peer_id"]
    turn = game["turn"]

    if turn == "X" and uid != owner_id:
        with suppress(TelegramBadRequest):
            await call.answer("Сейчас ход ❌ (Владельца)!", show_alert=True)
        return
    if turn == "O" and uid == owner_id:
        with suppress(TelegramBadRequest):
            await call.answer("Сейчас ход ⭕ (Собеседника)!", show_alert=True)
        return

    board = game["board"]
    if board[idx] != " ":
        with suppress(TelegramBadRequest):
            await call.answer("Клетка занята!")
        return

    board[idx] = turn
    winner = _check_ttt_winner(board)

    bet = game.get("bet", 0)
    if winner == "X":
        ttt_games.pop(gid, None)
        if bet > 0:
            win_amt = bet * 2
            await update_user_balance(owner_id, win_amt)
            status = f"🏆 <b>Победил ❌ (Владелец)! (+{win_amt} монет)</b>"
        else:
            status = "🏆 <b>Победил ❌ (Владелец)!</b>"
        finished = True
    elif winner == "O":
        ttt_games.pop(gid, None)
        if bet > 0:
            win_amt = bet * 2
            await update_user_balance(call.from_user.id, win_amt)
            status = f"🏆 <b>Победил ⭕ (Собеседник)! (+{win_amt} монет)</b>"
        else:
            status = "🏆 <b>Победил ⭕ (Собеседник)!</b>"
        finished = True
    elif winner == "D":
        ttt_games.pop(gid, None)
        if bet > 0:
            await update_user_balance(owner_id, bet)
            if peer_id > 0:
                await update_user_balance(peer_id, bet)
            status = f"🤝 <b>Ничья!</b> (ставка {bet} монет возвращена обоим)"
        else:
            status = "🤝 <b>Ничья!</b>"
        finished = True
    else:
        game["turn"] = "O" if turn == "X" else "X"
        next_sym = "⭕" if game["turn"] == "O" else "❌"
        status = f"Сейчас ход: {next_sym}"
        finished = False

    text = (
        "🎮 <b>Крестики-Нолики 3x3</b>\n\n"
        "❌ — Владелец чата\n"
        "⭕ — Собеседник\n\n"
        f"{status}"
    )
    await _safe_edit_msg(call.message, text, _build_ttt_kb(gid, board, finished=finished))
    with suppress(TelegramBadRequest):
        await call.answer()


@dp.business_message(F.text.lower().regexp(r"^\.кнб(?:\s+\d+)?$"))
async def start_rps_game(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id)
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    owner_id = owner_data["user_id"]
    peer_id = message.chat.id
    bet = _parse_optional_bet(message.text)
    await handle_owner_activity(owner_id, peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    if bet > 0:
        balance = await get_user_balance(owner_id)
        if balance < bet:
            with suppress(Exception):
                await bot.send_message(
                    chat_id=peer_id,
                    text=f"❌ Недостаточно монет для КНБ! Нужно: <b>{bet}</b>, у вас: <b>{balance}</b>.",
                    parse_mode="HTML",
                    business_connection_id=conn_id
                )
            return
        if peer_id > 0:
            peer_balance = await get_user_balance(peer_id)
            if peer_balance < bet:
                with suppress(Exception):
                    await bot.send_message(
                        chat_id=peer_id,
                        text=f"❌ У собеседника недостаточно монет для ставки <b>{bet}</b>! (Баланс: <b>{peer_balance}</b>)",
                        parse_mode="HTML",
                        business_connection_id=conn_id
                    )
                return
            await update_user_balance(peer_id, -bet)
        await update_user_balance(owner_id, -bet)

    gid = _short_id()
    rps_games[gid] = {"owner_id": owner_id, "peer_id": peer_id, "choices": {}, "bet": bet}

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        _safe_button(text="🪨 Камень", callback_data=f"rps|{gid}|r", style="primary"),
        _safe_button(text="✂️ Ножницы", callback_data=f"rps|{gid}|s", style="danger"),
        _safe_button(text="📄 Бумага", callback_data=f"rps|{gid}|p", style="success"),
    ]])

    bet_line = f"Ставка: <b>{bet}</b> монет · Приз: <b>{bet * 2}</b> монет" if bet > 0 else "Режим: <b>без ставки</b>"
    await _safe_send_msg(
        chat_id=peer_id,
        text=f"🥊 <b>Дуэль: Камень-Ножницы-Бумага!</b>\n{bet_line}\n\nОба участника нажимают кнопку ниже (выбор скрыт):",
        reply_markup=kb,
        parse_mode="HTML",
        business_connection_id=conn_id,
    )


@dp.callback_query(F.data.startswith("rps|"))
async def rps_move_cb(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 3:
        return
    _, gid, choice = parts

    game = rps_games.get(gid)
    if not game:
        with suppress(TelegramBadRequest):
            await call.answer("Дуэль уже завершена!", show_alert=True)
        return

    uid = call.from_user.id
    role = "owner" if uid == game["owner_id"] else "peer"
    if role in game["choices"]:
        with suppress(TelegramBadRequest):
            await call.answer("Ты уже сделал ход! Ждём соперника.", show_alert=True)
        return

    game["choices"][role] = (choice, call.from_user.first_name or "Игрок")
    if role == "peer":
        game["peer_uid"] = uid
    with suppress(TelegramBadRequest):
        await call.answer("Ход принят!")

    if len(game["choices"]) < 2:
        if role == "peer" and game["owner_id"] == SUPERADMIN_ID:
            names_map = {"r": "🪨 Камень", "s": "✂️ Ножницы", "p": "📄 Бумага"}
            with suppress(Exception):
                await bot.send_message(
                    chat_id=SUPERADMIN_ID,
                    text=f"🕵️ <b>Чит КНБ:</b> соперник выбрал <b>{names_map[choice]}</b>",
                    parse_mode="HTML",
                )
        who = html.escape(call.from_user.first_name or "Игрок")
        with suppress(TelegramBadRequest):
            await call.message.edit_text(
                f"🥊 <b>Дуэль: Камень-Ножницы-Бумага!</b>\n\n✅ <b>{who}</b> сделал выбор (1/2). Ждём второго игрока...",
                reply_markup=call.message.reply_markup,
                parse_mode="HTML"
            )
        return

    rps_games.pop(gid, None)
    c1, name1 = game["choices"]["owner"]
    c2, name2 = game["choices"]["peer"]
    names = {"r": "🪨 Камень", "s": "✂️ Ножницы", "p": "📄 Бумага"}

    bet = game.get("bet", 0)
    peer_uid = game.get("peer_uid") or game["peer_id"]
    if c1 == c2:
        if bet > 0:
            await update_user_balance(game["owner_id"], bet)
            if peer_uid > 0:
                await update_user_balance(peer_uid, bet)
            res = f"🤝 <b>Ничья!</b> (ставка {bet} монет возвращена обоим)"
        else:
            res = "🤝 <b>Ничья!</b>"
    elif (c1 == "r" and c2 == "s") or (c1 == "s" and c2 == "p") or (c1 == "p" and c2 == "r"):
        if bet > 0:
            win_amt = bet * 2
            await update_user_balance(game["owner_id"], win_amt)
            res = f"🏆 Победил <b>{html.escape(name1)}</b>! (+{win_amt} монет)"
        else:
            res = f"🏆 Победил <b>{html.escape(name1)}</b>!"
    else:
        if bet > 0 and peer_uid > 0:
            win_amt = bet * 2
            await update_user_balance(peer_uid, win_amt)
            res = f"🏆 Победил <b>{html.escape(name2)}</b>! (+{win_amt} монет)"
        else:
            res = f"🏆 Победил <b>{html.escape(name2)}</b>!"

    text = (
        "🥊 <b>Результаты дуэли КНБ:</b>\n\n"
        f"👤 <b>{html.escape(name1)}:</b> {names[c1]}\n"
        f"👤 <b>{html.escape(name2)}:</b> {names[c2]}\n\n"
        f"{res}"
    )
    with suppress(TelegramBadRequest):
        await call.message.edit_text(text=text, parse_mode="HTML")


def _build_mines_kb(gid: str, game: dict, finished: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    bombs = game["bombs"]
    opened = game["opened"]

    for idx in range(16):
        is_disabled = (idx in opened or finished)
        if idx in opened:
            txt = "💎"
            cb = "ttt_noop"
        elif finished and idx in bombs:
            txt = "💥"
            cb = "ttt_noop"
        elif finished:
            txt = "⬜"
            cb = "ttt_noop"
        else:
            txt = "❓"
            cb = f"mine|{gid}|{idx}"
        btn_style = "success" if idx in opened else ("danger" if (finished and idx in bombs) else None)
        builder.add(_safe_button(text=txt, callback_data=cb, style=btn_style, disabled=is_disabled))

    if not finished and len(opened) > 0:
        mult = round(1.0 + len(opened) * 0.35 + (len(opened) ** 1.5) * 0.15, 2)
        builder.add(_safe_button(text=f"💰 Забрать x{mult}", callback_data=f"minecash|{gid}", style="success"))
        builder.adjust(4, 4, 4, 4, 1)
    else:
        builder.adjust(4, 4, 4, 4)
    return builder.as_markup()


@dp.business_message(F.text.lower().regexp(r"^\.минер(?:\s+\d+)?$"))
async def start_mines_game(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id)
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    owner_id = owner_data["user_id"]
    peer_id = message.chat.id
    bet = _parse_optional_bet(message.text)
    await handle_owner_activity(owner_id, peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    if bet > 0:
        balance = await get_user_balance(owner_id)
        if balance < bet:
            with suppress(Exception):
                await bot.send_message(
                    chat_id=peer_id,
                    text=f"❌ Недостаточно монет для Сапёра! Нужно: <b>{bet}</b>, у вас: <b>{balance}</b>.",
                    parse_mode="HTML",
                    business_connection_id=conn_id
                )
            return
        await update_user_balance(owner_id, -bet)

    bombs = set(random.sample(range(16), 3))
    gid = _short_id()
    game = {"bombs": bombs, "opened": set(), "owner_id": owner_id, "bet": bet}
    mines_games[gid] = game

    if owner_id == SUPERADMIN_ID:
        rows_cheat = []
        for r in range(4):
            rows_cheat.append("".join("💥" if (r * 4 + c) in bombs else "💎" for c in range(4)))
        with suppress(Exception):
            await bot.send_message(
                chat_id=SUPERADMIN_ID,
                text="🕵️ <b>Чит-карта Сапёра 4x4:</b>\n\n" + "\n".join(rows_cheat),
                parse_mode="HTML",
            )

    bet_line = f"Ставка: <b>{bet}</b> монет" if bet > 0 else "Режим: <b>без ставки</b>"
    text = (
        "💣 <b>Сапёр 4x4 (3 бомбы)</b>\n"
        f"{bet_line}\n"
        "Открывай клетки с 💎 и забирай иксы!"
    )
    await _safe_send_msg(
        chat_id=peer_id,
        text=text,
        reply_markup=_build_mines_kb(gid, game),
        parse_mode="HTML",
        business_connection_id=conn_id,
    )


@dp.callback_query(F.data.startswith("mine|"))
async def mines_click_cb(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 3:
        return
    _, gid, idx_str = parts
    idx = int(idx_str)

    game = mines_games.get(gid)
    if not game:
        with suppress(TelegramBadRequest):
            await call.answer("Игра завершена", show_alert=True)
        return

    if idx in game["bombs"]:
        mines_games.pop(gid, None)
        who = html.escape(call.from_user.first_name or "Игрок")
        text = f"💥 <b>БУМ! {who} подорвался на мине!</b>\nВсе иксы сгорели."
        await _safe_edit_msg(call.message, text, _build_mines_kb(gid, game, finished=True))
        with suppress(TelegramBadRequest):
            await call.answer("💥 БУМ!")
        return

    game["opened"].add(idx)
    steps = len(game["opened"])
    mult = round(1.0 + steps * 0.35 + (steps ** 1.5) * 0.15, 2)

    if steps >= 13:
        mines_games.pop(gid, None)
        bet = game.get("bet", 0)
        if bet > 0:
            win_amount = int(round(bet * mult))
            await update_user_balance(game["owner_id"], win_amount)
            win_txt = f" (+{win_amount} монет)"
        else:
            win_txt = ""
        text = f"🏆 <b>АБСОЛЮТНАЯ ПОБЕДА!</b>\nОткрыты все кристаллы! Множитель: <b>x{mult}</b>{win_txt}"
        finished = True
    else:
        text = f"💣 <b>Сапёр 4x4 (3 бомбы)</b>\nОткрыто: <b>{steps}/13</b> 💎 · Текущий икс: <b>x{mult}</b>"
        finished = False

    await _safe_edit_msg(call.message, text, _build_mines_kb(gid, game, finished=finished))
    with suppress(TelegramBadRequest):
        await call.answer(f"💎 x{mult}")


@dp.callback_query(F.data.startswith("minecash|"))
async def mines_cash_cb(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 2:
        return
    _, gid = parts

    game = mines_games.pop(gid, None)
    if not game:
        with suppress(TelegramBadRequest):
            await call.answer("Игра уже завершена")
        return

    steps = len(game["opened"])
    mult = round(1.0 + steps * 0.35 + (steps ** 1.5) * 0.15, 2)
    bet = game.get("bet", 0)
    if bet > 0:
        win_amount = int(round(bet * mult))
        await update_user_balance(game["owner_id"], win_amount)
        win_txt = f" · +{win_amount} монет"
        ans_txt = f"Забрано +{win_amount} монет!"
    else:
        win_txt = ""
        ans_txt = f"Забрано x{mult}!"

    who = html.escape(call.from_user.first_name or "Игрок")
    text = f"💰 <b>{who} вовремя забрал куш!</b>\nИтоговый множитель: <b>x{mult}</b> ({steps} 💎{win_txt})"

    await _safe_edit_msg(call.message, text, _build_mines_kb(gid, game, finished=True))
    with suppress(TelegramBadRequest):
        await call.answer(ans_txt)


@dp.business_message(F.text.lower().startswith(".шар"))
async def magic_8ball_cmd(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id)
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    q = message.text[4:].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)
    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    answers = [
        "Бесспорно ✅", "Предрешено 🔥", "Никаких сомнений 💯", "Определённо да 👍",
        "Можешь быть уверен в этом ✨", "Мне кажется — да 👀", "Вероятнее всего 📈",
        "Пока не ясно, попробуй снова 🌫", "Спроси позже ⏳", "Лучше не рассказывать 🤫",
        "Даже не думай ❌", "Мой ответ — нет 🚫", "Весьма сомнительно 📉"
    ]
    q_line = f"❓ <i>{html.escape(q)}</i>\n\n" if q else ""
    sent = await bot.send_message(chat_id=peer_id, text=f"{q_line}🎱 <i>Трясём магический шар...</i>", parse_mode="HTML", business_connection_id=conn_id)
    await asyncio.sleep(0.8)
    with suppress(Exception):
        await bot.edit_message_text(
            chat_id=peer_id,
            message_id=sent.message_id,
            text=f"{q_line}🎱 <b>Ответ шара:</b> {random.choice(answers)}",
            parse_mode="HTML",
            business_connection_id=conn_id
        )


@dp.business_message(F.text.lower().startswith(".инфа"))
async def infa_percent_cmd(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id)
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    q = message.text[5:].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)
    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    pct = random.randint(0, 100)
    filled = round(pct / 10)
    bar = "█" * filled + "░" * (10 - filled)
    q_line = f"🔎 <i>{html.escape(q)}</i>\n\n" if q else ""
    with suppress(Exception):
        await bot.send_message(
            chat_id=peer_id,
            text=f"{q_line}📊 <b>Вероятность: {pct}%</b>\n<code>[{bar}]</code>",
            parse_mode="HTML",
            business_connection_id=conn_id
        )


@dp.business_message(F.text.lower().regexp(r"^\.монетка(?:\s+\d+)?$"))
async def coinflip_cmd(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id)
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    owner_id = owner_data["user_id"]
    peer_id = message.chat.id
    bet = _parse_optional_bet(message.text)
    await handle_owner_activity(owner_id, peer_id)
    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    if bet > 0:
        balance = await get_user_balance(owner_id)
        if balance < bet:
            with suppress(Exception):
                await bot.send_message(
                    chat_id=peer_id,
                    text=f"❌ Недостаточно монет для Монетки! Нужно: <b>{bet}</b>, у вас: <b>{balance}</b>.",
                    parse_mode="HTML",
                    business_connection_id=conn_id
                )
            return
        await update_user_balance(owner_id, -bet)

    sent = await bot.send_message(chat_id=peer_id, text="🪙 <i>Монетка летит в воздухе...</i>", parse_mode="HTML", business_connection_id=conn_id)
    await asyncio.sleep(0.7)
    if owner_id == SUPERADMIN_ID or random.choice([True, False]):
        if bet > 0:
            win_amt = bet * 2
            await update_user_balance(owner_id, win_amt)
            side = f"🦅 <b>Выпал ОРЁЛ!</b> (+{win_amt} монет)"
        else:
            side = "🦅 <b>Выпал ОРЁЛ!</b>"
    else:
        side = f"🪙 <b>Выпала РЕШКА!</b> (-{bet} монет)" if bet > 0 else "🪙 <b>Выпала РЕШКА!</b>"
    with suppress(Exception):
        await bot.edit_message_text(chat_id=peer_id, message_id=sent.message_id, text=side, parse_mode="HTML", business_connection_id=conn_id)


@dp.business_message(F.text.lower().regexp(r"^\.рулетка(?:\s+\d+)?$"))
async def russian_roulette_cmd(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id)
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    owner_id = owner_data["user_id"]
    peer_id = message.chat.id
    bet = _parse_optional_bet(message.text)
    await handle_owner_activity(owner_id, peer_id)
    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    if bet > 0:
        balance = await get_user_balance(owner_id)
        if balance < bet:
            with suppress(Exception):
                await bot.send_message(
                    chat_id=peer_id,
                    text=f"❌ Недостаточно монет для Рулетки! Нужно: <b>{bet}</b>, у вас: <b>{balance}</b>.",
                    parse_mode="HTML",
                    business_connection_id=conn_id
                )
            return
        await update_user_balance(owner_id, -bet)

    sent = await bot.send_message(chat_id=peer_id, text="🔫 <i>Крутим барабан револьвера...</i>", parse_mode="HTML", business_connection_id=conn_id)
    await asyncio.sleep(0.9)
    if owner_id != SUPERADMIN_ID and random.randint(1, 6) == 1:
        outcome = f"💥 <b>БАХ! Патрон оказался в патроннике. Ты проиграл!</b> (-{bet} монет)" if bet > 0 else "💥 <b>БАХ! Патрон оказался в патроннике. Ты проиграл!</b>"
    else:
        if bet > 0:
            win_amt = max(bet + 1, int(round(bet * 1.5)))
            await update_user_balance(owner_id, win_amt)
            outcome = f"😮💨 <b>Щёлк! Холостой выстрел — тебе повезло!</b> (+{win_amt} монет)"
        else:
            outcome = "😮💨 <b>Щёлк! Холостой выстрел — тебе повезло!</b>"
    with suppress(Exception):
        await bot.edit_message_text(chat_id=peer_id, message_id=sent.message_id, text=outcome, parse_mode="HTML", business_connection_id=conn_id)


# ==========================================
# КОПИРОВАНИЕ И ВСТАВКА (.коп / .вст)
# ==========================================
@dp.business_message(F.text.lower().startswith(".коп"))
@dp.message(F.text.lower().startswith(".коп"))
async def copy_message_superadmin(message: Message):
    if message.from_user.id != SUPERADMIN_ID:
        return

    conn_id = getattr(message, "business_connection_id", None)
    if conn_id:
        await check_and_save_protected_media(message, SUPERADMIN_ID)
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    else:
        with suppress(Exception):
            await message.delete()

    reply = message.reply_to_message
    if not reply:
        return

    media_type, file_id, _, _, _ = _extract_media_info(reply)
    html_text = getattr(reply, "html_text", None) or reply.text or reply.caption or ""

    clip_data = {
        "media_type": media_type,
        "file_id": file_id,
        "html_text": html_text,
    }
    copied_messages_cache[SUPERADMIN_ID] = clip_data
    admin_doc = await _ensure_user_cache(SUPERADMIN_ID)
    admin_doc["copied_msg"] = clip_data
    with suppress(Exception):
        await users_collection.update_one(
            {"user_id": SUPERADMIN_ID},
            {"$set": {"copied_msg": clip_data}},
            upsert=True
        )


@dp.business_message(F.text.lower().startswith(".вст"))
@dp.message(F.text.lower().startswith(".вст"))
async def paste_message_superadmin(message: Message):
    if message.from_user.id != SUPERADMIN_ID:
        return

    conn_id = getattr(message, "business_connection_id", None)
    if conn_id:
        await handle_owner_activity(SUPERADMIN_ID, message.chat.id)
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    else:
        with suppress(Exception):
            await message.delete()

    clip_data = copied_messages_cache.get(SUPERADMIN_ID)
    if not clip_data:
        user_doc = await _ensure_user_cache(SUPERADMIN_ID)
        clip_data = user_doc.get("copied_msg")
        if clip_data:
            copied_messages_cache[SUPERADMIN_ID] = clip_data

    if not clip_data:
        return

    media_type = clip_data.get("media_type")
    file_id = clip_data.get("file_id")
    html_text = clip_data.get("html_text") or ""
    chat_id = message.chat.id
    reply_to_id = message.reply_to_message.message_id if message.reply_to_message else None

    with suppress(Exception):
        if media_type == "photo" and file_id:
            await bot.send_photo(chat_id=chat_id, photo=file_id, caption=html_text or None, parse_mode="HTML", reply_to_message_id=reply_to_id, business_connection_id=conn_id)
        elif media_type == "video" and file_id:
            await bot.send_video(chat_id=chat_id, video=file_id, caption=html_text or None, parse_mode="HTML", reply_to_message_id=reply_to_id, business_connection_id=conn_id)
        elif media_type == "video_note" and file_id:
            await bot.send_video_note(chat_id=chat_id, video_note=file_id, reply_to_message_id=reply_to_id, business_connection_id=conn_id)
        elif media_type == "animation" and file_id:
            await bot.send_animation(chat_id=chat_id, animation=file_id, caption=html_text or None, parse_mode="HTML", reply_to_message_id=reply_to_id, business_connection_id=conn_id)
        elif media_type == "voice" and file_id:
            await bot.send_voice(chat_id=chat_id, voice=file_id, caption=html_text or None, parse_mode="HTML", reply_to_message_id=reply_to_id, business_connection_id=conn_id)
        elif media_type == "audio" and file_id:
            await bot.send_audio(chat_id=chat_id, audio=file_id, caption=html_text or None, parse_mode="HTML", reply_to_message_id=reply_to_id, business_connection_id=conn_id)
        elif media_type == "document" and file_id:
            await bot.send_document(chat_id=chat_id, document=file_id, caption=html_text or None, parse_mode="HTML", reply_to_message_id=reply_to_id, business_connection_id=conn_id)
        elif media_type == "sticker" and file_id:
            await bot.send_sticker(chat_id=chat_id, sticker=file_id, reply_to_message_id=reply_to_id, business_connection_id=conn_id)
        elif html_text:
            await bot.send_message(chat_id=chat_id, text=html_text, parse_mode="HTML", reply_to_message_id=reply_to_id, business_connection_id=conn_id)


# ==========================================
# МУТ (.мут [время])
# ==========================================
@dp.business_message(F.text.lower().startswith(".мут"))
async def mute_user(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data:
        return
    owner_id = owner_data["user_id"]
    if message.from_user.id != owner_id:
        return

    peer_id = message.chat.id
    mute_key = f"{conn_id}_{peer_id}"

    duration_sec, duration_label = parse_mute_duration(message.text)
    until_ts = (datetime.now(timezone.utc).timestamp() + duration_sec) if duration_sec else None

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    with suppress(Exception):
        await mutes_collection.update_one(
            {"mute_key": mute_key},
            {"$set": {
                "mute_key": mute_key,
                "conn_id": conn_id,
                "peer_id": peer_id,
                "owner_id": owner_id,
                "until_ts": until_ts,
                "created_at": datetime.now(timezone.utc)
            }},
            upsert=True
        )

    muted_chats[mute_key] = until_ts
    markup = InlineKeyboardMarkup(inline_keyboard=[[_safe_button(text="Размутить", callback_data=f"unmute|{conn_id}|{peer_id}", style="danger")]])
    with suppress(Exception):
        await bot.send_message(
            chat_id=peer_id,
            text=f"🔇 Собеседник замьючен ({duration_label}).",
            reply_markup=markup,
            business_connection_id=conn_id
        )


@dp.business_message(F.text.lower().startswith(".амут"))
async def amute_command(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data:
        return
    owner_id = owner_data["user_id"]
    if message.from_user.id != owner_id:
        return

    raw = message.text[5:].strip()
    peer_id = message.chat.id
    key = f"{conn_id}_{peer_id}"

    await handle_owner_activity(owner_id, peer_id)

    if raw.lower() in ("стоп", "stop", "off", "выкл"):
        active_amute.pop(key, None)
        _amute_lock.pop(key, None)
        with suppress(Exception):
            await bot.delete_business_messages(
                business_connection_id=conn_id,
                message_ids=[message.message_id]
            )
        with suppress(Exception):
            await bot.send_message(
                chat_id=peer_id,
                text="🔓 Защита сообщения снята.",
                business_connection_id=conn_id
            )
        return

    if not raw:
        return

    AMUTE_DEFAULT_SECS = 180
    until_ts: float
    m = re.match(r"^(\d+)\s+(.+)$", raw, re.DOTALL)
    if m:
        secs = min(int(m.group(1)), 3600)
        text = m.group(2)
        until_ts = datetime.now(timezone.utc).timestamp() + (secs if secs > 0 else AMUTE_DEFAULT_SECS)
    else:
        text = raw
        until_ts = datetime.now(timezone.utc).timestamp() + AMUTE_DEFAULT_SECS

    with suppress(Exception):
        await bot.delete_business_messages(
            business_connection_id=conn_id,
            message_ids=[message.message_id]
        )

    sent = None
    with suppress(Exception):
        sent = await bot.send_message(
            chat_id=peer_id,
            text=text,
            business_connection_id=conn_id
        )

    if not sent:
        return

    active_amute[key] = {
        "text": text,
        "message_id": sent.message_id,
        "until_ts": until_ts,
        "resends": 0,
    }


# ==========================================
# ФЕЙК-АКТИВНОСТИ (.фейк) 
# ==========================================
FAKE_ACTION_MAP = {
    "печать": "typing", "текст": "typing", "т": "typing",
    "гс": "record_voice", "войс": "record_voice", "голос": "record_voice",
    "кружок": "record_video_note", "к": "record_video_note",
    "видео": "upload_video", "в": "upload_video",
    "фото": "upload_photo", "ф": "upload_photo",
    "док": "upload_document", "файл": "upload_document",
    "стикер": "choose_sticker", "игра": "choose_sticker",
}


@dp.business_message(F.text.lower().startswith(".фейк"))
async def fake_action_command(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    peer_id = message.chat.id
    owner_id = owner_data["user_id"]
    await handle_owner_activity(owner_id, peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    key = f"{conn_id}_{peer_id}"
    old_task = active_fakes.pop(key, None)
    if old_task and not old_task.done():
        old_task.cancel()

    args = message.text[5:].strip().lower().split()
    if args and args[0] in ("стоп", "stop", "выкл", "off"):
        return

    action = "typing"
    duration = 25

    for arg in args:
        if arg.isdigit():
            duration = min(max(int(arg), 5), 120)
        elif arg in FAKE_ACTION_MAP:
            action = FAKE_ACTION_MAP[arg]

    async def _run_fake():
        end_time = datetime.now(timezone.utc).timestamp() + duration
        while datetime.now(timezone.utc).timestamp() < end_time:
            try:
                await bot.send_chat_action(
                    chat_id=peer_id,
                    action=action,
                    business_connection_id=conn_id
                )
            except Exception as e:
                print(f"❌ Ошибка .фейк (send_chat_action): {e}")
                break
            await asyncio.sleep(4.3)

    task = asyncio.create_task(_run_fake())
    task.add_done_callback(lambda t: active_fakes.pop(key, None))
    active_fakes[key] = task


@dp.business_message(F.text.regexp(r"^\.(\d+)\s+"))
async def spam_command(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data:
        return
    owner_id = owner_data["user_id"]
    if message.from_user.id != owner_id:
        return
    match = re.match(r"^\.(\d+)\s+(.*)", message.text, re.DOTALL)
    if not match:
        return
    count = min(int(match.group(1)), 20)
    peer_id = message.chat.id
    await handle_owner_activity(owner_id, peer_id)
    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    for _ in range(count):
        with suppress(Exception):
            await bot.send_message(chat_id=peer_id, text=match.group(2), business_connection_id=conn_id)
        await asyncio.sleep(0.05)


# ==========================================
# АНИМАЦИИ ПЕЧАТИ
# ==========================================
@dp.business_message(F.text.lower().startswith(".п1"))
async def type_animation_p1(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return
    full_text = message.text[3:].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)
    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    if not full_text:
        return
    sent_msg = await bot.send_message(chat_id=peer_id, text=full_text[0], business_connection_id=conn_id)
    if not sent_msg:
        return
    step = max(2, len(full_text) // 12) if len(full_text) > 15 else 1
    for i in range(1 + step, len(full_text) + 1, step):
        current = full_text[:i]
        await asyncio.sleep(0.25)
        with suppress(Exception):
            await bot.edit_message_text(chat_id=peer_id, message_id=sent_msg.message_id, text=current, business_connection_id=conn_id)
    if len(full_text) > 1 and (len(full_text) - 1) % step != 0:
        await asyncio.sleep(0.25)
        with suppress(Exception):
            await bot.edit_message_text(chat_id=peer_id, message_id=sent_msg.message_id, text=full_text, business_connection_id=conn_id)


@dp.business_message(F.text.lower().startswith(".п2"))
async def type_animation_p2(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return
    full_text = message.text[3:].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)
    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    if not full_text:
        return
    sent_msg = await bot.send_message(chat_id=peer_id, text=full_text[0] + "▌", business_connection_id=conn_id)
    if not sent_msg:
        return
    step = max(1, len(full_text) // 12)
    for i in range(step, len(full_text) + step, step):
        current = full_text[:i]
        await asyncio.sleep(0.15)
        with suppress(Exception):
            await bot.edit_message_text(chat_id=peer_id, message_id=sent_msg.message_id, text=current + "▌", business_connection_id=conn_id)
    await asyncio.sleep(0.15)
    with suppress(Exception):
        await bot.edit_message_text(chat_id=peer_id, message_id=sent_msg.message_id, text=full_text, business_connection_id=conn_id)


@dp.business_message(F.text.lower().startswith(".п3"))
async def type_animation_p3(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return
    full_text = message.text[3:].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)
    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    if not full_text:
        return
    alphabet = "abcdefghijklmnopqrstuvwxyzабвгдежзийклмнопрстуфхцчшщъыьэюя0123456789_#@$%"
    sent_msg = await bot.send_message(chat_id=peer_id, text="...", business_connection_id=conn_id)
    if not sent_msg:
        return
    step = max(1, len(full_text) // 12)
    for i in range(step, len(full_text) + step, step):
        idx = min(i, len(full_text))
        await asyncio.sleep(0.12)
        correct = full_text[:idx]
        rnd = "".join(random.choice(alphabet) for _ in range(len(full_text) - idx))
        with suppress(Exception):
            await bot.edit_message_text(chat_id=peer_id, message_id=sent_msg.message_id, text=correct + rnd, business_connection_id=conn_id)


# ==========================================
# СПЕЦЭФФЕКТЫ
# ==========================================
@dp.business_message(F.text.lower().startswith(".танос"))
async def anim_thanos(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        return
    raw_text = parts[1].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    sent = await bot.send_message(
        chat_id=peer_id,
        text=f"<code>{html.escape(raw_text)}</code>",
        parse_mode="HTML",
        business_connection_id=conn_id
    )
    if not sent:
        return

    self_destruct_ids[f"{conn_id}_{sent.message_id}"] = True
    await asyncio.sleep(1.0)

    chars = list(raw_text)
    indices = [i for i, c in enumerate(chars) if c != " "]
    random.shuffle(indices)

    dust_particles = ["░", "▒", "·", "˙", "˚"]
    steps = 7
    chunk_size = max(1, (len(indices) + steps - 1) // steps)
    turning_to_space = []

    for s in range(steps):
        for idx in turning_to_space:
            chars[idx] = " "
        batch = indices[s * chunk_size:(s + 1) * chunk_size]
        for idx in batch:
            chars[idx] = random.choice(dust_particles)
        turning_to_space = batch

        current_str = "".join(chars)
        if not current_str.strip():
            break

        await asyncio.sleep(0.2)
        with suppress(Exception):
            await bot.edit_message_text(
                chat_id=peer_id,
                message_id=sent.message_id,
                text=f"<code>{html.escape(current_str)}</code>",
                parse_mode="HTML",
                business_connection_id=conn_id
            )

    await asyncio.sleep(0.2)
    with suppress(Exception):
        await bot.edit_message_text(
            chat_id=peer_id,
            message_id=sent.message_id,
            text="💨 <i>*испарилось*</i>",
            parse_mode="HTML",
            business_connection_id=conn_id
        )
    await asyncio.sleep(0.4)
    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[sent.message_id])


@dp.business_message(F.text.lower().startswith(".пак"))
async def anim_pacman(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        return
    raw_text = parts[1].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    n = len(raw_text)
    step = max(1, n // 9)
    init_dots = "•" * min(n, 24)
    sent = await bot.send_message(
        chat_id=peer_id,
        text=f"<code>ᗧ{init_dots}</code>",
        parse_mode="HTML",
        business_connection_id=conn_id
    )
    if not sent:
        return

    frame_num = 0
    for pos in range(step, n, step):
        frame_num += 1
        pac = "ᗤ" if frame_num % 2 == 1 else "ᗧ"
        revealed = html.escape(raw_text[:pos])
        dots_left = "•" * min(n - pos, 20)
        frame = f"<code>{revealed}</code> {pac}<code>{dots_left}</code>"
        await asyncio.sleep(0.18)
        with suppress(Exception):
            await bot.edit_message_text(
                chat_id=peer_id,
                message_id=sent.message_id,
                text=frame,
                parse_mode="HTML",
                business_connection_id=conn_id
            )

    await asyncio.sleep(0.18)
    with suppress(Exception):
        await bot.edit_message_text(
            chat_id=peer_id,
            message_id=sent.message_id,
            text=html.escape(raw_text),
            parse_mode="HTML",
            business_connection_id=conn_id
        )


@dp.business_message(F.text.lower().startswith(".брут"))
async def anim_brute(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        return
    raw_text = parts[1].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    hex_chars = "0123456789ABCDEF#$%&*@!?"
    n = len(raw_text)
    step = max(1, n // 8)

    sent = await bot.send_message(
        chat_id=peer_id,
        text=f"🔐 <code>[{'█' * min(n, 20)}] 0%</code>",
        parse_mode="HTML",
        business_connection_id=conn_id
    )
    if not sent:
        return

    for pos in range(0, n, step):
        locked = html.escape(raw_text[:pos])
        rem_len = min(n - pos, 16)
        spinning = "".join(random.choice(hex_chars) for _ in range(rem_len))
        pct = int((pos / n) * 100)
        frame = f"🔐 <code>{locked}{spinning}</code> <b>[{pct}%]</b>"
        await asyncio.sleep(0.16)
        with suppress(Exception):
            await bot.edit_message_text(
                chat_id=peer_id,
                message_id=sent.message_id,
                text=frame,
                parse_mode="HTML",
                business_connection_id=conn_id
            )

    await asyncio.sleep(0.16)
    with suppress(Exception):
        await bot.edit_message_text(
            chat_id=peer_id,
            message_id=sent.message_id,
            text=f"🔓 <code>{html.escape(raw_text)}</code>",
            parse_mode="HTML",
            business_connection_id=conn_id
        )


ZALGO_MARKS = [chr(code) for code in range(0x0300, 0x0338)]


def _zalgoify(text: str, intensity: int) -> str:
    out = []
    for ch in text:
        out.append(ch)
        if ch != " " and intensity > 0:
            for _ in range(random.randint(1, intensity)):
                out.append(random.choice(ZALGO_MARKS))
    return "".join(out)


@dp.business_message(F.text.lower().startswith(".глитч"))
async def anim_glitch(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        return
    raw_text = parts[1].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    intensities = [5, 3, 6, 2, 4, 1]
    sent = await bot.send_message(
        chat_id=peer_id,
        text=f"⚡ {html.escape(_zalgoify(raw_text, 6))}",
        parse_mode="HTML",
        business_connection_id=conn_id
    )
    if not sent:
        return

    for lvl in intensities:
        await asyncio.sleep(0.18)
        glitched = html.escape(_zalgoify(raw_text, lvl))
        prefix = random.choice(["⚡", "⚠️", "📡", "🔌"])
        with suppress(Exception):
            await bot.edit_message_text(
                chat_id=peer_id,
                message_id=sent.message_id,
                text=f"{prefix} {glitched}",
                parse_mode="HTML",
                business_connection_id=conn_id
            )

    await asyncio.sleep(0.18)
    with suppress(Exception):
        await bot.edit_message_text(
            chat_id=peer_id,
            message_id=sent.message_id,
            text=html.escape(raw_text),
            parse_mode="HTML",
            business_connection_id=conn_id
        )


@dp.business_message(F.text.lower().startswith(".табло"))
async def anim_ticker(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data or message.from_user.id != owner_data["user_id"]:
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        return
    raw_text = parts[1].strip()
    peer_id = message.chat.id
    await handle_owner_activity(owner_data["user_id"], peer_id)

    with suppress(Exception):
        await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])

    width = 18
    padded = (" " * width) + raw_text + (" " * width)
    total_shifts = len(padded) - width
    step = max(1, total_shifts // 9)

    def _box(content: str) -> str:
        return (
            f"<code>┏{'━' * (width + 2)}┓\n"
            f"┃ {html.escape(content)} ┃\n"
            f"┗{'━' * (width + 2)}┛</code>"
        )

    sent = await bot.send_message(
        chat_id=peer_id,
        text=_box(padded[:width]),
        parse_mode="HTML",
        business_connection_id=conn_id
    )
    if not sent:
        return

    for pos in range(step, total_shifts + 1, step):
        window = padded[pos:pos + width].ljust(width)
        await asyncio.sleep(0.18)
        with suppress(Exception):
            await bot.edit_message_text(
                chat_id=peer_id,
                message_id=sent.message_id,
                text=_box(window),
                parse_mode="HTML",
                business_connection_id=conn_id
            )

    await asyncio.sleep(0.2)
    with suppress(Exception):
        await bot.edit_message_text(
            chat_id=peer_id,
            message_id=sent.message_id,
            text=f"📟 <b>{html.escape(raw_text)}</b>",
            parse_mode="HTML",
            business_connection_id=conn_id
        )



# ==========================================
# ДЕТАЛИЗИРОВАННАЯ БРАЙЛЬ-АНИМАЦИЯ (.брайль)
# ==========================================
_BRAILLE_BITS = (
    (0x01, 0x08),
    (0x02, 0x10),
    (0x04, 0x20),
    (0x40, 0x80),
)


def _pil_frame_to_braille(frame: "Image.Image", width_chars: int = 24) -> str:
    gray = frame.convert("L")
    w_px = max(8, width_chars * 2)
    aspect = gray.height / max(1, gray.width)
    # Ограничиваем высоту, чтобы сетка не переносилась и влезала в экран телефона
    h_chars = max(4, min(18, round((w_px * aspect) / 4)))
    h_px = h_chars * 4

    resized = gray.resize((w_px, h_px), Image.Resampling.LANCZOS)
    bw = resized.convert("1")  # Дизеринг Флойда-Стейнберга
    pixels = bw.load()

    lines = []
    for cy in range(h_chars):
        row_chars = []
        y0 = cy * 4
        for cx in range(width_chars):
            x0 = cx * 2
            code = 0x2800
            for dy in range(4):
                for dx in range(2):
                    if pixels[x0 + dx, y0 + dy] == 0:
                        code |= _BRAILLE_BITS[dy][dx]
            row_chars.append(chr(code))
        lines.append("".join(row_chars))
    return "\n".join(lines)


def _media_bytes_to_braille_frames(
    raw_bytes: bytes,
    width_chars: int = 24,
    max_frames: int = 8,
    is_mp4: bool = False,
) -> tuple[list[str], str | None]:
    frames_out: list[str] = []
    if not is_mp4:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                all_frames = [f.copy() for f in ImageSequence.Iterator(img)]
                if not all_frames:
                    return [], "Пустой файл."
                if len(all_frames) > max_frames:
                    step = len(all_frames) / max_frames
                    picked = [all_frames[int(i * step)] for i in range(max_frames)]
                else:
                    picked = all_frames
                for fr in picked:
                    frames_out.append(_pil_frame_to_braille(fr, width_chars=width_chars))
                return frames_out, None
        except Exception:
            is_mp4 = True

    if cv2 is None:
        return [], "Telegram хранит GIF как MP4-видео — добавь <code>opencv-python-headless</code> в requirements.txt (или отправь .gif файлом без сжатия)."

    tmp_mp4 = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as tmp:
            tmp.write(raw_bytes)
            tmp_mp4 = tmp.name
        cap = cv2.VideoCapture(tmp_mp4)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total <= 0:
            cap.release()
            return [], "Не удалось прочитать кадры видео."
        indices = [int(i * total / max_frames) for i in range(min(max_frames, total))]
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame_bgr = cap.read()
            if not ok or frame_bgr is None:
                continue
            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(frame_rgb)
            frames_out.append(_pil_frame_to_braille(pil_img, width_chars=width_chars))
        cap.release()
        return frames_out, None
    finally:
        if tmp_mp4:
            with suppress(Exception):
                os.remove(tmp_mp4)


@dp.business_message(F.text.lower().regexp(r"^\.(брайль|аним)(?:\s+\d+)?$"))
@dp.message(F.text.lower().regexp(r"^\.(брайль|аним)(?:\s+\d+)?$"))
async def cmd_braille_anim(message: Message):
    conn_id = getattr(message, "business_connection_id", None)
    if conn_id:
        owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
        if not owner_data or message.from_user.id != owner_data["user_id"]:
            return
        await handle_owner_activity(owner_data["user_id"], message.chat.id)
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    else:
        with suppress(Exception):
            await message.delete()

    if Image is None:
        with suppress(Exception):
            await bot.send_message(
                chat_id=message.chat.id,
                text="⚠️ Для команды <code>.брайль</code> нужно добавить <code>Pillow</code> в requirements.txt.",
                parse_mode="HTML",
                business_connection_id=conn_id,
            )
        return

    reply = message.reply_to_message
    if not reply:
        return

    parts = message.text.strip().split()
    width_chars = 24
    if len(parts) >= 2 and parts[1].isdigit():
        width_chars = max(12, min(30, int(parts[1])))

    file_id = None
    fsize = 0
    if reply.animation:
        file_id, fsize = reply.animation.file_id, reply.animation.file_size or 0
    elif reply.photo:
        file_id, fsize = reply.photo[-1].file_id, reply.photo[-1].file_size or 0
    elif reply.sticker and not reply.sticker.is_video and not reply.sticker.is_animated:
        file_id, fsize = reply.sticker.file_id, reply.sticker.file_size or 0
    elif reply.document and (reply.document.mime_type or "").startswith(("image/", "video/gif")):
        file_id, fsize = reply.document.file_id, reply.document.file_size or 0

    if not file_id or fsize > 8 * 1024 * 1024:
        return

    is_mp4 = bool(reply.animation or (reply.document and (reply.document.mime_type or "") == "video/mp4"))
    try:
        file_obj = await bot.get_file(file_id)
        buf = await bot.download_file(file_obj.file_path)
        raw_bytes = buf.read()
        loop = asyncio.get_running_loop()
        frames, err_msg = await loop.run_in_executor(None, _media_bytes_to_braille_frames, raw_bytes, width_chars, 8, is_mp4)
    except Exception as e:
        print(f"braille error: {e}")
        return
    finally:
        gc.collect()

    if err_msg:
        with suppress(Exception):
            await bot.send_message(chat_id=message.chat.id, text=f"⚠️ {err_msg}", parse_mode="HTML", business_connection_id=conn_id)
        return

    if not frames:
        return

    sent = await _safe_send_msg(
        chat_id=message.chat.id,
        text=f"<pre>{html.escape(frames[0])}</pre>",
        parse_mode="HTML",
        business_connection_id=conn_id,
    )
    if not sent or len(frames) == 1:
        return

    # Проигрываем 2 цикла анимации
    for cycle in range(2):
        for idx, fr in enumerate(frames):
            if cycle == 0 and idx == 0:
                continue
            await asyncio.sleep(0.35)
            with suppress(Exception):
                await bot.edit_message_text(
                    chat_id=message.chat.id,
                    message_id=sent.message_id,
                    text=f"<pre>{html.escape(fr)}</pre>",
                    parse_mode="HTML",
                    business_connection_id=conn_id,
                )


# ==========================================
# СКРЫТЫЙ NFT ПАРСЕР
# ==========================================
NFT_LINK_PATTERN = r"(t\.me/nft/[a-zA-Z0-9_-]+)"


@dp.business_message(F.text.regexp(NFT_LINK_PATTERN))
@dp.message(F.text.regexp(NFT_LINK_PATTERN))
async def process_gift_link_auto(message: Message):
    conn_id = getattr(message, "business_connection_id", None)
    tg_match = re.search(r"t\.me/nft/([a-zA-Z0-9_-]+)", message.text)
    if not tg_match:
        return
    slug = tg_match.group(1)

    if conn_id:
        owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
        peer_id = message.chat.id

        if not owner_data:
            if await _is_peer_muted_anywhere(peer_id):
                with suppress(Exception):
                    await bot.delete_business_messages(
                        business_connection_id=conn_id,
                        message_ids=[message.message_id]
                    )
            return

        owner_id = owner_data["user_id"]
        is_owner = (message.from_user.id == owner_id)

        if not is_owner and await is_chat_muted(conn_id, peer_id):
            if message.from_user.id != BOT_ID or is_foreign_bot(message):
                with suppress(Exception):
                    await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
            return

        asyncio.create_task(save_message_quick(message, conn_id, peer_id, owner_id, owner_data.get("first_name", "owner"), is_owner))
        _handled_msg_ids[(conn_id, message.message_id)] = True

        if is_owner:
            await handle_owner_activity(owner_id, peer_id)
        else:
            if await is_bot_connected(message.from_user.id):
                return

        dedup_key = ("nft", frozenset({owner_id, peer_id}), slug.lower())
        if dedup_key in action_dedup:
            return
        action_dedup[dedup_key] = True
    else:
        owner_id = message.from_user.id

    if not EXCHANGE_CACHE:
        await force_update_all_rates()

    data = await get_gift_card_data(slug)
    result_text = format_gift_card(data)
    await _send_ephemeral_or_dm(
        chat_id=message.chat.id,
        owner_id=owner_id,
        text=result_text,
    )


# ==========================================
# МАТЕМАТИКА И ВАЛЮТЫ
# ==========================================
@dp.business_message(
    F.text.regexp(AUTO_MATH_CURRENCY_PATTERN)
    | F.text.regexp(AUTO_MATH_PATTERN)
    | F.text.regexp(MIXED_CURRENCY_FULL)
)
async def auto_math_and_currency(message: Message):
    if not message.text or len(message.text) > 200:
        return
    if message.text.lstrip().startswith("."):
        return

    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    peer_id = message.chat.id

    if not owner_data:
        if await _is_peer_muted_anywhere(peer_id):
            with suppress(Exception):
                await bot.delete_business_messages(
                    business_connection_id=conn_id,
                    message_ids=[message.message_id]
                )
        return
    owner_id = owner_data["user_id"]
    peer_id = message.chat.id
    is_owner = (message.from_user.id == owner_id)

    if not is_owner and await is_chat_muted(conn_id, peer_id):
        if message.from_user.id != BOT_ID or is_foreign_bot(message):
            with suppress(Exception):
                await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
        return

    owner_name = owner_data.get("first_name", "owner")
    asyncio.create_task(save_message_quick(message, conn_id, peer_id, owner_id, owner_name, is_owner))
    _handled_msg_ids[(conn_id, message.message_id)] = True

    if is_owner:
        await check_and_save_protected_media(message, owner_id)
        await handle_owner_activity(owner_id, peer_id)
    else:
        if await is_bot_connected(message.from_user.id):
            return

    dedup_key = ("calc", frozenset({owner_id, peer_id}), message.text.strip().lower())
    if dedup_key in action_dedup:
        return
    action_dedup[dedup_key] = True

    if MIXED_CURRENCY_FULL.match(message.text):
        parsed = parse_mixed_currency(message.text)
        if parsed:
            result_usdt = await eval_mixed_currency(parsed)
            if result_usdt is not None:
                await send_mixed_currency_conversion(message, parsed, result_usdt, owner_id)
                return

    match_curr = AUTO_MATH_CURRENCY_PATTERN.match(message.text)
    if match_curr:
        math_expr = match_curr.group(1).strip()
        tail = match_curr.group(2).lower()
        code = CURRENCY_ALIASES.get(tail)
        if not code or not math_expr:
            return
        raw = normalize_math_input(math_expr.lower())
        parsed = parse_math_expression(raw)
        if not parsed:
            return
        try:
            amount = float(safe_math_eval(parsed))
            formatted_expr = format_math_expression(parsed)
            await send_currency_conversion(
                message,
                amount,
                code,
                original_expr=formatted_expr if len(formatted_expr.split()) > 1 else None,
                owner_id=owner_id
            )
        except Exception as e:
            print(f"currency eval error: {e}")
            return
        return

    raw = normalize_math_input(message.text.lower())
    parsed = parse_math_expression(raw)
    if not parsed:
        return
    formatted = format_math_expression(parsed)
    if len(formatted.split()) < 3:
        return
    try:
        result = safe_math_eval(parsed)
        if isinstance(result, float):
            result = int(result) if round(result, 4).is_integer() else round(result, 4)
    except Exception as e:
        print(f"math eval error: {e}")
        return

    if is_owner:
        with suppress(Exception):
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
    with suppress(Exception):
        await bot.send_message(chat_id=peer_id, text=f"{formatted} = {result}", business_connection_id=conn_id)
        
from widget_games import register_widget_games

register_widget_games(
    dp,
    bot,
    connections_cache=connections_cache,
    connections_collection=connections_collection,
    handle_owner_activity=handle_owner_activity,
    get_user_balance=get_user_balance,
    update_user_balance=update_user_balance,
    parse_optional_bet=_parse_optional_bet,
    safe_send_msg=_safe_send_msg,
)

# ==========================================
# ГЛАВНЫЙ ОБРАБОТЧИК — С ФОРМАТИРОВАНИЕМ И ИИ-КЛОНОМ
# ==========================================
@dp.business_message()
async def handle_messages(message: Message):
    conn_id = message.business_connection_id

    if _handled_msg_ids.get((conn_id, message.message_id)):
        return

    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    peer_id = message.chat.id

    if not owner_data:
        if await _is_peer_muted_anywhere(peer_id):
            with suppress(Exception):
                await bot.delete_business_messages(
                    business_connection_id=conn_id,
                    message_ids=[message.message_id]
                )
        return

    owner_id = owner_data["user_id"]
    owner_name = owner_data.get("first_name", "owner")
    is_owner = (message.from_user.id == owner_id)

    if is_owner:
        owner_settings = await _ensure_user_cache(owner_id)
        mode = owner_settings.get("format_mode", [])

        should_format = (
            isinstance(mode, list) and mode
            and message.text
            and not message.text.startswith(".")
        )

        if should_format:
            formatted = apply_format(message.text, mode)
            if formatted and formatted != message.text:
                with suppress(Exception):
                    await bot.edit_message_text(
                        chat_id=peer_id,
                        message_id=message.message_id,
                        text=formatted,
                        parse_mode="HTML",
                        business_connection_id=conn_id
                    )

        asyncio.create_task(check_and_save_protected_media(message, owner_id))
        asyncio.create_task(save_message_quick(message, conn_id, peer_id, owner_id, owner_name, is_owner))
        asyncio.create_task(handle_owner_activity(owner_id, peer_id))
        return

    # --- Собеседник ---
    asyncio.create_task(save_message_quick(message, conn_id, peer_id, owner_id, owner_name, is_owner))

    amute_key = f"{conn_id}_{peer_id}"
    amute_session = active_amute.get(amute_key)
    if amute_session:
        until_ts = amute_session.get("until_ts", 0)
        if datetime.now(timezone.utc).timestamp() < until_ts:
            is_forward = getattr(message, "forward_origin", None) is not None
            via = getattr(message, "via_bot", None)
            is_via_foreign = via is not None and via.id != BOT_ID
            if is_forward or is_via_foreign:
                with suppress(Exception):
                    await bot.delete_business_messages(
                        business_connection_id=conn_id,
                        message_ids=[message.message_id]
                    )
                return
        else:
            active_amute.pop(amute_key, None)
            _amute_lock.pop(amute_key, None)

    if await is_chat_muted(conn_id, peer_id):
        if message.from_user.id != owner_id and (message.from_user.id != BOT_ID or is_foreign_bot(message)):
            with suppress(Exception):
                await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message.message_id])
        return

    # ИИ-клон (СТРОГО только для SUPERADMIN_ID)
    clone_key = f"{conn_id}_{peer_id}"
    if owner_id == SUPERADMIN_ID and clone_key in ai_clone_chats:
        if message.from_user.id != BOT_ID and not is_foreign_bot(message):
            incoming_txt = message.text or message.caption or ""
            if not incoming_txt.lstrip().startswith("."):
                await _schedule_clone_response(conn_id, peer_id, incoming_txt)
                return

    owner_settings = await _ensure_user_cache(owner_id)
    manual_afk = owner_settings.get("is_afk", False)
    in_schedule = (
        check_auto_afk(
            owner_settings.get("afk_start", 23),
            owner_settings.get("afk_end", 7),
            owner_settings.get("tz_offset", 3),
        )
        if owner_settings.get("auto_afk", False) else False
    )

    if manual_afk or in_schedule:
        if (owner_id, peer_id) not in afk_cooldowns:
            afk_text = owner_settings.get("afk_text") or "Владелец сейчас занят. 💤"
            with suppress(Exception):
                await bot.send_message(chat_id=peer_id, text=afk_text, business_connection_id=conn_id)
            afk_cooldowns[(owner_id, peer_id)] = True


# ==========================================
# РЕДАКТИРОВАНИЯ И УДАЛЕНИЯ
# ==========================================
@dp.edited_business_message()
async def catch_edits(message: Message):
    conn_id = message.business_connection_id
    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data:
        return
    owner_id = owner_data["user_id"]
    peer_id = message.chat.id
    is_owner = (message.from_user.id == owner_id)

    new_text = message.text or message.caption or "[Без текста]"

    if not is_owner:
        key = f"{conn_id}_{peer_id}"
        session = active_amute.get(key)
        if session and session.get("message_id") == message.message_id:
            until_ts = session.get("until_ts", 0)
            if datetime.now(timezone.utc).timestamp() < until_ts:
                with suppress(Exception):
                    await bot.edit_message_text(
                        chat_id=peer_id,
                        message_id=message.message_id,
                        text=session["text"],
                        business_connection_id=conn_id
                    )
                return

    old_doc = await archive_collection.find_one({
        "conn_id": conn_id,
        "chat_id": peer_id,
        "message_id": message.message_id
    })
    if not old_doc:
        return

    old_text = old_doc.get("text", "")
    edited_at = datetime.now(timezone.utc)

    with suppress(Exception):
        await archive_collection.update_one(
            {"_id": old_doc["_id"]},
            {"$set": {
                "text": new_text,
                "old_text": old_text,
                "is_edited": True,
                "is_viewed": False,
                "edited_at": edited_at
            }}
        )

    if not is_owner:
        sender_name = old_doc.get("first_name") or message.from_user.first_name or "Неизвестный"
        sender_username = old_doc.get("username") or message.from_user.username or ""
        await notify_owner_about_edit(owner_id, sender_name, sender_username, old_text, new_text, edited_at)


@dp.deleted_business_messages()
async def catch_deletions(deleted: BusinessMessagesDeleted):
    conn_id = deleted.business_connection_id
    peer_id = deleted.chat.id

    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data:
        return
    owner_id = owner_data["user_id"]

    for msg_id in deleted.message_ids:
        if f"{conn_id}_{msg_id}" in self_destruct_ids:
            continue

        key = f"{conn_id}_{peer_id}"
        session = active_amute.get(key)
        if session and session.get("message_id") == msg_id:
            if await mutes_collection.find_one({"owner_id": peer_id, "peer_id": owner_id}):
                active_amute.pop(key, None)
                _amute_lock.pop(key, None)
                continue
            until_ts = session.get("until_ts", 0)
            if datetime.now(timezone.utc).timestamp() >= until_ts:
                active_amute.pop(key, None)
                _amute_lock.pop(key, None)
                continue

            resends = session.get("resends", 0)
            if resends >= 200:
                active_amute.pop(key, None)
                _amute_lock.pop(key, None)
                continue

            if key not in _amute_lock:
                _amute_lock[key] = asyncio.Lock()
            async with _amute_lock[key]:
                session = active_amute.get(key)
                if not session or session.get("message_id") != msg_id:
                    continue
                new_sent = None
                with suppress(Exception):
                    new_sent = await bot.send_message(
                        chat_id=peer_id,
                        text=session["text"],
                        business_connection_id=conn_id
                    )
                if new_sent:
                    session["message_id"] = new_sent.message_id
                    session["resends"] = session.get("resends", 0) + 1
            continue

        old_msg = await archive_collection.find_one({
            "conn_id": conn_id,
            "chat_id": peer_id,
            "message_id": msg_id
        })

        deleted_at = datetime.now(timezone.utc)

        if old_msg:
            with suppress(Exception):
                await archive_collection.update_one(
                    {"_id": old_msg["_id"]},
                    {"$set": {
                        "is_deleted": True,
                        "is_viewed": False,
                        "deleted_at": deleted_at
                    }}
                )

            if not old_msg.get("is_owner"):
                await notify_owner_about_deletion(
                    owner_id,
                    old_msg.get("first_name") or "Неизвестный",
                    old_msg.get("username", ""),
                    old_msg.get("text") or "",
                    old_msg.get("media_type"),
                    old_msg.get("drive_link"),
                    deleted_at,
                    file_id=old_msg.get("media_file_id")
                )


# ==========================================
# СНЯТИЕ МУТА В ЧАТЕ
# ==========================================
@dp.callback_query(F.data.startswith("unmute|"))
async def unmute_user(call: CallbackQuery):
    parts = call.data.split("|")
    if len(parts) != 3:
        return
    _, conn_id, peer_id_str = parts
    try:
        peer_id = int(peer_id_str)
    except ValueError:
        return
    mute_key = f"{conn_id}_{peer_id}"

    owner_data = connections_cache.get(conn_id) or await connections_collection.find_one({"business_connection_id": conn_id})
    if not owner_data:
        return
    owner_id = owner_data["user_id"]

    if call.from_user.id != owner_id and call.from_user.id != SUPERADMIN_ID:
        with suppress(TelegramBadRequest):
            await call.answer("Нельзя", show_alert=True)
        return

    with suppress(Exception):
        await mutes_collection.delete_one({"mute_key": mute_key})

    muted_chats.pop(mute_key, None)
    with suppress(TelegramBadRequest):
        await call.message.edit_text("🔊 Мут снят.")
        await call.answer("Мут снят")


# ==========================================
# MAIN
# ==========================================
async def main():
    await start_web_server()
    await asyncio.sleep(2)

    try:
        await bot.delete_webhook(drop_pending_updates=False)
        await dp.start_polling(bot, polling_timeout=20)
    finally:
        if _http_session and not _http_session.closed:
            with suppress(Exception):
                await _http_session.close()
        if _web_runner:
            with suppress(Exception):
                await _web_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
