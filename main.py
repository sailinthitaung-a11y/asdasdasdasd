"""
Telegram Bot for VX Clan Management - COMPLETE VERSION WITH INVITE LINKS
Features: 
- Channel verification (REQUIRED!)
- Application Form with Rules confirmation
- Admin Approval System with Deny Reason
- Collab request with Approve/Deny with Reason
- NAME VALIDATION (requires Vx/vx prefix)
- AUTO Good Morning/Good Night posts with video (Myanmar Time)
- AUTO Active User Tracking (Top 10 every hour)
- REPLIT VIDEO FILE SUPPORT
- AUTO GENERATE INVITE LINKS FOR APPROVED USERS
Author: VX Bot
"""

import asyncio
import logging
import html
import secrets
import re
import tempfile
from typing import Dict, Optional, List, Set
from datetime import datetime, timedelta
from collections import deque
import pytz
import os
import aiohttp

import db

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, Message, FSInputFile, ChatInviteLink
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter, TelegramForbiddenError

# ========== CONFIGURATION ==========
BOT_TOKEN = "8664421193:AAHs13ipdaONNzGWLZ198jCoh-Q2Zey8Odc"
CHANNEL_USERNAME = "@mgsweetk"
CHANNEL_LINK = "https://t.me/mgsweetk"
CLAN_LINK = "https://t.me/+h3dXNjbWlbZlYTU1"

# Admin User IDs
FDR_USER_ID = 5710117301
LDR_USER_ID = 8201358407

# Admin usernames
FDR_USERNAME = "NgaSweeT"
LDR_USERNAME = "Chukiechukie_1"

# List of admin IDs who can approve/deny
ADMIN_IDS = [FDR_USER_ID, LDR_USER_ID]

# Authorized group for auto posts and active tracking
AUTHORIZED_GROUP_ID = -1002627798571  # Override at runtime with /setgroup if needed

# Group for invite links (usually the same as AUTHORIZED_GROUP_ID)
INVITE_GROUP_ID = -1002627798571  # Override at runtime with /setinvitegroup if needed

# ========== PREMIUM CUSTOM EMOJI IDs ==========
# Bot owner မှာ Telegram Premium ရှိမှ ဒီ emoji တွေပေါ်ပါမယ် (Bot API 9.4+).
# @getidsbot ကိုဖွင့်ပြီး အသုံးပြုချင်တဲ့ premium emoji ကို forward / paste လုပ်လိုက်ရင်
# emoji_id ပြန်ပေးပါတယ်။ အောက်က value တွေကို သင့် ID တွေနဲ့ အစားထိုးပါ။
# Empty string "" ထားရင် fallback emoji (text ထဲက) ပဲပြပါမယ်။
CUSTOM_EMOJI_IDS: Dict[str, str] = {
    # Channel & main menu
    "join_channel":   "5429651785352501917", # 📢
    "joined":         "6255591515544882364", # ✅
    "clan_join":      "5467583879948803288", # 🎮
    "collab":         "6255530694513003467", # 🤝

    # Confirmation / cancel
    "confirm":        "6255900302218628064", # ✅
    "cancel":         "5210952531676504517", # ❌
    "rules_ok":       "6190570228989040135", # 👍
    "rules_no":       "5210952531676504517", # ❌

    # Admin decision
    "approve":        "6255900302218628064", # ✅
    "deny":           "5210952531676504517", # ❌

    # Name validation
    "name_yes":       "6255900302218628064", # ✅
    "name_no":        "5210952531676504517", # ❌

    # Device
    "device_mobile":  "5407025283456835913", # 📱
    "device_pc":      "6093875113403356533", # 💻
    "device_both":    "5361741454685256344", # 🎮

    # Activity
    "active_daily":   "5424972470023104089", # 🔥
    "active_often":   "5438496463044752972", # ⭐
    "active_casual":  "6255809549559664605", # 🌙
    "active_weekend": "5431897022456145283", # 📅
}

def _emoji(key: str) -> Optional[str]:
    """Return premium emoji id for the given key, or None if unset."""
    val = CUSTOM_EMOJI_IDS.get(key, "")
    return val if val else None


# Unicode emoji / pictograph ranges — used to strip fallback emojis from
# button labels when a premium custom emoji id is configured for that button.
_UNICODE_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"   # symbols & pictographs (incl. supplemental)
    "\U00002600-\U000027BF"   # misc symbols + dingbats
    "\U0001F000-\U0001F02F"
    "\U0001F0A0-\U0001F0FF"
    "\U0001F100-\U0001F1FF"
    "\U0001F200-\U0001F2FF"
    "\u2300-\u23FF"
    "\u2B00-\u2BFF"
    "\uFE0F\u200D"
    "]+",
    flags=re.UNICODE,
)


# Match a <tg-emoji ...>FALLBACK</tg-emoji> wrapper produced by ``pe()`` and
# capture only the inner fallback emoji. Inline-button labels do not parse
# HTML, so we have to unwrap these tags before they reach the keyboard or the
# raw markup will leak into the UI.
_TG_EMOJI_RE = re.compile(
    r"<tg-emoji[^>]*>(?P<inner>.*?)</tg-emoji>",
    flags=re.DOTALL | re.IGNORECASE,
)


def _strip_tg_emoji(text: str) -> str:
    """Replace ``<tg-emoji ...>X</tg-emoji>`` wrappers with just their fallback."""
    return _TG_EMOJI_RE.sub(lambda m: m.group("inner"), text)


def _btn_text(text: str, emoji_key: str) -> str:
    """Prepare a label string for an inline-keyboard button.

    1. ALWAYS strip any ``<tg-emoji>`` HTML wrappers — buttons render plain text.
    2. If a premium ``icon_custom_emoji_id`` is configured for ``emoji_key`` the
       button already shows its own icon, so also strip the leading unicode
       fallback emoji to avoid duplicates.
    """
    cleaned = _strip_tg_emoji(text)
    if _emoji(emoji_key):
        cleaned = _UNICODE_EMOJI_RE.sub("", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned or text
    return cleaned


# ========== TEXT PREMIUM EMOJI IDs ==========
# Message text ထဲမှာ premium emoji ထည့်ဖို့ — bot owner မှာ Telegram Premium
# ရှိရင် render ဖြစ်ပါမယ် (Bot API 9.4+).
#
# အသုံးပြုနည်း:
#   await message.answer(
#       f"{pe('check')} Approved by {pe('crown')} admin!",
#       parse_mode="HTML",
#   )
#
# Empty "" ထားရင် fallback unicode emoji (အောက်က TEXT_EMOJI_FALLBACK ထဲက) ပဲ ပြပါမယ်။
# @getidsbot ကိုဖွင့်ပြီး အသုံးပြုချင်တဲ့ premium emoji ကို paste လုပ်ရင် emoji_id ရပါမယ်။
#
# ============================================================================
# 📋 PREMIUM EMOJI ID CHECKLIST — Text Emoji ၆၉ မျိုးလုံး
# ============================================================================
# ✓ = ID ဖြည့်ပြီး    ⬜ = ID လိုသေး
#
# ----- Status / Decision (14) -----
# ✓  check       = 6255900302218628064     ✅
# ✓  cross       = 5210952531676504517     ❌
# ✓  tick        = 6253672854869511544     ✓
# ✓  warn        = 5420323339723881652     ⚠️
# ✓  stop        = 5260293700088511294     ⛔
# ✓  no_entry    = 6125243956805507256     🚫
# ✓  sparkle     = 6190250472968820013     ✨
# ✓  four_star   = 6253754970349243649     ✦
# ✓  fire        = 5424972470023104089     🔥
# ✓  bolt        = 6253483549890973859     ⚡
# ✓  star        = 5438496463044752972     ⭐
# ✓  glow_star   = 5458799228719472718     🌟
# ✓  party       = 5193018401810822951     🎉
# ✓  rocket      = 6206080111809140698     🚀
#
# ----- People / Role (10) -----
# ✓  crown       = 5433758796289685818     👑
# ✓  person      = 5373012449597335010     👤
# ✓  people      = 5372926953978341366     👥
# ✓  muscle      = 5471883477219549006     💪
# ✓  pray        = 6093873270862386625     🙏
# ✓  ear         = 5472199711366584503     👂
# ✓  thumbs_up   = 6190570228989040135     👍
# ✓  down_finger = 5470177992950946662     👇
# ✓  boots       = 5397753673130463064     👢
# ✓  sleep       = 5372923973271034075     😴
#
# ----- Communication (15) -----
# ✓  speaker     = 5429651785352501917     📢
# ✓  link        = 5271604874419647061     🔗
# ✓  memo        = 6190209262757614358     📝
# ✓  clipboard   = 5334882760735598374     📋
# ✓  pin         = 5397782960512444700     📌
# ✓  speech      = 5443038326535759644     💬
# ✓  thought     = 5467538555158943525     💭
# ✓  envelope    = 5257980374868311346     📩
# ✓  mailbox     = 5352896944496728039     📭
# ✓  outbox      = 5445355530111437729     📤
# ✓  inbox       = 5433811242135331842     📥
# ✓  scroll      = 5429518319243775957     📜
# ✓  books       = 5373098009640836781     📚
# ✓  tag         = 5451814216031809603     🏷
# ✓  id_card     = 5400362079783770689     🆔
#
# ----- Activity / Vibes (8) -----
# ✓  handshake   = 6255530694513003467     🤝
# ✓  game        = 5467583879948803288     🎮
# ✓  mobile      = 5407025283456835913     📱
# ✓  pc          = 6093875113403356533     💻
# ✓  calendar    = 5431897022456145283     📅
# ✓  music       = 5463107823946717464     🎵
# ✓  heart       = 5451609943092239685     ❤️
# ✓  clover      = 5305699699204837855     🍀
#
# ----- Time (3) -----
# ✓  sunrise     = 5451933981194874667     🌅
# ✓  moon        = 6255809549559664605     🌙
# ✓  clock       = 6093441815627701006     ⏰
#
# ----- Stats / Search (5) -----
# ✓  chart       = 5231200819986047254     📊
# ✓  chart_up    = 5244837092042750681     📈
# ✓  question    = 5436113877181941026     ❓
# ✓  search      = 5231012545799666522     🔍
# ✓  bulb        = 5422439311196834318     💡
#
# ----- Media (2) -----
# ✓  video       = 5375309569905938163     📹
# ✓  clapper     = 5375464961822695044     🎬
#
# ----- System / Tools (9) -----
# ✓  save        = 5201691993775818138     💾
# ✓  test        = 5411512278740640309     🧪
# ✓  lock        = 5472308992514464048     🔐
# ✓  wrench      = 5326066640280899450     🔧
# ✓  refresh     = 5375338737028841420     🔄
# ✓  package     = 5244978916157827574     📦
# ✓  cards       = 5431736674147114227     🗂
# ✓  down_double = 5447183459602669338     ⏬
# ✓  ten         = 5330523175656632877     🔟
#
# ----- Medals / Ranking (3) -----
# ✓  medal_gold  = 5440539497383087970     🥇
# ✓  medal_silver= 5447203607294265305     🥈
# ✓  medal_bronze= 5453902265922376865     🥉
# ============================================================================
TEXT_EMOJI_IDS: Dict[str, str] = {
    # ===== Status / decision =====
    "check":         "6255900302218628064", # ✅
    "cross":         "5210952531676504517", # ❌
    "tick":          "6253672854869511544", # ✓
    "warn":          "5420323339723881652", # ⚠
    "stop":          "5260293700088511294", # ⛔
    "no_entry":      "6125243956805507256", # 🚫
    "sparkle":       "6190250472968820013", # ✨
    "four_star":     "6253754970349243649", # ✦
    "fire":          "5424972470023104089", # 🔥
    "bolt":          "6253483549890973859", # ⚡
    "star":          "5438496463044752972", # ⭐
    "glow_star":     "5458799228719472718", # 🌟
    "party":         "5193018401810822951", # 🎉
    "rocket":        "6206080111809140698", # 🚀

    # ===== People / role =====
    "crown":         "5433758796289685818", # 👑
    "person":        "5373012449597335010", # 👤
    "people":        "5372926953978341366", # 👥
    "muscle":        "5471883477219549006", # 💪
    "pray":          "6093873270862386625", # 🙏
    "ear":           "5472199711366584503", # 👂
    "thumbs_up":     "6190570228989040135", # 👍
    "down_finger":   "5470177992950946662", # 👇
    "boots":         "5397753673130463064", # 👢
    "sleep":         "5372923973271034075", # 😴

    # ===== Communication =====
    "speaker":       "5429651785352501917", # 📢
    "link":          "5271604874419647061", # 🔗
    "memo":          "6190209262757614358", # 📝
    "clipboard":     "5334882760735598374", # 📋
    "pin":           "5397782960512444700", # 📌
    "speech":        "5443038326535759644", # 💬
    "thought":       "5467538555158943525", # 💭
    "envelope":      "5257980374868311346", # 📩
    "mailbox":       "5352896944496728039", # 📭
    "outbox":        "5445355530111437729", # 📤
    "inbox":         "5433811242135331842", # 📥
    "scroll":        "5429518319243775957", # 📜
    "books":         "5373098009640836781", # 📚
    "tag":           "5451814216031809603", # 🏷
    "id_card":       "5400362079783770689", # 🆔

    # ===== Activity / vibes =====
    "handshake":     "6255530694513003467", # 🤝
    "game":          "5467583879948803288", # 🎮
    "mobile":        "5407025283456835913", # 📱
    "pc":            "6093875113403356533", # 💻
    "calendar":      "5431897022456145283", # 📅
    "music":         "5463107823946717464", # 🎵
    "heart":         "5451609943092239685", # ❤
    "clover":        "5305699699204837855", # 🍀

    # ===== Time =====
    "sunrise":       "5451933981194874667", # 🌅
    "moon":          "6255809549559664605", # 🌙
    "clock":         "6093441815627701006", # ⏰

    # ===== Stats / question / search =====
    "chart":         "5231200819986047254", # 📊
    "chart_up":      "5244837092042750681", # 📈
    "question":      "5436113877181941026", # ❓
    "search":        "5231012545799666522", # 🔍
    "bulb":          "5422439311196834318", # 💡

    # ===== Media =====
    "video":         "5375309569905938163", # 📹
    "clapper":       "5375464961822695044", # 🎬

    # ===== System / tools =====
    "save":          "5201691993775818138", # 💾
    "test":          "5411512278740640309", # 🧪
    "lock":          "5472308992514464048", # 🔐
    "wrench":        "5326066640280899450", # 🔧
    "refresh":       "5375338737028841420", # 🔄
    "package":       "5244978916157827574", # 📦
    "cards":         "5431736674147114227", # 🗂
    "down_double":   "5447183459602669338", # ⏬
    "ten":           "5330523175656632877", # 🔟

    # ===== Medals / ranking =====
    "medal_gold":    "5440539497383087970", # 🥇
    "medal_silver":  "5447203607294265305", # 🥈
    "medal_bronze":  "5453902265922376865", # 🥉
}

# fallback unicode (premium id မရှိရင် ပြန်အလုပ်လုပ်ဖို့)
_TEXT_EMOJI_FALLBACK: Dict[str, str] = {
    "check": "✅", "cross": "❌", "tick": "☑️", "warn": "⚠️", "stop": "⛔",
    "no_entry": "🚫", "sparkle": "✨", "four_star": "✨", "fire": "🔥",
    "bolt": "⚡", "star": "⭐", "glow_star": "🌟", "party": "🎉", "rocket": "🚀",
    "crown": "👑", "person": "👤", "people": "👥", "muscle": "💪", "pray": "🙏",
    "ear": "👂", "thumbs_up": "👍", "down_finger": "👇", "boots": "👢", "sleep": "😴",
    "speaker": "📢", "link": "🔗", "memo": "📝", "clipboard": "📋", "pin": "📌",
    "speech": "💬", "thought": "💭", "envelope": "📩", "mailbox": "📭",
    "outbox": "📤", "inbox": "📥", "scroll": "📜", "books": "📚", "tag": "🏷️",
    "id_card": "🆔",
    "handshake": "🤝", "game": "🎮", "mobile": "📱", "pc": "💻", "calendar": "📅",
    "music": "🎵", "heart": "❤️", "clover": "🍀",
    "sunrise": "🌅", "moon": "🌙", "clock": "⏰",
    "chart": "📊", "chart_up": "📈", "question": "❓", "search": "🔍", "bulb": "💡",
    "video": "📹", "clapper": "🎬",
    "save": "💾", "test": "🧪", "lock": "🔐", "wrench": "🔧", "refresh": "🔄",
    "package": "📦", "cards": "🗂", "down_double": "⏬", "ten": "🔟",
    "medal_gold": "🥇", "medal_silver": "🥈", "medal_bronze": "🥉",
}


def pe(key: str) -> str:
    """Premium Emoji helper for message text (use with ``parse_mode="HTML"``).

    Returns ``<tg-emoji emoji-id='...'>fallback</tg-emoji>`` if a premium ID is
    configured for ``key``, otherwise just the plain unicode fallback. Bot owner
    must have Telegram Premium for the custom emoji to render for end users.

    NOTE: Inline-button labels do NOT parse HTML, so ``_btn_text`` strips any
    ``<tg-emoji>`` wrapper down to its fallback before the label is shown.
    """
    fallback = _TEXT_EMOJI_FALLBACK.get(key, "")
    eid = TEXT_EMOJI_IDS.get(key, "")
    if eid:
        return f"<tg-emoji emoji-id='{eid}'>{fallback or '⭐'}</tg-emoji>"
    return fallback


# ========== VIDEO FILES FROM REPLIT ==========
GOOD_MORNING_VIDEO_FILE = "morning.mp4"
GOOD_NIGHT_VIDEO_FILE = "night.mp4"
VIDEO_FALLBACK_TEXT = True

# Telegram file_ids for morning/night videos, persisted in MongoDB so the
# bot can re-send the same video after a restart even if the local .mp4
# is no longer on disk. Key is the logical filename (e.g. "morning.mp4").
video_file_ids: Dict[str, str] = {}

# Store active invite links
active_invite_links: Dict[int, dict] = {}  # user_id -> {invite_link, created_at}

# Myanmar Timezone
MYANMAR_TZ = pytz.timezone('Asia/Yangon')

# Store pending applications for deny reason
pending_deny: Dict[int, dict] = {}

# Active user tracking
active_users: Dict[int, Dict] = {}
last_active_reset = datetime.now(MYANMAR_TZ)

# Track if scheduler is running
scheduler_running = False

# Name tag warnings (user_id -> {warned_at, full_name, username})
name_warnings: Dict[int, Dict] = {}

# Per-chat filters (chat_id -> {keyword_lower -> reply_text})
chat_filters: Dict[int, Dict[str, str]] = {}

# ========== ANTI-SPAM CONFIG ==========
SPAM_THRESHOLD = 10      # messages
SPAM_WINDOW_SEC = 30     # within this many seconds
SPAM_IGNORE_MIN = 10     # ignore for this many minutes

# Sliding window of recent message timestamps per user
recent_messages: Dict[int, deque] = {}

# Spam ignore list (user_id -> until datetime)
spam_ignored: Dict[int, datetime] = {}

# ========== APPLICATION TRACKING ==========
# app_id (str) -> {user_id, type, status, decided_by_id, decided_by_name, fdr_msg_id, ldr_msg_id, created_at, base_text}
applications: Dict[str, Dict] = {}
# user_id -> set of app_ids that are still pending
user_pending_apps: Dict[int, set] = {}
# user_id -> datetime of most recent submission
user_last_submission: Dict[int, datetime] = {}

MAX_PENDING_APPS = 3
HIDE_CLAN_JOIN_HOURS = 24

# ========== BROADCAST TARGETS ==========
# Every chat the bot has interacted with: group ids (negative) + private user ids (positive)
bot_member_chats: Set[int] = set()
# Group-only metadata for diagnostics
bot_groups: Dict[int, Dict] = {}

def remember_chat(chat) -> None:
    try:
        cid = chat.id
        ctype = getattr(chat, 'type', '')
        if ctype in ('group', 'supergroup'):
            bot_member_chats.add(cid)
            bot_groups[cid] = {'title': getattr(chat, 'title', '') or '', 'type': ctype}
        elif ctype == 'private':
            bot_member_chats.add(cid)
        elif ctype == 'channel':
            bot_member_chats.add(cid)
            bot_groups[cid] = {'title': getattr(chat, 'title', '') or '', 'type': ctype}
    except Exception:
        pass

# ========== MENTION SYSTEM CONFIG ==========
MENTION_BATCH_SIZE = 5
MENTION_BATCH_SLEEP = 1.5
MENTION_MAX_USERS = 50
MENTION_COOLDOWN_MINUTES = 30
MENTION_ONLY_ACTIVE = False
ALLOWED_MENTION_USERS: List[int] = []

# user_id -> last @all usage datetime
last_all_usage: Dict[int, datetime] = {}
# chat_id -> {'last_updated': datetime, 'members': Dict[int, {'username','full_name','is_bot'}]}
group_members_cache: Dict[int, Dict] = {}

# ========== LOGGING SETUP ==========
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ========== BOT INITIALIZATION ==========
storage = MemoryStorage()
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=storage)

@dp.errors()
async def global_error_handler(event):
    """Swallow harmless Telegram edit/callback races so they don't spam the
    logs as ERROR-level tracebacks.

    These three are routine and never indicate a real bug:
      - "message is not modified"  (user double-clicked an inline button so we
        try to edit the message to the exact same content it already has)
      - "query is too old"         (callback answered after Telegram's 15s
        window — usually because of a slow round-trip)
      - "message to edit not found" (the message was already deleted)
    """
    exc = event.exception
    msg = str(exc)
    if isinstance(exc, TelegramBadRequest) and (
        "message is not modified" in msg
        or "query is too old" in msg
        or "message to edit not found" in msg
        or "MESSAGE_ID_INVALID" in msg
    ):
        logger.debug(f"Ignored benign Telegram race: {msg}")
        return True  # mark as handled so aiogram doesn't log a traceback
    # Unknown error — log with full traceback so we can find the source.
    logger.error(f"Unhandled update error: {exc}", exc_info=True)
    return False


@dp.update.outer_middleware()
async def chat_tracker_middleware(handler, event, data):
    try:
        msg = getattr(event, 'message', None) or getattr(event, 'edited_message', None) or getattr(event, 'channel_post', None)
        if msg and getattr(msg, 'chat', None):
            remember_chat(msg.chat)
        cb = getattr(event, 'callback_query', None)
        if cb and cb.message and cb.message.chat:
            remember_chat(cb.message.chat)
        my_cm = getattr(event, 'my_chat_member', None)
        if my_cm and my_cm.chat:
            new_status = getattr(my_cm.new_chat_member, 'status', '') if my_cm.new_chat_member else ''
            if new_status in ('left', 'kicked'):
                bot_member_chats.discard(my_cm.chat.id)
                bot_groups.pop(my_cm.chat.id, None)
            else:
                remember_chat(my_cm.chat)
    except Exception as e:
        logger.warning(f"chat_tracker_middleware error: {e}")
    return await handler(event, data)

# ========== DATA STORAGE ==========
user_forms: Dict[int, dict] = {}
temp_form_data: Dict[int, dict] = {}
collab_requests: Dict[int, dict] = {}

# ========== FSM STATES ==========
class FormStates(StatesGroup):
    asking_telegram = State()
    asking_tiktok = State()
    asking_age = State()
    asking_generation = State()
    asking_device = State()
    asking_active = State()
    asking_roblox = State()
    waiting_for_form_confirmation = State()
    waiting_for_rules_confirmation = State()
    waiting_for_name_validation = State()

class CollabStates(StatesGroup):
    asking_clan_name = State()
    asking_content = State()
    waiting_for_confirmation = State()

class DenyReasonStates(StatesGroup):
    waiting_for_clan_deny_reason = State()
    waiting_for_collab_deny_reason = State()

class VideoUploadStates(StatesGroup):
    waiting_morning_video = State()
    waiting_night_video = State()

# ========== HELPER FUNCTIONS ==========

async def is_user_member(user_id: int) -> bool:
    """Check if user has joined the required channel"""
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_USERNAME, user_id=user_id)
        return member.status in ['member', 'administrator', 'creator']
    except Exception as e:
        logger.error(f"Error checking membership for {user_id}: {e}")
        return False

def escape_markdown(text: str) -> str:
    """Escape special characters for Markdown"""
    special_chars = ['_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']
    for char in special_chars:
        text = text.replace(char, f'\\{char}')
    return text

def get_channel_check_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('speaker')} Join Channel", "join_channel"), url=CHANNEL_LINK,
        style="primary", icon_custom_emoji_id=_emoji("join_channel"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('check')} I Have Joined", "joined"), callback_data="check_joined",
        style="success", icon_custom_emoji_id=_emoji("joined"),
    ))
    builder.adjust(1)
    return builder.as_markup()

def should_show_clan_join(user_id: Optional[int]) -> bool:
    if user_id is None:
        return True
    pending = user_pending_apps.get(user_id)
    if not pending:
        return True
    last_sub = user_last_submission.get(user_id)
    if last_sub is None:
        return True
    elapsed = (datetime.now(MYANMAR_TZ) - last_sub).total_seconds()
    if elapsed >= HIDE_CLAN_JOIN_HOURS * 3600:
        return True
    return False

def get_main_menu_keyboard(user_id: Optional[int] = None) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if should_show_clan_join(user_id):
        builder.add(InlineKeyboardButton(
            text=_btn_text(f"{pe('game')} Clan Join", "clan_join"), callback_data="clan_join",
            style="primary", icon_custom_emoji_id=_emoji("clan_join"),
        ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('handshake')} For Collab", "collab"), callback_data="for_collab",
        style="primary", icon_custom_emoji_id=_emoji("collab"),
    ))
    builder.adjust(1)
    return builder.as_markup()

def get_confirmation_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('check')} Confirm Form", "confirm"), callback_data="confirm_form",
        style="success", icon_custom_emoji_id=_emoji("confirm"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('cross')} Cancel", "cancel"), callback_data="cancel_form",
        style="danger", icon_custom_emoji_id=_emoji("cancel"),
    ))
    builder.adjust(2)
    return builder.as_markup()

def get_rules_confirmation_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(
        text=_btn_text("လိုက်နာနိုင်ပါတယ်", "rules_ok"), callback_data="confirm_rules",
        style="success", icon_custom_emoji_id=_emoji("rules_ok"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('cross')} မလိုက်နာနိုင်ပါ", "rules_no"), callback_data="cancel_rules",
        style="danger", icon_custom_emoji_id=_emoji("rules_no"),
    ))
    builder.adjust(1)
    return builder.as_markup()

def get_admin_decision_keyboard(target, request_type: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('check')} APPROVE {pe('check')}", "approve"), callback_data=f"approve_{request_type}_{target}",
        style="success", icon_custom_emoji_id=_emoji("approve"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('cross')} DENY {pe('cross')}", "deny"), callback_data=f"deny_{request_type}_{target}",
        style="danger", icon_custom_emoji_id=_emoji("deny"),
    ))
    builder.adjust(2)
    return builder.as_markup()

def get_resolved_keyboard(label: str, status: str = "approved") -> InlineKeyboardMarkup:
    """Render the post-decision (final) button.

    Picks button color + premium icon from ``status`` so both admins see a
    coloured, emoji-tagged outcome instead of a plain grey button.
    """
    builder = InlineKeyboardBuilder()
    is_approved = (status == "approved")
    emoji_key = "approve" if is_approved else "deny"
    btn_style = "success" if is_approved else "danger"
    builder.add(InlineKeyboardButton(
        text=_btn_text(label, emoji_key),
        callback_data="noop_resolved",
        style=btn_style,
        icon_custom_emoji_id=_emoji(emoji_key),
    ))
    builder.adjust(1)
    return builder.as_markup()

def get_cancel_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('cross')} Cancel & Reapply", "cancel"), callback_data="cancel_reapply",
        style="danger", icon_custom_emoji_id=_emoji("cancel"),
    ))
    builder.adjust(1)
    return builder.as_markup()

def get_collab_confirmation_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('check')} Confirm Collab", "confirm"), callback_data="confirm_collab",
        style="success", icon_custom_emoji_id=_emoji("confirm"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('cross')} Cancel", "cancel"), callback_data="cancel_collab",
        style="danger", icon_custom_emoji_id=_emoji("cancel"),
    ))
    builder.adjust(2)
    return builder.as_markup()

def get_name_validation_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('check')} Yes, I have Vx/vx", "name_yes"), callback_data="name_has_vx",
        style="success", icon_custom_emoji_id=_emoji("name_yes"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('cross')} No, I need to add it", "name_no"), callback_data="name_needs_vx",
        style="danger", icon_custom_emoji_id=_emoji("name_no"),
    ))
    builder.adjust(1)
    return builder.as_markup()

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

def get_admin_name(user_id: int) -> str:
    if user_id == FDR_USER_ID:
        return FDR_USERNAME
    elif user_id == LDR_USER_ID:
        return LDR_USERNAME
    return "Unknown Admin"

VALID_NAME_TAGS_LOWER = ('vx', 'tz')
VALID_NAME_TAGS_RAW = ('သန်းဇော်',)

def validate_vx_name(username: str) -> bool:
    raw = username or ""
    name_lower = raw.lower()
    if any(tag in name_lower for tag in VALID_NAME_TAGS_LOWER):
        return True
    if any(tag in raw for tag in VALID_NAME_TAGS_RAW):
        return True
    return False

def has_valid_name_tag(name: str) -> bool:
    raw = name or ""
    n = raw.lower()
    if any(tag in n for tag in VALID_NAME_TAGS_LOWER):
        return True
    if any(tag in raw for tag in VALID_NAME_TAGS_RAW):
        return True
    return False

def check_video_file_exists(filename: str) -> bool:
    """A video is considered available if either a Telegram file_id was
    persisted in MongoDB OR the local .mp4 file is on disk."""
    if video_file_ids.get(filename):
        return True
    return os.path.exists(filename)

def create_application_preview(form_data: dict) -> str:
    # User-typed fields must be HTML-escaped before being inserted into a
    # message that we send with parse_mode="HTML". Otherwise a username that
    # contains '<', '>' or '&' (or any partial tag) makes Telegram reject the
    # whole message with "Bad Request: ENTITY_TEXT_INVALID".
    def _safe(key: str) -> str:
        return html.escape(str(form_data.get(key, 'Not provided')))

    preview = f"""
╔═══════════════════════════════╗
║     {pe('four_star')} VX CLAN APPLICATION {pe('four_star')}     ║
╚═══════════════════════════════╝

{pe('mobile')} Telegram : {_safe('telegram')}
{pe('music')} TikTok   : {_safe('tiktok')}
{pe('calendar')} Age      : {_safe('age')}
{pe('glow_star')} Generation: {_safe('generation')}
{pe('pc')} Device   : {_safe('device')}
{pe('bolt')} Active   : {_safe('active')}
{pe('game')} Roblox   : {_safe('roblox')}

╔═══════════════════════════════╗
║    {pe('sparkle')} VX Clan Member {pe('tick')} {pe('sparkle')}       ║
╚═══════════════════════════════╝
"""
    return preview.strip()

def get_rules_text() -> str:
    return f"""
{pe('warn')} <b>Dictatorship ကိုအသုံးပြုနေတဲ့ ကလန်ဖြစ်တာမို့ သေချာမှ လာပါ</b> {pe('warn')}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{pe('scroll')} <b>VIXENS CLAN RULES</b> {pe('scroll')}

1️⃣ Leader နဲ့ Admin တွေကို အမြဲလေးစားရမယ် {pe('pray')}

2️⃣ Ldr နဲ့ Admin စကားကို နားထောင်ရမယ် {pe('ear')}

3️⃣ Active ဖြစ်ရမယ်၊ မဖြစ်ရင် Kick {pe('bolt')}

4️⃣ Toxic မဖြစ်ရ၊ Over မလုပ်ရ {pe('no_entry')}

5️⃣ Trend Join ထဲအချိန်၊ Game ထဲမှာ Ldr ပြောသလိုနေပြီး အလိုက်သိရပါမယ် {pe('game')}

6️⃣ Ldr ကို မရွဲ့ရ {pe('cross')}

7️⃣ စည်းလုံးရှိရမယ် {pe('handshake')}

8️⃣ Leader ဆုံးဖြတ်ချက်သည် အရေးကြီးဆုံးဖြစ်သည်၊ ငြင်းပိုင်ခွင့်မရှိ {pe('crown')}

9️⃣ Ldr ကို မကျေနပ်ရင် Fdr ကိုလာတိုင် {pe('envelope')}

{pe('ten')} Rule ချိုးဖောက်ရင် <b>Ban Forever</b> {pe('stop')}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{pe('question')} <b>သင်ဒီ rule တွေကို လိုက်နာနိုင်တာ သေချာပါသလား?</b>
"""

def get_name_validation_message() -> str:
    return f"""
{pe('search')} <b>NAME VALIDATION REQUIRED</b> {pe('search')}

You must have <b>Vx</b> or <b>vx</b> in your name to join VX Clan!

Example names:
{pe('check')} VxJohnDoe
{pe('check')} vx_john
{pe('check')} John_Vx
{pe('check')} VxJohn

{pe('cross')} JohnDoe (No Vx/vx)
{pe('cross')} john_doe

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Do you already have Vx/vx in your name?
"""

# ========== INVITE LINK FUNCTIONS ==========

async def generate_invite_link(user_id: int, user_name: str) -> str:
    """Generate a one-time use invite link for approved user"""
    try:
        if not INVITE_GROUP_ID:
            logger.error("INVITE_GROUP_ID is not set!")
            return None

        # Create a one-time invite link
        invite_link = await bot.create_chat_invite_link(
            chat_id=INVITE_GROUP_ID,
            member_limit=1,  # Only 1 user can join
            expire_date=None,  # No expiration
            creates_join_request=False
        )

        # Store the invite link info
        active_invite_links[user_id] = {
            'invite_link': invite_link.invite_link,
            'created_at': datetime.now(MYANMAR_TZ),
            'user_name': user_name
        }

        logger.info(f"Created invite link for user {user_id}: {invite_link.invite_link}")
        return invite_link.invite_link

    except Exception as e:
        logger.error(f"Error creating invite link: {e}")
        return None

async def revoke_invite_link(invite_link: str):
    """Revoke an invite link (optional)"""
    try:
        if not INVITE_GROUP_ID:
            return

        # Get all invite links and revoke the specific one
        links = await bot.get_chat_invite_links(INVITE_GROUP_ID)
        for link in links:
            if link.invite_link == invite_link:
                await bot.revoke_chat_invite_link(INVITE_GROUP_ID, invite_link)
                logger.info(f"Revoked invite link: {invite_link}")
                break
    except Exception as e:
        logger.error(f"Error revoking invite link: {e}")

# ========== VIDEO FUNCTIONS ==========

async def _pin_message_safely(chat_id: int, message_id: int):
    try:
        await bot.pin_chat_message(
            chat_id=chat_id,
            message_id=message_id,
            disable_notification=False
        )
        logger.info(f"📌 Pinned message {message_id} in chat {chat_id}")
    except Exception as e:
        logger.warning(f"Could not pin message {message_id} in {chat_id}: {e}")

async def send_video_with_fallback(chat_id: int, video_file: str, caption: str, parse_mode: str = "HTML", pin: bool = False):
    """Send video with fallback to text if video not found. Optionally pins the sent message.

    Resolution order:
      1. Telegram file_id stored in MongoDB (no upload needed, survives restarts).
      2. Local .mp4 file on disk.
      3. Plain text fallback.
    """
    sent = None
    file_id = video_file_ids.get(video_file)

    # Try the stored Telegram file_id first.
    if file_id:
        try:
            sent = await bot.send_video(
                chat_id=chat_id,
                video=file_id,
                caption=caption,
                parse_mode=parse_mode
            )
            logger.info(f"Video sent via stored file_id: {video_file}")
        except Exception as e:
            logger.warning(f"Stored file_id for {video_file} failed ({e}); trying local file")
            sent = None

    # Fall back to a local file if we have one.
    if sent is None and os.path.exists(video_file):
        try:
            video = FSInputFile(video_file)
            sent = await bot.send_video(
                chat_id=chat_id,
                video=video,
                caption=caption,
                parse_mode=parse_mode
            )
            # Cache the new file_id for next time so we no longer need the local file.
            try:
                if getattr(sent, 'video', None) and sent.video.file_id:
                    video_file_ids[video_file] = sent.video.file_id
                    await db.save_dict("video_file_ids", video_file_ids)
            except Exception as e:
                logger.warning(f"Could not cache file_id for {video_file}: {e}")
            logger.info(f"Video sent from local file: {video_file}")
        except Exception as e:
            logger.error(f"Error sending video {video_file}: {e}")

    # Final text fallback.
    if sent is None:
        if VIDEO_FALLBACK_TEXT:
            logger.warning(f"Video unavailable for {video_file}, sending text fallback")
            sent = await bot.send_message(chat_id, caption, parse_mode=parse_mode)
        else:
            logger.warning(f"Video file not found and text fallback disabled: {video_file}")

    if pin and sent is not None:
        await _pin_message_safely(chat_id, sent.message_id)

    return sent is not None

async def send_good_morning():
    if not AUTHORIZED_GROUP_ID:
        return

    message_text = f"""
{pe('sunrise')} <b>GOOD MORNING VX CLAN!</b> {pe('sunrise')}

{pe('sparkle')} Rise and shine, warriors! {pe('sparkle')}

Another beautiful day to:
• {pe('muscle')} Stay active
• {pe('game')} Game together
• {pe('glow_star')} Make memories

<b>May this day bring you success!</b>

━━━━━━━━━━━━━━━━━━━
#GoodMorning #VXClan
    """
    await send_video_with_fallback(AUTHORIZED_GROUP_ID, GOOD_MORNING_VIDEO_FILE, message_text, parse_mode="HTML", pin=True)

async def send_good_night():
    if not AUTHORIZED_GROUP_ID:
        return

    message_text = f"""
{pe('moon')} <b>GOOD NIGHT VX CLAN!</b> {pe('moon')}

{pe('sparkle')} Rest well, warriors! {pe('sparkle')}

Take a break and recharge:
• {pe('sleep')} Get some rest
• {pe('thought')} Dream big
• {pe('glow_star')} See you tomorrow

<b>Sleep tight and have sweet dreams!</b>

━━━━━━━━━━━━━━━━━━━
#GoodNight #VXClan
    """
    await send_video_with_fallback(AUTHORIZED_GROUP_ID, GOOD_NIGHT_VIDEO_FILE, message_text, parse_mode="HTML", pin=True)

# ========== ACTIVE USER TRACKING ==========

def is_ignored_for_spam(user_id: int) -> bool:
    until = spam_ignored.get(user_id)
    if not until:
        return False
    if datetime.now(MYANMAR_TZ) < until:
        return True
    spam_ignored.pop(user_id, None)
    return False

def register_recent_and_check_spam(user_id: int) -> bool:
    now = datetime.now(MYANMAR_TZ)
    dq = recent_messages.setdefault(user_id, deque(maxlen=SPAM_THRESHOLD * 2))
    while dq and (now - dq[0]).total_seconds() > SPAM_WINDOW_SEC:
        dq.popleft()
    dq.append(now)
    return len(dq) >= SPAM_THRESHOLD

# ========== ACTIVE USERS — ROLLING WINDOW LEADERBOARD ==========
# The leaderboard is ranked PURELY by how many messages each user sent
# in the last ACTIVITY_WINDOW_HOURS. There is no "first 10 users wins"
# locking — newer users who are currently more active automatically
# displace older, quieter users from the top-N list every time the
# leaderboard is computed.
ACTIVITY_WINDOW_HOURS = 24
ACTIVITY_WINDOW_MAX = 1000   # max timestamps stored per user (memory cap)
ACTIVE_USERS_HARD_CAP = 200  # how many users we keep tracking at once
STALE_USER_HOURS = 48        # users with zero activity for this long are dropped

def _prune_recent(dq: deque) -> int:
    """Drop timestamps older than the activity window. Return remaining count."""
    cutoff = datetime.now(MYANMAR_TZ) - timedelta(hours=ACTIVITY_WINDOW_HOURS)
    while dq and dq[0] < cutoff:
        dq.popleft()
    return len(dq)

def _recent_score(user_data: dict) -> int:
    dq = user_data.get('recent_msgs')
    if not dq:
        return 0
    return _prune_recent(dq)

def _purge_stale_users() -> int:
    """Remove users that have been silent longer than STALE_USER_HOURS."""
    cutoff = datetime.now(MYANMAR_TZ) - timedelta(hours=STALE_USER_HOURS)
    stale = [uid for uid, d in active_users.items()
             if (d.get('last_active') or datetime.min) < cutoff]
    for uid in stale:
        active_users.pop(uid, None)
    return len(stale)

def _evict_lowest_scored(needed: int = 1) -> int:
    """
    Drop the `needed` users with the lowest current recent-window score.
    This is what makes the list dynamic: a fresh, more active user can
    take a seat away from a quiet long-time user.
    """
    if needed <= 0 or not active_users:
        return 0
    scored = [
        (uid, _recent_score(d), d.get('last_active') or datetime.min)
        for uid, d in active_users.items()
    ]
    # lowest recent score first; tie-break on oldest last_active
    scored.sort(key=lambda x: (x[1], x[2]))
    removed = 0
    for uid, _, _ in scored[:needed]:
        active_users.pop(uid, None)
        removed += 1
    return removed

def _evict_inactive_if_needed():
    """Keep total tracked users under the hard cap by dropping the quietest."""
    overflow = len(active_users) - ACTIVE_USERS_HARD_CAP
    if overflow > 0:
        _evict_lowest_scored(overflow)

def track_user_activity(user_id: int, username: str, full_name: str) -> str:
    """Returns: 'ok', 'ignored', or 'spam_triggered'.

    Admins (FDR/LDR) are tracked just like everyone else so they show up
    on the leaderboard purely based on how active they actually are.
    Spam protection is skipped for admins so their bursts don't get them
    silenced.
    """
    is_admin_user = user_id in ADMIN_IDS

    if not is_admin_user:
        if is_ignored_for_spam(user_id):
            return 'ignored'

        if register_recent_and_check_spam(user_id):
            spam_ignored[user_id] = datetime.now(MYANMAR_TZ) + timedelta(minutes=SPAM_IGNORE_MIN)
            recent_messages.pop(user_id, None)
            return 'spam_triggered'

    now = datetime.now(MYANMAR_TZ)

    if user_id not in active_users:
        # If we're full, kick out the least-active user FIRST so the new
        # (potentially more active) user gets a fair shot at the leaderboard.
        if len(active_users) >= ACTIVE_USERS_HARD_CAP:
            _purge_stale_users()
            if len(active_users) >= ACTIVE_USERS_HARD_CAP:
                _evict_lowest_scored(1)
        active_users[user_id] = {
            'username': username or "Unknown",
            'full_name': full_name,
            'message_count': 1,
            'first_seen': now,
            'last_active': now,
            'recent_msgs': deque([now], maxlen=ACTIVITY_WINDOW_MAX),
        }
    else:
        u = active_users[user_id]
        u['message_count'] += 1
        u['last_active'] = now
        dq = u.get('recent_msgs')
        if dq is None:
            dq = deque(maxlen=ACTIVITY_WINDOW_MAX)
            u['recent_msgs'] = dq
        dq.append(now)
        _prune_recent(dq)
        if username:
            u['username'] = username
        if full_name:
            u['full_name'] = full_name
    return 'ok'

def get_top_active_users(limit: int = 10) -> list:
    """
    Top users ranked PURELY by RECENT activity (last ACTIVITY_WINDOW_HOURS).
    Lifetime totals never affect the ranking, so a brand-new user who is
    chatting a lot right now will out-rank a long-time user who has gone
    quiet. The list is recomputed from scratch every call, so any user
    already on it is replaced the moment someone else becomes more active.
    Returns list of (user_id, data_dict) where data_dict also has 'recent_count'.
    """
    # Drop fully-stale users so they cannot block newcomers.
    _purge_stale_users()

    scored = []
    for uid, data in active_users.items():
        score = _recent_score(data)
        if score <= 0:
            continue
        # last_active is only a tie-breaker, NOT the primary sort key.
        scored.append((uid, data, score, data.get('last_active') or datetime.min))
    scored.sort(key=lambda x: (x[2], x[3]), reverse=True)
    out = []
    for uid, data, score, _ in scored[:limit]:
        enriched = dict(data)
        enriched['recent_count'] = score
        out.append((uid, enriched))
    return out

async def _fetch_live_user_profile(user_id: int) -> Optional[Dict[str, str]]:
    """Fetch the user's CURRENT display name + username from Telegram.

    Tries the authorized group first (so we get the in-group display name)
    and then falls back to a direct chat lookup.
    """
    # In-group lookup
    try:
        if AUTHORIZED_GROUP_ID:
            m = await bot.get_chat_member(AUTHORIZED_GROUP_ID, user_id)
            u = getattr(m, 'user', None)
            if u:
                full = (u.full_name or u.first_name or "").strip()
                return {
                    'full_name': full or "User",
                    'username': u.username or "",
                }
    except Exception as e:
        logger.debug(f"get_chat_member({user_id}) failed: {e}")

    # Direct chat lookup
    try:
        c = await bot.get_chat(user_id)
        full = (getattr(c, 'full_name', None) or getattr(c, 'first_name', None) or "").strip()
        return {
            'full_name': full or "User",
            'username': getattr(c, 'username', '') or "",
        }
    except Exception as e:
        logger.debug(f"get_chat({user_id}) failed: {e}")

    return None


async def send_active_users_report():
    if not AUTHORIZED_GROUP_ID:
        return

    top_users = get_top_active_users(10)

    # Refresh display names live for everyone on the leaderboard so the
    # hourly report always shows the user's CURRENT Telegram name (and
    # picks up any in-between rename).
    refreshed_top: list = []
    for uid, data in top_users:
        live = await _fetch_live_user_profile(uid)
        if live:
            data['full_name'] = live['full_name']
            data['username'] = live['username']
            cached = active_users.get(uid)
            if isinstance(cached, dict):
                cached['full_name'] = live['full_name']
                cached['username'] = live['username']
        refreshed_top.append((uid, data))

    if not refreshed_top:
        report = (
            f"{pe('chart')} <b>TOP 10 ACTIVE USERS</b> {pe('chart')}\n"
            f"<i>Last {ACTIVITY_WINDOW_HOURS}h activity</i>\n"
            "━━━━━━━━━━━━━━━━━━━\n"
            f"{pe('chart')} No activity data yet — send some messages to get started!"
        )
        try:
            await bot.send_message(
                AUTHORIZED_GROUP_ID, report,
                parse_mode="HTML", disable_web_page_preview=True,
            )
        except Exception as e:
            logger.error(f"Failed to send active users report: {e}")
        return

    report = (
        f"{pe('chart')} <b>TOP {len(refreshed_top)} ACTIVE USERS</b> {pe('chart')}\n"
        f"<i>Last {ACTIVITY_WINDOW_HOURS}h activity (live ranking)</i>\n"
        f"━━━━━━━━━━━━━━━━━━━\n\n"
    )

    for idx, (user_id, data) in enumerate(refreshed_top, 1):
        medal = f"{pe('medal_gold')}" if idx == 1 else f"{pe('medal_silver')}" if idx == 2 else f"{pe('medal_bronze')}" if idx == 3 else f"{pe('pin')}"
        safe_name = html.escape(data.get('full_name') or "User")
        safe_username = html.escape(data.get('username') or "NoUsername")
        mention = f'<a href="tg://user?id={user_id}">{safe_name}</a>'
        recent = data.get('recent_count', 0)
        total = data.get('message_count', recent)
        report += f"{medal} #{idx} {mention}\n"
        report += f"   {pe('speech')} Recent: <code>{recent}</code>  •  Total: <code>{total}</code>\n"
        report += f"   {pe('id_card')} @{safe_username}\n\n"

    report += f"━━━━━━━━━━━━━━━━━━━\n{pe('sparkle')} Keep up the activity! {pe('sparkle')}"

    try:
        await bot.send_message(
            AUTHORIZED_GROUP_ID,
            report,
            parse_mode="HTML",
            disable_web_page_preview=True
        )
    except Exception as e:
        logger.error(f"Failed to send active users report: {e}")

async def reset_daily_activity():
    global active_users
    active_users = {}
    logger.info("Daily activity reset")

# ========== SCHEDULER ==========

async def run_scheduler():
    global scheduler_running

    if scheduler_running:
        return

    scheduler_running = True
    logger.info("Scheduler started")

    last_active_report = None
    last_name_check = None

    while scheduler_running:
        try:
            now = datetime.now(MYANMAR_TZ)

            if now.hour == 7 and now.minute == 0 and now.second < 30:
                logger.info("⏰ Triggering Good Morning message")
                await send_good_morning()
                await asyncio.sleep(60)

            if now.hour == 22 and now.minute == 30 and now.second < 30:
                logger.info("⏰ Triggering Good Night message")
                await send_good_night()
                await asyncio.sleep(60)

            if last_active_report is None or (now - last_active_report).seconds >= 3600:
                if AUTHORIZED_GROUP_ID:
                    logger.info("⏰ Sending hourly active users report")
                    await send_active_users_report()
                    last_active_report = now
                    await asyncio.sleep(30)

            if last_name_check is None or (now - last_name_check).seconds >= 600:
                if AUTHORIZED_GROUP_ID and name_warnings:
                    logger.info(f"🔍 Checking {len(name_warnings)} pending name-tag warnings")
                    await check_and_kick_untagged_users()
                last_name_check = now

            if now.hour == 0 and now.minute == 0 and now.second < 30:
                await reset_daily_activity()
                await asyncio.sleep(60)

            await asyncio.sleep(1)

        except Exception as e:
            logger.error(f"Scheduler error: {e}")
            await asyncio.sleep(10)

# ========== START COMMAND ==========

@dp.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    user_id = message.from_user.id
    await state.clear()

    if user_id == FDR_USER_ID:
        await message.answer(
            f"{pe('crown')} Welcome FDR Admin @{FDR_USERNAME}! {pe('crown')}\n\n"
            f"{pe('check')} You can APPROVE or DENY applications.\n"
            f"{pe('check')} When denying, you can provide a reason.\n\n"
            f"Use /help to see available commands.",
            parse_mode="HTML",
        )
    elif user_id == LDR_USER_ID:
        await message.answer(
            f"{pe('star')} Welcome LDR Admin @{LDR_USERNAME}! {pe('star')}\n\n"
            f"{pe('check')} You can also APPROVE or DENY applications.\n"
            f"{pe('check')} When denying, you can provide a reason.\n\n"
            f"Use /help to see available commands.",
            parse_mode="HTML",
        )

    if await is_user_member(user_id):
        welcome_text = (
            f"\n{pe('sparkle')} WELCOME TO VX CLAN BOT {pe('sparkle')}\n\n"
            f"{pe('game')} Your one-stop bot for:\n"
            f"• Joining VX Clan\n"
            f"• Collaboration requests\n"
            f"• Clan updates\n\n"
            f"{pe('check')} Channel verification successful!\n\n"
            f"{pe('down_finger')} Choose an option below:\n"
        )
        await message.answer(
            welcome_text,
            reply_markup=get_main_menu_keyboard(user_id),
            parse_mode="HTML",
        )
    else:
        join_text = (
            f"\n{pe('sparkle')} WELCOME TO VX CLAN BOT {pe('sparkle')}\n\n"
            f"{pe('crown')} Ldr - @Chukiechukie_1\n"
            f"{pe('star')} Fdr - @NgaSweeT\n\n"
            f"{pe('lock')} IMPORTANT: You must join our channel before using this bot!\n\n"
            f"Please click the button below to join, then click \"I Have Joined\".\n"
        )
        await message.answer(
            join_text,
            reply_markup=get_channel_check_keyboard(),
            parse_mode="HTML",
        )

# ========== CHANNEL VERIFICATION ==========

@dp.callback_query(F.data == "check_joined")
async def check_channel_join(callback: CallbackQuery):
    user_id = callback.from_user.id

    if await is_user_member(user_id):
        welcome_text = (
            f"\n{pe('check')} VERIFICATION SUCCESSFUL! {pe('check')}\n\n"
            f"{pe('sparkle')} WELCOME TO VX CLAN BOT {pe('sparkle')}\n\n"
            f"{pe('game')} Your one-stop bot for:\n"
            f"• Joining VX Clan\n"
            f"• Collaboration requests\n"
            f"• Clan updates\n\n"
            f"{pe('down_finger')} Choose an option below:\n"
        )
        await callback.message.edit_text(
            welcome_text,
            reply_markup=get_main_menu_keyboard(user_id),
            parse_mode="HTML",
        )
        await callback.answer("✅ Channel verified! You can now use the bot.")
    else:
        await callback.answer("❌ You haven't joined the channel yet! Please join first.", show_alert=True)

# ========== CLAN JOIN ==========

@dp.callback_query(F.data == "clan_join")
async def clan_join_handler(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id

    if not await is_user_member(user_id):
        await callback.answer("❌ Please join our channel first!", show_alert=True)
        return

    tg_name = callback.from_user.full_name or ""
    if not validate_vx_name(tg_name):
        warning_text = (
            f"{pe('warn')} <b>Vx/vx Required in Your Name</b> {pe('warn')}\n\n"
            "Your Telegram <b>Name</b> must contain <b>Vx</b> or <b>vx</b> "
            "before you can apply to VX Clan.\n\n"
            f"Your current name: {html.escape(tg_name) if tg_name else 'No Name'}\n\n"
            "<b>How to add it:</b>\n"
            "1️⃣ Open Telegram Settings\n"
            "2️⃣ Tap on your <b>Name</b> (Edit Profile → First Name / Last Name)\n"
            "3️⃣ Add <b>Vx</b> or <b>vx</b> to your name\n"
            "4️⃣ Save changes\n\n"
            f"{pe('check')} <b>Example names:</b>\n"
            "• Vx John\n"
            "• vx_john\n"
            "• John Vx\n\n"
            "After updating your name, press /start to begin again."
        )
        try:
            await callback.message.edit_text(
                warning_text,
                parse_mode="HTML",
                reply_markup=get_main_menu_keyboard(user_id)
            )
        except TelegramBadRequest as e:
            if "message is not modified" not in str(e):
                raise
        await callback.answer("❌ Add Vx/vx to your username first!", show_alert=True)
        await state.clear()
        return

    await callback.message.edit_text(
        f"{pe('memo')} Let's start your application!\n\n"
        "Please answer the following questions.\n"
        "You can type /cancel at any time to stop.\n\n"
        "━━━━━━━━━━━━━━━━━━━\n\n"
        f"{pe('question')} What is your Telegram username?\n\n"
        "Example: @yourusername", 
    parse_mode="HTML")
    await state.set_state(FormStates.asking_telegram)
    await callback.answer()

@dp.message(Command("cancel"))
async def cancel_form(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is not None:
        await state.clear()
        await message.answer(f"{pe('cross')} Form cancelled.\n\nYou can start over with /start", reply_markup=get_main_menu_keyboard(message.from_user.id), parse_mode="HTML")
    else:
        await message.answer("No active form to cancel.", parse_mode="HTML")

# ========== FORM QUESTIONS ==========

@dp.message(FormStates.asking_telegram)
async def ask_tiktok(message: Message, state: FSMContext):
    telegram = message.text.strip()
    if not telegram.startswith('@'):
        telegram = '@' + telegram
    await state.update_data(telegram=telegram)
    await message.answer(f"{pe('question')} What is your TikTok username?\n\nExample: @tiktokuser", parse_mode="HTML")
    await state.set_state(FormStates.asking_tiktok)

@dp.message(FormStates.asking_tiktok)
async def ask_age(message: Message, state: FSMContext):
    tiktok = message.text.strip()
    if not tiktok.startswith('@'):
        tiktok = '@' + tiktok
    await state.update_data(tiktok=tiktok)
    await message.answer(f"{pe('question')} What is your age?\n\nExample: 18", parse_mode="HTML")
    await state.set_state(FormStates.asking_age)

@dp.message(FormStates.asking_age)
async def ask_generation(message: Message, state: FSMContext):
    age = message.text.strip()
    if not age.isdigit():
        await message.answer(f"{pe('cross')} Please enter a valid number for age.\n\nExample: 18", parse_mode="HTML")
        return
    await state.update_data(age=age)
    await message.answer(f"{pe('question')} What is your generation?\n\nExamples: Gen Z, Gen Alpha, Millennial, Gen X", parse_mode="HTML")
    await state.set_state(FormStates.asking_generation)

@dp.message(FormStates.asking_generation)
async def ask_device(message: Message, state: FSMContext):
    generation = message.text.strip()
    await state.update_data(generation=generation)

    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('mobile')} Mobile", "device_mobile"), callback_data="device_mobile",
        style="primary", icon_custom_emoji_id=_emoji("device_mobile"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('pc')} PC", "device_pc"), callback_data="device_pc",
        style="primary", icon_custom_emoji_id=_emoji("device_pc"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('game')} Both", "device_both"), callback_data="device_both",
        style="primary", icon_custom_emoji_id=_emoji("device_both"),
    ))
    builder.adjust(2)

    await message.answer(f"{pe('question')} What device do you play on?\n\nPlease select one:", reply_markup=builder.as_markup(), parse_mode="HTML")
    await state.set_state(FormStates.asking_device)

@dp.callback_query(F.data.startswith("device_"))
async def ask_active(callback: CallbackQuery, state: FSMContext):
    device_map = {
        "device_mobile": "Mobile",
        "device_pc": "PC",
        "device_both": "Both"
    }
    device = device_map.get(callback.data, "Mobile")
    await state.update_data(device=device)

    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('fire')} Daily (5+ hrs)", "active_daily"), callback_data="active_daily",
        style="success", icon_custom_emoji_id=_emoji("active_daily"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('star')} Often (3-5 hrs)", "active_often"), callback_data="active_often",
        style="primary", icon_custom_emoji_id=_emoji("active_often"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('moon')} Casual (1-3 hrs)", "active_casual"), callback_data="active_casual",
        style="primary", icon_custom_emoji_id=_emoji("active_casual"),
    ))
    builder.add(InlineKeyboardButton(
        text=_btn_text(f"{pe('calendar')} Weekend only", "active_weekend"), callback_data="active_weekend",
        style="primary", icon_custom_emoji_id=_emoji("active_weekend"),
    ))
    builder.adjust(1)

    await callback.message.edit_text(f"{pe('question')} How active are you?\n\nPlease select your activity level:", reply_markup=builder.as_markup(), parse_mode="HTML")
    await state.set_state(FormStates.asking_active)
    await callback.answer()

@dp.callback_query(F.data.startswith("active_"))
async def ask_roblox(callback: CallbackQuery, state: FSMContext):
    active_map = {
        "active_daily": "Daily (5+ hours)",
        "active_often": "Often (3-5 hours)",
        "active_casual": "Casual (1-3 hours)",
        "active_weekend": "Weekend only"
    }
    active = active_map.get(callback.data, "Daily")
    await state.update_data(active=active)

    await callback.message.edit_text(f"{pe('question')} What is your Roblox username?\n\nExample: @robloxuser or just the username", parse_mode="HTML")
    await state.set_state(FormStates.asking_roblox)
    await callback.answer()

@dp.message(FormStates.asking_roblox)
async def check_name_validation(message: Message, state: FSMContext):
    roblox = message.text.strip()
    if not roblox.startswith('@'):
        roblox = '@' + roblox
    await state.update_data(roblox=roblox)

    user_data = await state.get_data()
    telegram_display_name = message.from_user.full_name or ""

    if not validate_vx_name(telegram_display_name):
        temp_data = await state.get_data()
        temp_data['user_id'] = message.from_user.id
        temp_data['username'] = message.from_user.username or "NoUsername"
        temp_data['full_name'] = message.from_user.full_name
        temp_data['timestamp'] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        temp_form_data[message.from_user.id] = temp_data

        await message.answer(
            get_name_validation_message(),
            reply_markup=get_name_validation_keyboard(),
            parse_mode="HTML"
        )
        await state.set_state(FormStates.waiting_for_name_validation)
    else:
        form_data = await state.get_data()
        form_data['user_id'] = message.from_user.id
        form_data['username'] = message.from_user.username or "NoUsername"
        form_data['full_name'] = message.from_user.full_name
        form_data['timestamp'] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        temp_form_data[message.from_user.id] = form_data
        preview = create_application_preview(form_data)

        await message.answer(
            f"{pe('clipboard')} Please review your application:\n\n{preview}\n\n{pe('question')} Is this information correct?",
            reply_markup=get_confirmation_keyboard(), 
        parse_mode="HTML")
        await state.set_state(FormStates.waiting_for_form_confirmation)

# ========== NAME VALIDATION HANDLERS ==========

@dp.callback_query(F.data == "name_has_vx")
async def name_has_vx(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id

    if user_id not in temp_form_data:
        await callback.answer("❌ Form not found! Please start over.", show_alert=True)
        await state.clear()
        return

    form_data = temp_form_data[user_id]
    preview = create_application_preview(form_data)

    await callback.message.edit_text(
        f"{pe('check')} Great! Your name has Vx/vx.\n\n{pe('clipboard')} Please review your application:\n\n{preview}\n\n{pe('question')} Is this information correct?",
        reply_markup=get_confirmation_keyboard(), 
    parse_mode="HTML")
    await state.set_state(FormStates.waiting_for_form_confirmation)
    await callback.answer()

@dp.callback_query(F.data == "name_needs_vx")
async def name_needs_vx(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id

    if user_id in temp_form_data:
        del temp_form_data[user_id]

    await callback.message.edit_text(
        f"{pe('warn')} <b>Action Required</b> {pe('warn')}\n\n"
        "You need to add <b>Vx</b> or <b>vx</b> to your Telegram username before applying!\n\n"
        "<b>How to change your username:</b>\n"
        "1️⃣ Go to Telegram Settings\n"
        "2️⃣ Tap on Username\n"
        "3️⃣ Add 'Vx' or 'vx' to your username\n"
        "4️⃣ Save changes\n\n"
        f"{pe('check')} <b>Example usernames:</b>\n"
        "• @VxJohnDoe\n"
        "• @vx_john\n"
        "• @John_Vx\n\n"
        "After changing your username, please use /start to begin again.\n\n"
        f"{pe('link')} <b>Join our channel for updates:</b>\n{CHANNEL_LINK}",
        parse_mode="HTML",
        reply_markup=get_main_menu_keyboard(callback.from_user.id)
    )
    await state.clear()
    await callback.answer()

# ========== CONFIRMATIONS ==========

@dp.callback_query(F.data == "confirm_form")
async def confirm_form_first(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id not in temp_form_data:
        await callback.answer("❌ Form not found! Please start over.", show_alert=True)
        await state.clear()
        return

    user_forms[user_id] = temp_form_data[user_id]
    del temp_form_data[user_id]

    await callback.message.edit_text(get_rules_text(), reply_markup=get_rules_confirmation_keyboard(), parse_mode="HTML")
    await state.set_state(FormStates.waiting_for_rules_confirmation)
    await callback.answer()

@dp.callback_query(F.data == "confirm_rules")
async def confirm_rules(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id not in user_forms:
        await callback.answer("❌ Form not found!", show_alert=True)
        await state.clear()
        return

    pending_count = len(user_pending_apps.get(user_id, set()))
    if pending_count >= MAX_PENDING_APPS:
        await callback.message.edit_text(
            f"{pe('cross')} You already have {MAX_PENDING_APPS} pending applications. "
            f"Please wait for admins to review them before submitting another. {pe('clock')}",
            reply_markup=get_main_menu_keyboard(user_id), 
        parse_mode="HTML")
        if user_id in user_forms:
            del user_forms[user_id]
        await state.clear()
        await callback.answer("❌ Too many pending applications!", show_alert=True)
        return

    form_data = user_forms[user_id]
    preview = create_application_preview(form_data)

    app_id = secrets.token_hex(4)

    safe_username = html.escape(str(form_data.get('username', 'NoUsername')))
    safe_full_name = html.escape(str(form_data.get('full_name', '')))
    safe_timestamp = html.escape(str(form_data.get('timestamp', '')))
    admin_message = f"""
{pe('clipboard')} NEW CLAN APPLICATION {pe('clipboard')}
━━━━━━━━━━━━━━━━━━━

{preview}

━━━━━━━━━━━━━━━━━━━
{pe('person')} APPLICANT INFO:
• Username: @{safe_username}
• Name: {safe_full_name}
• User ID: {user_id}
• Time: {safe_timestamp}
• App ID: {app_id}
• Rules Agreed: {pe('check')} Yes
• Name Validated: {pe('check')} Has Vx/vx
━━━━━━━━━━━━━━━━━━━
"""

    fdr_msg_id = None
    ldr_msg_id = None
    success_count = 0

    try:
        sent = await bot.send_message(
            FDR_USER_ID,
            admin_message,
            reply_markup=get_admin_decision_keyboard(app_id, "clan"), 
        parse_mode="HTML")
        fdr_msg_id = sent.message_id
        success_count += 1
        logger.info(f"Form sent to FDR for user {user_id} (app {app_id})")
    except Exception as e:
        logger.error(f"Failed to send to FDR: {e}")

    try:
        sent = await bot.send_message(
            LDR_USER_ID,
            f"{pe('clipboard')} NEW APPLICATION (CC) {pe('clipboard')}\n\n{admin_message}",
            reply_markup=get_admin_decision_keyboard(app_id, "clan"), 
        parse_mode="HTML")
        ldr_msg_id = sent.message_id
        success_count += 1
        logger.info(f"Form sent to LDR for user {user_id} (app {app_id})")
    except Exception as e:
        logger.error(f"Failed to send to LDR: {e}")

    if success_count > 0:
        applications[app_id] = {
            'user_id': user_id,
            'type': 'clan',
            'status': 'pending',
            'decided_by_id': None,
            'decided_by_name': None,
            'fdr_msg_id': fdr_msg_id,
            'ldr_msg_id': ldr_msg_id,
            'created_at': datetime.now(MYANMAR_TZ),
        }
        user_pending_apps.setdefault(user_id, set()).add(app_id)
        user_last_submission[user_id] = datetime.now(MYANMAR_TZ)

        await callback.message.edit_text(
            f"{pe('check')} Application submitted successfully! {pe('check')}\n\n"
            "Your application has been sent to our admins.\n"
            "Either FDR or LDR can approve your application.\n"
            "You will receive a notification once it's reviewed.\n\n"
            f"{pe('clock')} Expected response time: Within 24 hours\n\n"
            f"Thank you for applying to VX Clan! {pe('game')}",
            reply_markup=get_main_menu_keyboard(user_id), 
        parse_mode="HTML")
    else:
        await callback.message.edit_text(
            f"{pe('warn')} Error\n\nCould not reach admins. Please try again later.\n\nContact @{LDR_USERNAME} or @{FDR_USERNAME} for support.",
            reply_markup=get_main_menu_keyboard(user_id), 
        parse_mode="HTML")

    del user_forms[user_id]
    await state.clear()
    await callback.answer("✅ Form submitted!")

@dp.callback_query(F.data == "cancel_rules")
async def cancel_rules(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id in user_forms:
        del user_forms[user_id]
    if user_id in temp_form_data:
        del temp_form_data[user_id]
    await callback.message.edit_text(
        f"{pe('cross')} You disagreed with the rules.\n\nYou must agree to all rules to join VX Clan.\n\nYou can start over with /start",
        reply_markup=get_main_menu_keyboard(user_id), 
    parse_mode="HTML")
    await state.clear()
    await callback.answer()

@dp.callback_query(F.data == "cancel_form")
async def cancel_form_callback(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id in user_forms:
        del user_forms[user_id]
    if user_id in temp_form_data:
        del temp_form_data[user_id]
    await callback.message.edit_text(
        f"{pe('cross')} Form cancelled\n\nYou can start over using the /start command.",
        reply_markup=get_main_menu_keyboard(user_id), 
    parse_mode="HTML")
    await state.clear()
    await callback.answer("Form cancelled")

# ========== COLLABORATION ==========

@dp.callback_query(F.data == "for_collab")
async def collab_handler(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id

    if not await is_user_member(user_id):
        await callback.answer("❌ Please join our channel first!", show_alert=True)
        return

    await callback.message.edit_text(
        f"{pe('handshake')} Collaboration Request {pe('handshake')}\n\n"
        "Please provide the following information:\n\n"
        f"{pe('question')} What is your Clan/Group name?\n\n"
        "Example: VX Clan", 
    parse_mode="HTML")
    await state.set_state(CollabStates.asking_clan_name)
    await callback.answer()

@dp.message(CollabStates.asking_clan_name)
async def ask_collab_content(message: Message, state: FSMContext):
    clan_name = message.text.strip()
    await state.update_data(clan_name=clan_name)
    await message.answer(
        f"{pe('question')} What content do you want to collaborate on?\n\n"
        "Example: Tournament, Event, Giveaway, etc.\n\n"
        "Describe your proposal:", 
    parse_mode="HTML")
    await state.set_state(CollabStates.asking_content)

@dp.message(CollabStates.asking_content)
async def show_collab_confirmation(message: Message, state: FSMContext):
    content = message.text.strip()
    await state.update_data(content=content)

    collab_data = await state.get_data()
    collab_data['user_id'] = message.from_user.id
    collab_data['username'] = message.from_user.username or "NoUsername"
    collab_data['full_name'] = message.from_user.full_name
    collab_data['timestamp'] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    temp_form_data[message.from_user.id] = collab_data

    s_clan = html.escape(str(collab_data.get('clan_name', '')))
    s_content = html.escape(str(collab_data.get('content', '')))
    s_user = html.escape(str(collab_data.get('username', 'NoUsername')))
    s_name = html.escape(str(collab_data.get('full_name', '')))
    s_time = html.escape(str(collab_data.get('timestamp', '')))
    preview = f"""
{pe('handshake')} COLLABORATION REQUEST {pe('handshake')}

{pe('tag')}️ Clan Name: {s_clan}
{pe('memo')} Content: {s_content}

{pe('person')} Requester: @{s_user}
{pe('mobile')} Name: {s_name}
{pe('id_card')} User ID: {message.from_user.id}
{pe('clock')} Time: {s_time}
"""

    await message.answer(
        f"{pe('clipboard')} Please review your collaboration request:\n\n{preview}\n\n{pe('question')} Is this information correct?",
        reply_markup=get_collab_confirmation_keyboard(), 
    parse_mode="HTML")
    await state.set_state(CollabStates.waiting_for_confirmation)

@dp.callback_query(F.data == "confirm_collab")
async def confirm_collab(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id not in temp_form_data:
        await callback.answer("❌ Request not found!", show_alert=True)
        await state.clear()
        return

    collab_data = temp_form_data[user_id]
    collab_requests[user_id] = collab_data

    s_clan = html.escape(str(collab_data.get('clan_name', '')))
    s_content = html.escape(str(collab_data.get('content', '')))
    s_user = html.escape(str(collab_data.get('username', 'NoUsername')))
    s_name = html.escape(str(collab_data.get('full_name', '')))
    s_time = html.escape(str(collab_data.get('timestamp', '')))
    collab_message = f"""
{pe('handshake')} NEW COLLAB REQUEST {pe('handshake')}

{pe('tag')}️ Clan Name: {s_clan}
{pe('memo')} Content: {s_content}

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
{pe('person')} Requester Info:
• Username: @{s_user}
• Name: {s_name}
• User ID: {user_id}
• Time: {s_time}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

    success_count = 0

    try:
        await bot.send_message(
            FDR_USER_ID,
            collab_message,
            reply_markup=get_admin_decision_keyboard(user_id, "collab"), 
        parse_mode="HTML")
        success_count += 1
        logger.info(f"Collab request sent to FDR from user {user_id}")
    except Exception as e:
        logger.error(f"Failed to send collab to FDR: {e}")

    try:
        await bot.send_message(
            LDR_USER_ID,
            f"{pe('handshake')} COLLAB REQUEST (CC) {pe('handshake')}\n\n{collab_message}",
            reply_markup=get_admin_decision_keyboard(user_id, "collab"), 
        parse_mode="HTML")
        success_count += 1
        logger.info(f"Collab request sent to LDR from user {user_id}")
    except Exception as e:
        logger.error(f"Failed to send collab to LDR: {e}")

    if success_count > 0:
        await callback.message.edit_text(
            f"{pe('check')} Collaboration request sent successfully! {pe('check')}\n\n"
            "Your request has been sent to our admins.\n"
            "They will review and respond to you.\n\n"
            f"Thank you for your interest in collaborating with VX Clan! {pe('handshake')}",
            reply_markup=get_main_menu_keyboard(user_id), 
        parse_mode="HTML")
    else:
        await callback.message.edit_text(
            f"{pe('warn')} Error\n\nCould not send request. Please try again later.\n\nContact @{LDR_USERNAME} or @{FDR_USERNAME} for support.",
            reply_markup=get_main_menu_keyboard(user_id), 
        parse_mode="HTML")

    del temp_form_data[user_id]
    await state.clear()
    await callback.answer("✅ Request sent!")

@dp.callback_query(F.data == "cancel_collab")
async def cancel_collab(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id
    if user_id in temp_form_data:
        del temp_form_data[user_id]
    await callback.message.edit_text(
        f"{pe('cross')} Collaboration request cancelled\n\nYou can start over using the /start command.",
        reply_markup=get_main_menu_keyboard(user_id), 
    parse_mode="HTML")
    await state.clear()
    await callback.answer()

# ========== ADMIN DECISION HANDLER WITH INVITE LINKS ==========

@dp.callback_query(F.data == "noop_resolved")
async def noop_resolved(callback: CallbackQuery):
    await callback.answer("Already decided.", show_alert=False)

async def _update_other_admin_message(app_id: str, deciding_admin_id: int, decision_label: str, status: str = "approved"):
    app = applications.get(app_id)
    if not app:
        return
    other_admin_id = LDR_USER_ID if deciding_admin_id == FDR_USER_ID else FDR_USER_ID
    other_msg_id = app['ldr_msg_id'] if other_admin_id == LDR_USER_ID else app['fdr_msg_id']
    if not other_msg_id:
        return
    try:
        await bot.edit_message_reply_markup(
            chat_id=other_admin_id,
            message_id=other_msg_id,
            reply_markup=get_resolved_keyboard(decision_label, status)
        )
    except Exception as e:
        logger.warning(f"Could not update other admin's message for app {app_id}: {e}")

def _resolve_application(app_id: str, admin_id: int, admin_name: str, status: str):
    app = applications.get(app_id)
    if not app:
        return
    app['status'] = status
    app['decided_by_id'] = admin_id
    app['decided_by_name'] = admin_name
    user_id = app['user_id']
    if user_id in user_pending_apps:
        user_pending_apps[user_id].discard(app_id)
        if not user_pending_apps[user_id]:
            del user_pending_apps[user_id]

@dp.callback_query(F.data.startswith("approve_"))
async def admin_approve(callback: CallbackQuery):
    user_id = callback.from_user.id

    if not is_admin(user_id):
        await callback.answer("⛔ You are not authorized!", show_alert=True)
        return

    parts = callback.data.split('_')
    request_type = parts[1]
    target_token = parts[2]
    admin_name = get_admin_name(user_id)

    app_id = None
    target_user_id = None
    if request_type == "clan":
        app_id = target_token
        app = applications.get(app_id)
        if not app:
            await callback.answer("⚠️ Application not found (may be expired).", show_alert=True)
            return
        if app['status'] != 'pending':
            decided_by = app.get('decided_by_name') or 'another admin'
            label = f"{pe('check')} ALREADY APPROVED by @{decided_by} {pe('check')}" if app['status'] == 'approved' else f"{pe('cross')} ALREADY DENIED by @{decided_by} {pe('cross')}"
            try:
                await callback.message.edit_reply_markup(reply_markup=get_resolved_keyboard(label, app['status']))
            except Exception:
                pass
            await callback.answer(f"Already {app['status']} by @{decided_by}", show_alert=True)
            return
        target_user_id = app['user_id']
    else:
        try:
            target_user_id = int(target_token)
        except ValueError:
            await callback.answer("⚠️ Invalid target.", show_alert=True)
            return

    try:
        if request_type == "clan":
            # Generate invite link for the approved user
            user_info = await bot.get_chat(target_user_id)
            user_name = user_info.first_name

            invite_link = await generate_invite_link(target_user_id, user_name)

            safe_admin = html.escape(admin_name)
            if invite_link:
                safe_link = html.escape(invite_link)
                message_text = (
                    f"{pe('party')} CONGRATULATIONS! {pe('party')}\n\n"
                    f"{pe('check')} Your application has been APPROVED!\n\n"
                    f"{pe('sparkle')} Welcome to VX Clan! {pe('sparkle')}\n\n"
                    f"{pe('link')} <b>Your exclusive invite link (1-time use):</b>\n"
                    f"{safe_link}\n\n"
                    f"{pe('warn')} <b>Note:</b> This link can only be used ONCE and only by YOU!\n\n"
                    f"{pe('pin')} <b>Instructions:</b>\n"
                    "1️⃣ Click the link above\n"
                    "2️⃣ Join the clan group\n"
                    "3️⃣ Introduce yourself\n"
                    "4️⃣ Follow all clan rules\n\n"
                    f"{pe('check')} Approved by: @{safe_admin}\n\n"
                    f"We look forward to gaming with you! {pe('game')}"
                )
            else:
                message_text = (
                    f"{pe('party')} CONGRATULATIONS! {pe('party')}\n\n"
                    f"{pe('check')} Your application has been APPROVED!\n\n"
                    f"{pe('sparkle')} Welcome to VX Clan! {pe('sparkle')}\n\n"
                    f"{pe('link')} Join our clan here:\n"
                    f"{html.escape(CLAN_LINK)}\n\n"
                    f"{pe('check')} Approved by: @{safe_admin}\n\n"
                    f"We look forward to gaming with you! {pe('game')}"
                )

            await bot.send_message(target_user_id, message_text, parse_mode="HTML")
            await callback.message.edit_text(
                callback.message.text + f"\n\n{pe('check')} CLAN JOIN STATUS: APPROVED by @{admin_name} {pe('check')}\n{pe('link')} Invite link sent to user", 
            parse_mode="HTML")
            if app_id:
                _resolve_application(app_id, user_id, admin_name, 'approved')
                await _update_other_admin_message(app_id, user_id, f"{pe('check')} ALREADY APPROVED by @{admin_name} {pe('check')}", "approved")
            await callback.answer("✅ Clan application approved with invite link!")
            logger.info(f"Clan application APPROVED for user {target_user_id} by {admin_name} (app {app_id})")

        elif request_type == "collab":
            safe_admin = html.escape(admin_name)
            await bot.send_message(
                target_user_id,
                f"{pe('party')} COLLABORATION REQUEST APPROVED! {pe('party')}\n\n"
                f"{pe('check')} Your collaboration request has been APPROVED!\n\n"
                f"{pe('sparkle')} VX Clan is interested in collaborating with you! {pe('sparkle')}\n\n"
                f"{pe('pin')} Next steps:\n"
                f"1️⃣ Contact @{safe_admin} for further discussion\n"
                f"2️⃣ We will reach out to you shortly\n"
                f"3️⃣ Let's create something amazing together!\n\n"
                f"{pe('check')} Approved by: @{safe_admin}\n\n"
                f"We look forward to working with you! {pe('handshake')}",
                parse_mode="HTML"
            )
            await callback.message.edit_text(
                callback.message.text + f"\n\n{pe('check')} COLLAB STATUS: APPROVED by @{admin_name} {pe('check')}", 
            parse_mode="HTML")
            await callback.answer("✅ Collab request approved!")
            logger.info(f"Collab request APPROVED for user {target_user_id} by {admin_name}")

    except Exception as e:
        logger.error(f"Error sending approval: {e}")
        await callback.answer(f"⚠️ Error: {str(e)[:50]}", show_alert=True)

@dp.callback_query(F.data.startswith("deny_"))
async def admin_deny_request_reason(callback: CallbackQuery, state: FSMContext):
    user_id = callback.from_user.id

    if not is_admin(user_id):
        await callback.answer("⛔ You are not authorized!", show_alert=True)
        return

    parts = callback.data.split('_')
    request_type = parts[1]
    target_token = parts[2]
    admin_name = get_admin_name(user_id)

    app_id = None
    target_user_id = None
    if request_type == "clan":
        app_id = target_token
        app = applications.get(app_id)
        if not app:
            await callback.answer("⚠️ Application not found (may be expired).", show_alert=True)
            return
        if app['status'] != 'pending':
            decided_by = app.get('decided_by_name') or 'another admin'
            label = f"{pe('check')} ALREADY APPROVED by @{decided_by} {pe('check')}" if app['status'] == 'approved' else f"{pe('cross')} ALREADY DENIED by @{decided_by} {pe('cross')}"
            try:
                await callback.message.edit_reply_markup(reply_markup=get_resolved_keyboard(label, app['status']))
            except Exception:
                pass
            await callback.answer(f"Already {app['status']} by @{decided_by}", show_alert=True)
            return
        target_user_id = app['user_id']
    else:
        try:
            target_user_id = int(target_token)
        except ValueError:
            await callback.answer("⚠️ Invalid target.", show_alert=True)
            return

    pending_deny[user_id] = {
        'request_type': request_type,
        'target_user_id': target_user_id,
        'admin_name': admin_name,
        'app_id': app_id,
    }

    if request_type == "clan":
        await callback.message.answer(
            f"{pe('cross')} <b>Please provide a reason for denying this clan application.</b>\n\n"
            "Examples:\n"
            "• Information is incomplete\n"
            "• Age requirement not met\n"
            "• Invalid username\n"
            "• Does not meet clan requirements\n\n"
            "Send the reason as a message:",
            parse_mode="HTML"
        )
    else:
        await callback.message.answer(
            f"{pe('cross')} <b>Please provide a reason for denying this collaboration request.</b>\n\n"
            "Examples:\n"
            "• Not aligned with clan values\n"
            "• Currently not accepting collabs\n"
            "• Proposal needs more detail\n"
            "• Schedule conflict\n\n"
            "Send the reason as a message:",
            parse_mode="HTML"
        )

    await state.set_state(DenyReasonStates.waiting_for_clan_deny_reason if request_type == "clan" else DenyReasonStates.waiting_for_collab_deny_reason)
    await callback.answer()

@dp.message(DenyReasonStates.waiting_for_clan_deny_reason)
async def process_clan_deny_reason(message: Message, state: FSMContext):
    admin_id = message.from_user.id
    reason = message.text.strip()

    if admin_id not in pending_deny:
        await message.answer(f"{pe('cross')} No pending deny action. Please try again.", parse_mode="HTML")
        await state.clear()
        return

    deny_info = pending_deny[admin_id]
    target_user_id = deny_info['target_user_id']
    admin_name = deny_info['admin_name']
    app_id = deny_info.get('app_id')

    try:
        safe_reason = html.escape(reason)
        safe_admin = html.escape(admin_name)
        await bot.send_message(
            target_user_id,
            f"{pe('cross')} <b>Application Denied</b> {pe('cross')}\n\n"
            f"Unfortunately, your clan application has been <b>DENIED</b>.\n\n"
            f"{pe('clipboard')} <b>Reason:</b>\n{safe_reason}\n\n"
            f"{pe('bulb')} <b>Suggestion:</b>\n"
            f"Please review your information carefully and make sure:\n"
            f"• All fields are filled correctly\n"
            f"• You meet the clan requirements\n"
            f"• Your information is accurate\n"
            f"• Your Telegram name has Vx/vx/Tz/tz\n\n"
            f"{pe('cross')} Denied by: @{safe_admin}\n\n"
            f"You can reapply after making the necessary corrections.\n\n"
            f"Use /start to try again! {pe('clover')}",
            parse_mode="HTML"
        )

        if app_id:
            _resolve_application(app_id, admin_id, admin_name, 'denied')
            await _update_other_admin_message(app_id, admin_id, f"{pe('cross')} ALREADY DENIED by @{admin_name} {pe('cross')}", "denied")

        await message.answer(f"{pe('check')} Denial reason sent to user!\n\nReason: {reason}", parse_mode="HTML")
        logger.info(f"Clan application DENIED for user {target_user_id} by {admin_name} (app {app_id}) reason: {reason}")

    except Exception as e:
        logger.error(f"Error sending denial: {e}")
        await message.answer(f"{pe('warn')} Error sending denial: {str(e)[:50]}", parse_mode="HTML")

    del pending_deny[admin_id]
    await state.clear()

@dp.message(DenyReasonStates.waiting_for_collab_deny_reason)
async def process_collab_deny_reason(message: Message, state: FSMContext):
    admin_id = message.from_user.id
    reason = message.text.strip()

    if admin_id not in pending_deny:
        await message.answer(f"{pe('cross')} No pending deny action. Please try again.", parse_mode="HTML")
        await state.clear()
        return

    deny_info = pending_deny[admin_id]
    target_user_id = deny_info['target_user_id']
    admin_name = deny_info['admin_name']

    try:
        safe_reason = html.escape(reason)
        safe_admin = html.escape(admin_name)
        await bot.send_message(
            target_user_id,
            f"{pe('cross')} <b>Collaboration Request Denied</b> {pe('cross')}\n\n"
            f"Unfortunately, your collaboration request has been <b>DENIED</b>.\n\n"
            f"{pe('clipboard')} <b>Reason:</b>\n{safe_reason}\n\n"
            f"{pe('bulb')} <b>Suggestion:</b>\n"
            f"• Review your proposal\n"
            f"• Provide more details\n"
            f"• Try again later\n\n"
            f"{pe('cross')} Denied by: @{safe_admin}\n\n"
            f"Thank you for your interest in VX Clan! {pe('clover')}",
            parse_mode="HTML"
        )

        await message.answer(f"{pe('check')} Denial reason sent to user!\n\nReason: {reason}", parse_mode="HTML")
        logger.info(f"Collab request DENIED for user {target_user_id} by {admin_name} with reason: {reason}")

    except Exception as e:
        logger.error(f"Error sending denial: {e}")
        await message.answer(f"{pe('warn')} Error sending denial: {str(e)[:50]}", parse_mode="HTML")

    del pending_deny[admin_id]
    await state.clear()

# ========== CANCEL & REAPPLY BUTTON ==========

@dp.callback_query(F.data == "cancel_reapply")
async def cancel_reapply(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_text(
        f"{pe('check')} <b>You can now submit a new application!</b>\n\n"
        "Please use /start to begin again.\n\n"
        f"{pe('warn')} <b>Important:</b>\n"
        "• Make sure all information is correct\n"
        "• Double-check your usernames\n"
        "• Ensure your Telegram username has Vx/vx\n"
        "• Provide complete details\n\n"
        "Click below to start over:",
        reply_markup=get_main_menu_keyboard(callback.from_user.id),
        parse_mode="HTML"
    )
    await callback.answer()

# ========== MESSAGE HANDLER FOR TRACKING ACTIVITY ==========

# ========== TIKTOK VIDEO DOWNLOADER ==========

# Matches TikTok links: tiktok.com, vm.tiktok.com, vt.tiktok.com, m.tiktok.com, www.tiktok.com
TIKTOK_URL_REGEX = re.compile(
    r'https?://(?:www\.|vm\.|vt\.|m\.)?tiktok\.com/[^\s]+',
    re.IGNORECASE,
)

# Cooldown: per-user, prevent abuse (seconds)
TIKTOK_USER_COOLDOWN_SEC = 5
_tiktok_last_request: Dict[int, datetime] = {}


def extract_tiktok_url(text: str) -> Optional[str]:
    """Return the first TikTok URL found in the text, or None."""
    if not text:
        return None
    m = TIKTOK_URL_REGEX.search(text)
    return m.group(0) if m else None


async def fetch_tiktok_info(url: str) -> Optional[dict]:
    """
    Use tikwm.com free API to resolve a TikTok URL into a no-watermark video URL.
    Returns dict with keys: video_url, cover, title, author, music — or None on failure.
    """
    api = "https://tikwm.com/api/"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Linux; Android 10; SM-G975F) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
        ),
        "Accept": "application/json",
    }
    payload = {"url": url, "hd": "1"}

    try:
        timeout = aiohttp.ClientTimeout(total=25)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(api, data=payload, headers=headers) as resp:
                if resp.status != 200:
                    logger.warning(f"tikwm API HTTP {resp.status} for {url}")
                    return None
                data = await resp.json(content_type=None)
        if not data or data.get("code") != 0:
            logger.warning(f"tikwm API returned non-zero code: {data}")
            return None
        d = data.get("data") or {}
        # Prefer HD if available, then no-watermark, then watermarked
        video_url = d.get("hdplay") or d.get("play") or d.get("wmplay")
        if not video_url:
            return None
        # tikwm sometimes returns relative path
        if video_url.startswith("/"):
            video_url = f"https://tikwm.com{video_url}"
        return {
            "video_url": video_url,
            "cover": d.get("cover") or d.get("origin_cover"),
            "title": d.get("title") or "",
            "author": (d.get("author") or {}).get("nickname") or "",
            "author_unique": (d.get("author") or {}).get("unique_id") or "",
            "duration": d.get("duration") or 0,
        }
    except asyncio.TimeoutError:
        logger.warning(f"tikwm API timeout for {url}")
        return None
    except Exception as e:
        logger.error(f"tikwm API error for {url}: {e}")
        return None


async def download_to_tempfile(video_url: str, max_bytes: int = 50 * 1024 * 1024) -> Optional[str]:
    """
    Stream-download the video to a temp file. Returns the file path or None on failure.
    Telegram bots can send files up to 50 MB via the standard Bot API.
    """
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Linux; Android 10; SM-G975F) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
        ),
        "Referer": "https://www.tikwm.com/",
    }
    try:
        timeout = aiohttp.ClientTimeout(total=60)
        tmp = tempfile.NamedTemporaryFile(prefix="tiktok_", suffix=".mp4", delete=False)
        tmp_path = tmp.name
        tmp.close()
        size = 0
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(video_url, headers=headers) as resp:
                if resp.status != 200:
                    logger.warning(f"Video download HTTP {resp.status}")
                    try: os.remove(tmp_path)
                    except Exception: pass
                    return None
                with open(tmp_path, "wb") as f:
                    async for chunk in resp.content.iter_chunked(64 * 1024):
                        size += len(chunk)
                        if size > max_bytes:
                            logger.warning("Video exceeds max size, aborting download")
                            try: os.remove(tmp_path)
                            except Exception: pass
                            return None
                        f.write(chunk)
        if size == 0:
            try: os.remove(tmp_path)
            except Exception: pass
            return None
        return tmp_path
    except Exception as e:
        logger.error(f"download_to_tempfile error: {e}")
        return None


@dp.message(
    F.chat.type.in_({"group", "supergroup"})
    & F.text.regexp(TIKTOK_URL_REGEX)
)
async def tiktok_downloader_handler(message: Message):
    """Auto-download TikTok videos posted in groups."""
    chat_id = message.chat.id
    user = message.from_user
    if not user:
        return

    # Track activity so this still counts toward leaderboards
    if AUTHORIZED_GROUP_ID and chat_id == AUTHORIZED_GROUP_ID:
        try:
            track_user_activity(user.id, user.username or "", user.full_name)
        except Exception as e:
            logger.warning(f"track_user_activity failed in tiktok handler: {e}")

    url = extract_tiktok_url(message.text or "")
    if not url:
        return

    # Per-user cooldown to prevent flooding
    now = datetime.now(MYANMAR_TZ)
    last = _tiktok_last_request.get(user.id)
    if last and (now - last).total_seconds() < TIKTOK_USER_COOLDOWN_SEC:
        return
    _tiktok_last_request[user.id] = now

    status_msg = None
    try:
        status_msg = await message.reply(f"{pe('down_double')} <b>TikTok video ဆွဲနေပါသည်...</b>", parse_mode="HTML")
    except Exception as e:
        logger.warning(f"Could not send tiktok status message: {e}")

    info = await fetch_tiktok_info(url)
    if not info or not info.get("video_url"):
        if status_msg:
            try:
                await status_msg.edit_text(f"{pe('cross')} TikTok video ကို download လုပ်လို့မရပါ။ Link မှန်ကြောင်း စစ်ကြည့်ပါ။", parse_mode="HTML")
            except Exception:
                pass
        return

    file_path = await download_to_tempfile(info["video_url"])
    if not file_path:
        if status_msg:
            try:
                await status_msg.edit_text(
                    f"{pe('cross')} Video size ကြီးနေပါသည် (သို့) download မအောင်မြင်ပါ။\n"
                    "(Telegram bot က 50 MB အထိသာ ပို့နိုင်ပါသည်။)", 
                parse_mode="HTML")
            except Exception:
                pass
        return

    safe_title = html.escape((info.get("title") or "")[:200])
    author = html.escape(info.get("author") or "")
    author_unique = html.escape(info.get("author_unique") or "")
    sender_name = html.escape(user.full_name or "User")

    caption_parts = [f"{pe('clapper')} <b>TikTok Video</b>"]
    if author or author_unique:
        who = author if author else ""
        if author_unique:
            who += f" (@{author_unique})" if who else f"@{author_unique}"
        caption_parts.append(f"{pe('person')} <b>Creator:</b> {who}")
    if safe_title:
        caption_parts.append(f"{pe('memo')} {safe_title}")
    caption_parts.append(f"{pe('inbox')} <b>Requested by:</b> <a href=\"tg://user?id={user.id}\">{sender_name}</a>")
    caption = "\n".join(caption_parts)

    try:
        await message.reply_video(
            video=FSInputFile(file_path),
            caption=caption,
            parse_mode="HTML",
            supports_streaming=True,
        )
        if status_msg:
            try: await status_msg.delete()
            except Exception: pass
    except Exception as e:
        logger.error(f"Failed to send tiktok video: {e}")
        if status_msg:
            try:
                await status_msg.edit_text(f"{pe('cross')} Video ပို့ရာတွင် အမှားရှိသွားပါသည်။", parse_mode="HTML")
            except Exception:
                pass
    finally:
        try:
            os.remove(file_path)
        except Exception:
            pass


@dp.message(F.chat.type.in_({"group", "supergroup"}) & F.text & ~F.text.startswith("/"))
async def track_activity(message: Message):
    chat_id = message.chat.id
    text_lower = (message.text or "").lower()

    fl = chat_filters.get(chat_id)
    if fl:
        for kw, reply_text in fl.items():
            if kw in text_lower:
                try:
                    await message.reply(reply_text, parse_mode="HTML")
                except Exception as e:
                    logger.error(f"Filter reply failed: {e}")
                break

    if AUTHORIZED_GROUP_ID and chat_id == AUTHORIZED_GROUP_ID:
        user_id = message.from_user.id
        username = message.from_user.username or ""
        full_name = message.from_user.full_name
        spam_status = track_user_activity(user_id, username, full_name)

        if spam_status == 'spam_triggered':
            try:
                await message.reply(
                    f"{pe('stop')} ғʟᴏᴏᴅɪɴɢ | sᴘᴀᴍᴍɪɴɢ\n"
                    "ɴᴏᴡ ɪ'ᴍ ɪɢɴᴏʀɪɴɢ ʏᴏᴜʀ ᴇxɪsᴛᴇɴᴄᴇ ғᴏʀ ᴜᴘᴄᴏᴍɪɴɢ 10 ᴍɪɴᴜᴛᴇs.", 
                parse_mode="HTML")
            except Exception as e:
                logger.warning(f"Could not send spam warning to {user_id}: {e}")

        if not is_admin(user_id):
            if has_valid_name_tag(full_name):
                if user_id in name_warnings:
                    del name_warnings[user_id]
                    logger.info(f"User {user_id} added valid name tag, warning cleared")
            else:
                if user_id not in name_warnings:
                    name_warnings[user_id] = datetime.now(MYANMAR_TZ)
                    await _send_name_tag_warning(message.from_user, chat_id)

async def _send_name_tag_warning(user, chat_id: int):
    user_id = user.id
    full_name = user.full_name or "User"
    safe_name = html.escape(full_name)
    warn_text = (
        f"{pe('warn')} <b>Name Tag Required</b> {pe('warn')}\n\n"
        f"မင်္ဂလာပါ {safe_name},\n\n"
        f"VX Clan group ထဲမှာ နေချင်ရင် Telegram <b>Display Name</b> မှာ "
        f"<b>Vx</b> / <b>vx</b> / <b>Tz</b> / <b>tz</b> ထဲက တစ်ခု ထည့်ပေးပါ။\n\n"
        f"{pe('memo')} Examples:\n"
        f"{pe('check')} Vx သန်းဇော်\n"
        f"{pe('check')} tz John\n"
        f"{pe('check')} John_Vx\n\n"
        f"{pe('clock')} <b>၂၄ နာရီ အတွင်း</b> name tag မထည့်ရင် group ထဲက <b>auto kick</b> ဖြစ်ပါမယ်။\n\n"
        f"{pe('wrench')} လုပ်ရန်:\n"
        f"1️⃣ Telegram Settings ဖွင့်\n"
        f"2️⃣ Edit Profile\n"
        f"3️⃣ Name မှာ Vx / vx / Tz / tz တစ်ခုထည့်ပေးပါ"
    )
    try:
        await bot.send_message(user_id, warn_text, parse_mode="HTML")
        logger.info(f"Sent name tag warning DM to {user_id} ({full_name})")
    except Exception as e:
        logger.warning(f"Could not DM warning to {user_id}: {e}")
        try:
            await bot.send_message(
                chat_id,
                f"{pe('warn')} <a href=\"tg://user?id={user_id}\">{safe_name}</a> "
                f"please add <b>Vx / vx / Tz / tz</b> to your display name within <b>24 hours</b>, "
                f"or you'll be auto-kicked.\n"
                f"(Start the bot in DM to receive private warnings.)",
                parse_mode="HTML"
            )
        except Exception as e2:
            logger.error(f"Fallback group warning failed: {e2}")

async def check_and_kick_untagged_users():
    if not AUTHORIZED_GROUP_ID:
        return
    now = datetime.now(MYANMAR_TZ)
    to_clear = []
    for user_id, warned_at in list(name_warnings.items()):
        try:
            if (now - warned_at).total_seconds() < 24 * 3600:
                continue
            if is_admin(user_id):
                to_clear.append(user_id)
                continue
            try:
                member = await bot.get_chat_member(AUTHORIZED_GROUP_ID, user_id)
            except Exception as e:
                logger.warning(f"get_chat_member failed for {user_id}: {e}")
                to_clear.append(user_id)
                continue
            if member.status in ("left", "kicked"):
                to_clear.append(user_id)
                continue
            current_name = (member.user.full_name if member.user else "") or ""
            if has_valid_name_tag(current_name):
                to_clear.append(user_id)
                logger.info(f"User {user_id} now has valid tag, skipping kick")
                continue
            try:
                await bot.ban_chat_member(AUTHORIZED_GROUP_ID, user_id)
                await asyncio.sleep(1)
                await bot.unban_chat_member(AUTHORIZED_GROUP_ID, user_id)
                logger.info(f"Auto-kicked {user_id} for missing name tag (24h elapsed)")
                to_clear.append(user_id)
                try:
                    await bot.send_message(
                        AUTHORIZED_GROUP_ID,
                        f"{pe('boots')} <a href=\"tg://user?id={user_id}\">{html.escape(current_name or 'User')}</a> "
                        f"was kicked for not adding <b>Vx / vx / Tz / tz</b> tag within 24 hours.",
                        parse_mode="HTML"
                    )
                except Exception:
                    pass
            except Exception as e:
                logger.error(f"Failed to kick {user_id}: {e}")
                to_clear.append(user_id)
        except Exception as e:
            logger.error(f"check_and_kick_untagged_users error for {user_id}: {e}")
            to_clear.append(user_id)
    for uid in to_clear:
        name_warnings.pop(uid, None)

# ========== MEDIA TRACKING (so leaderboard counts non-text) ==========

@dp.message(
    F.chat.type.in_({"group", "supergroup"})
    & (F.photo | F.video | F.document | F.sticker | F.animation | F.voice | F.video_note | F.audio)
)
async def track_media_activity(message: Message):
    chat_id = message.chat.id
    if not (AUTHORIZED_GROUP_ID and chat_id == AUTHORIZED_GROUP_ID):
        return
    if not message.from_user:
        return
    user_id = message.from_user.id
    username = message.from_user.username or ""
    full_name = message.from_user.full_name
    spam_status = track_user_activity(user_id, username, full_name)
    if spam_status == 'spam_triggered':
        try:
            await message.reply(
                f"{pe('stop')} ғʟᴏᴏᴅɪɴɢ | sᴘᴀᴍᴍɪɴɢ\n"
                "ɴᴏᴡ ɪ'ᴍ ɪɢɴᴏʀɪɴɢ ʏᴏᴜʀ ᴇxɪsᴛᴇɴᴄᴇ ғᴏʀ ᴜᴘᴄᴏᴍɪɴɢ 10 ᴍɪɴᴜᴛᴇs.", 
            parse_mode="HTML")
        except Exception as e:
            logger.warning(f"Could not send spam warning to {user_id}: {e}")

# ========== MENTION SYSTEM (@all / /all) ==========

async def _is_chat_admin(chat_id: int, user_id: int) -> bool:
    if user_id in ADMIN_IDS or user_id in ALLOWED_MENTION_USERS:
        return True
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        return getattr(member, 'status', '') in ('administrator', 'creator')
    except Exception as e:
        logger.warning(f"_is_chat_admin failed for {user_id} in {chat_id}: {e}")
        return False

async def _refresh_group_members(chat_id: int) -> Dict[int, Dict]:
    members: Dict[int, Dict] = {}
    try:
        admins = await bot.get_chat_administrators(chat_id)
        for m in admins:
            u = m.user
            if u.is_bot:
                continue
            members[u.id] = {
                'username': u.username or "",
                'full_name': u.full_name or "",
                'is_bot': False,
            }
    except Exception as e:
        logger.warning(f"get_chat_administrators failed for {chat_id}: {e}")

    for uid, info in active_users.items():
        if uid in members:
            continue
        if info.get('full_name') is None:
            continue
        members[uid] = {
            'username': info.get('username') or "",
            'full_name': info.get('full_name') or "",
            'is_bot': False,
        }

    group_members_cache[chat_id] = {
        'last_updated': datetime.now(MYANMAR_TZ),
        'members': members,
    }
    return members

async def _get_mention_targets(chat_id: int) -> List[Dict]:
    cache = group_members_cache.get(chat_id)
    needs_refresh = True
    if cache:
        age = (datetime.now(MYANMAR_TZ) - cache['last_updated']).total_seconds()
        if age < 3600:
            needs_refresh = False
    if needs_refresh:
        await _refresh_group_members(chat_id)
    members = group_members_cache.get(chat_id, {}).get('members', {})

    targets: List[Dict] = []
    for uid, info in members.items():
        if info.get('is_bot'):
            continue
        if MENTION_ONLY_ACTIVE and uid not in active_users:
            continue
        targets.append({
            'user_id': uid,
            'username': info.get('username') or "",
            'full_name': info.get('full_name') or f"User {uid}",
        })
    return targets

@dp.message(Command("update_members"))
async def update_members_cmd(message: Message):
    if not message.from_user:
        return
    if not await _is_chat_admin(message.chat.id, message.from_user.id):
        await message.answer(f"{pe('stop')} You don't have permission to use this command.", parse_mode="HTML")
        return
    members = await _refresh_group_members(message.chat.id)
    await message.answer(f"{pe('check')} Member cache refreshed. Tracked: {len(members)} users.", parse_mode="HTML")

@dp.message(lambda msg: msg.text and (msg.text.startswith('@all ') or msg.text.strip() == '@all' or msg.text.startswith('/all ') or msg.text.strip() == '/all' or msg.text.startswith('/all@')))
async def mention_all_handler(message: Message):
    if not message.from_user:
        return
    user_id = message.from_user.id
    chat_id = message.chat.id

    if not await _is_chat_admin(chat_id, user_id):
        await message.reply(f"{pe('stop')} You don't have permission to use this command.", parse_mode="HTML")
        return

    if user_id not in ADMIN_IDS:
        last = last_all_usage.get(user_id)
        if last:
            elapsed_min = (datetime.now(MYANMAR_TZ) - last).total_seconds() / 60
            if elapsed_min < MENTION_COOLDOWN_MINUTES:
                remaining = int(MENTION_COOLDOWN_MINUTES - elapsed_min) + 1
                await message.reply(f"{pe('clock')} Please wait {remaining} minutes before using @all again.", parse_mode="HTML")
                return

    text = message.text or ""
    if text.startswith('@all'):
        body = text[len('@all'):].strip()
    elif text.startswith('/all@'):
        sp = text.find(' ')
        body = text[sp+1:].strip() if sp != -1 else ""
    elif text.startswith('/all'):
        body = text[len('/all'):].strip()
    else:
        body = ""

    targets = await _get_mention_targets(chat_id)
    if not targets:
        await message.reply(f"{pe('warn')} No members available to mention. Bot may need admin rights, or no tracked members yet. Try /update_members.", parse_mode="HTML")
        return

    truncated = False
    if len(targets) > MENTION_MAX_USERS:
        await message.reply(f"{pe('warn')} Too many users ({len(targets)}). Only {MENTION_MAX_USERS} will be mentioned.", parse_mode="HTML")
        targets = targets[:MENTION_MAX_USERS]
        truncated = True

    requester_name = message.from_user.username or message.from_user.full_name or str(user_id)
    now_str = datetime.now(MYANMAR_TZ).strftime("%H:%M - %d/%m/%Y")
    safe_body = html.escape(body) if body else ""
    body_block = f"\n{safe_body}\n" if safe_body else "\n"

    header = (
        f"{pe('speaker')} @ALL MENTION REQUEST {pe('speaker')}\n"
        f"{body_block}\n"
        f"━━━━━━━━━━━━━━━━━━━\n"
        f"{pe('people')} Mentioned users: {len(targets)} members\n"
        f"{pe('crown')} Requested by: @{html.escape(requester_name)}\n"
        f"{pe('clock')} Time: {now_str}"
    )
    try:
        await message.answer(header, parse_mode="HTML", disable_web_page_preview=True)
    except Exception as e:
        logger.error(f"Mention header send failed: {e}")
        return

    last_all_usage[user_id] = datetime.now(MYANMAR_TZ)

    for i in range(0, len(targets), MENTION_BATCH_SIZE):
        batch = targets[i:i + MENTION_BATCH_SIZE]
        parts = []
        for t in batch:
            display = html.escape(t['full_name'] or f"User {t['user_id']}")
            parts.append(f'<a href="tg://user?id={t["user_id"]}">{display}</a>')
        try:
            await bot.send_message(
                chat_id,
                " ".join(parts),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as e:
            logger.warning(f"Mention batch send failed: {e}")
        await asyncio.sleep(MENTION_BATCH_SLEEP)

    logger.info(f"@all used by {user_id} in {chat_id}: {len(targets)} mentioned (truncated={truncated})")

@dp.chat_member()
async def on_chat_member_update(event):
    try:
        chat_id = event.chat.id
        if AUTHORIZED_GROUP_ID and chat_id != AUTHORIZED_GROUP_ID:
            return
        new = event.new_chat_member
        u = new.user
        if u.is_bot:
            return
        cache = group_members_cache.setdefault(chat_id, {'last_updated': datetime.now(MYANMAR_TZ), 'members': {}})
        if new.status in ('member', 'administrator', 'creator', 'restricted'):
            cache['members'][u.id] = {
                'username': u.username or "",
                'full_name': u.full_name or "",
                'is_bot': False,
            }
        elif new.status in ('left', 'kicked'):
            cache['members'].pop(u.id, None)
        cache['last_updated'] = datetime.now(MYANMAR_TZ)
    except Exception as e:
        logger.warning(f"on_chat_member_update error: {e}")

# ========== BROADCAST SYSTEM ==========

BROADCAST_SLEEP = 0.3

@dp.message(Command("broadcast_targets"))
async def broadcast_targets_cmd(message: Message):
    if not message.from_user or message.from_user.id not in ADMIN_IDS:
        await message.answer(f"{pe('stop')} Super admin only.", parse_mode="HTML")
        return
    groups = [c for c in bot_member_chats if c < 0]
    users = [c for c in bot_member_chats if c > 0]
    lines = [
        f"{pe('chart')} <b>Broadcast targets</b>",
        f"• Groups: {len(groups)}",
        f"• Users (DMs): {len(users)}",
        f"• Total: {len(bot_member_chats)}",
    ]
    if groups:
        lines.append("\n<b>Groups:</b>")
        for gid in groups[:20]:
            title = bot_groups.get(gid, {}).get('title', '')
            lines.append(f"• <code>{gid}</code> {html.escape(title)}")
    await message.answer("\n".join(lines), parse_mode="HTML")

@dp.message(Command("broadcast"))
async def broadcast_cmd(message: Message):
    if not message.from_user or message.from_user.id not in ADMIN_IDS:
        await message.answer(f"{pe('stop')} Super admin only.", parse_mode="HTML")
        return

    reply = message.reply_to_message
    if not reply:
        await message.answer(f"{pe('warn')} Reply to a message to broadcast.", parse_mode="HTML")
        return

    targets = list(bot_member_chats)
    if not targets:
        await message.answer(f"{pe('cross')} No chats or users to broadcast to.", parse_mode="HTML")
        return

    src_chat_id = message.chat.id
    src_msg_id = reply.message_id
    media_group_id = getattr(reply, 'media_group_id', None)

    progress = await message.answer(
        f"{pe('outbox')} Broadcasting to {len(targets)} chats (groups + users)...", 
    parse_mode="HTML")

    success = 0
    failed = 0

    for chat_id in targets:
        if chat_id == src_chat_id:
            continue
        try:
            forwarded_group = False
            if media_group_id:
                ids_range = list(range(max(1, src_msg_id - 9), src_msg_id + 10))
                try:
                    await bot.forward_messages(
                        chat_id=chat_id,
                        from_chat_id=src_chat_id,
                        message_ids=ids_range,
                    )
                    forwarded_group = True
                except Exception:
                    forwarded_group = False
            if not forwarded_group:
                await bot.forward_message(
                    chat_id=chat_id,
                    from_chat_id=src_chat_id,
                    message_id=src_msg_id,
                )
            success += 1
            await asyncio.sleep(BROADCAST_SLEEP)
        except TelegramRetryAfter as e:
            wait = getattr(e, 'retry_after', 30)
            logger.warning(f"FloodWait broadcasting to {chat_id}, sleeping {wait}s")
            await asyncio.sleep(wait)
            failed += 1
        except TelegramForbiddenError as e:
            failed += 1
            logger.info(f"Removed from {chat_id} (forbidden), pruning: {e}")
            bot_member_chats.discard(chat_id)
            bot_groups.pop(chat_id, None)
        except Exception as e:
            failed += 1
            logger.warning(f"Broadcast failed for {chat_id}: {e}")

    try:
        await progress.edit_text(
            f"{pe('check')} Broadcast complete!\n"
            f"Success: {success}\n"
            f"Failed: {failed}\n"
            f"Total: {len(targets)}", 
        parse_mode="HTML")
    except Exception:
        await message.answer(
            f"{pe('check')} Broadcast complete!\n"
            f"Success: {success}\n"
            f"Failed: {failed}\n"
            f"Total: {len(targets)}", 
        parse_mode="HTML")

# ========== FILTER COMMANDS (Rose-bot style) ==========

@dp.message(Command("filter"))
async def add_filter_cmd(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can add filters!", parse_mode="HTML")
        return
    text = message.text or ""
    parts = text.split(maxsplit=2)
    if len(parts) < 3:
        await message.answer(
            f"{pe('memo')} <b>Usage:</b> <code>/filter keyword reply text here</code>\n\n"
            "<b>Example:</b>\n"
            f"<code>/filter hello မင်္ဂလာပါ {pe('heart')}</code>\n\n"
            "When someone types <i>hello</i>, the bot will reply.",
            parse_mode="HTML"
        )
        return
    keyword = parts[1].strip().lower()
    reply_text = parts[2].strip()
    if not keyword:
        await message.answer(f"{pe('warn')} Keyword cannot be empty.", parse_mode="HTML")
        return
    chat_id = message.chat.id
    chat_filters.setdefault(chat_id, {})[keyword] = reply_text
    await message.answer(
        f"{pe('check')} Filter saved!\n\nKeyword: <code>{html.escape(keyword)}</code>",
        parse_mode="HTML"
    )

@dp.message(Command("filters"))
async def list_filters_cmd(message: Message):
    chat_id = message.chat.id
    fl = chat_filters.get(chat_id, {})
    if not fl:
        await message.answer(f"{pe('mailbox')} No filters set in this chat.\n\nUse <code>/filter keyword reply</code> to add one.", parse_mode="HTML")
        return
    lines = [f"{pe('clipboard')} <b>Filters in this chat</b> ({len(fl)}):\n"]
    for kw in sorted(fl.keys()):
        lines.append(f"• <code>{html.escape(kw)}</code>")
    await message.answer("\n".join(lines), parse_mode="HTML")

@dp.message(Command("stop"))
async def stop_filter_cmd(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can remove filters!", parse_mode="HTML")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer(f"{pe('memo')} Usage: <code>/stop keyword</code>", parse_mode="HTML")
        return
    keyword = parts[1].strip().lower()
    chat_id = message.chat.id
    if chat_id in chat_filters and keyword in chat_filters[chat_id]:
        del chat_filters[chat_id][keyword]
        await message.answer(f"{pe('check')} Filter removed: <code>{html.escape(keyword)}</code>", parse_mode="HTML")
    else:
        await message.answer(f"{pe('warn')} No filter found for: <code>{html.escape(keyword)}</code>", parse_mode="HTML")

@dp.message(Command("stopall"))
async def stopall_filters_cmd(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can clear filters!", parse_mode="HTML")
        return
    chat_id = message.chat.id
    count = len(chat_filters.get(chat_id, {}))
    chat_filters[chat_id] = {}
    await message.answer(f"{pe('check')} Cleared {count} filter(s) from this chat.", parse_mode="HTML")

@dp.message(Command("check_names"))
async def check_names_cmd(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return
    pending = len(name_warnings)
    if pending == 0:
        await message.answer(f"{pe('check')} No users currently warned for missing name tag.", parse_mode="HTML")
        return
    now = datetime.now(MYANMAR_TZ)
    lines = [f"{pe('warn')} <b>Pending name-tag warnings</b> ({pending}):\n"]
    for uid, warned_at in list(name_warnings.items())[:20]:
        elapsed = (now - warned_at).total_seconds() / 3600
        remaining = max(0, 24 - elapsed)
        display = f"User {uid}"
        try:
            chat_user = await bot.get_chat(uid)
            full = chat_user.full_name or display
            display = html.escape(full)
        except Exception:
            pass
        mention = f'<a href="tg://user?id={uid}">{display}</a>'
        lines.append(f"• {mention} (<code>{uid}</code>) — {elapsed:.1f}h elapsed, {remaining:.1f}h remaining")
    await message.answer("\n".join(lines), parse_mode="HTML", disable_web_page_preview=True)

# ========== UTILITY COMMANDS ==========

@dp.message(Command("getid"))
async def get_user_id(message: Message):
    await message.answer(f"{pe('id_card')} Your user ID: {message.from_user.id}", parse_mode="HTML")

@dp.message(Command("getgroupid"))
async def get_group_id(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return

    group_id = message.chat.id
    await message.answer(
        f"{pe('chart')} Group Information\n\n"
        f"Group ID: <code>{group_id}</code>\n\n"
        f"To set this as authorized group, use:\n/setgroup\n\n"
        f"To set this as invite group, use:\n/setinvitegroup",
        parse_mode="HTML"
    )

@dp.message(Command("setgroup"))
async def set_group_command(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return

    global AUTHORIZED_GROUP_ID
    AUTHORIZED_GROUP_ID = message.chat.id

    await message.answer(
        f"{pe('check')} This group has been set as the authorized group!\n\n"
        f"Group ID: <code>{AUTHORIZED_GROUP_ID}</code>\n\n"
        f"Features enabled:\n"
        f"• {pe('chart')} Active user tracking\n"
        f"• {pe('sunrise')} Auto Good Morning posts (7:00 AM)\n"
        f"• {pe('moon')} Auto Good Night posts (10:30 PM)\n"
        f"• {pe('chart_up')} Hourly top 10 active users report",
        parse_mode="HTML"
    )

@dp.message(Command("setinvitegroup"))
async def set_invite_group_command(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return

    global INVITE_GROUP_ID
    INVITE_GROUP_ID = message.chat.id

    await message.answer(
        f"{pe('check')} This group has been set as the invite link group!\n\n"
        f"Group ID: <code>{INVITE_GROUP_ID}</code>\n\n"
        f"When users are approved, they will receive a 1-time use invite link to this group.",
        parse_mode="HTML"
    )

@dp.message(Command("checkvideos"))
async def check_videos_command(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return

    morning_exists = check_video_file_exists(GOOD_MORNING_VIDEO_FILE)
    night_exists = check_video_file_exists(GOOD_NIGHT_VIDEO_FILE)

    status_text = f"""
{pe('video')} <b>Video Files Status</b> {pe('video')}

{pe('sunrise')} Good Morning Video:
• File: <code>{GOOD_MORNING_VIDEO_FILE}</code>
• Status: {f'{pe("check")} EXISTS' if morning_exists else f'{pe("cross")} NOT FOUND'}

{pe('moon')} Good Night Video:
• File: <code>{GOOD_NIGHT_VIDEO_FILE}</code>
• Status: {f'{pe("check")} EXISTS' if night_exists else f'{pe("cross")} NOT FOUND'}

━━━━━━━━━━━━━━━━━━━
{pe('pin')} <b>Instructions:</b>
1. Upload video files to Replit
2. Name them: <code>morning.mp4</code> and <code>night.mp4</code>
3. Or update the file names in config

{pe('refresh')} Use /test_morning or /test_night to test
"""
    await message.answer(status_text, parse_mode="HTML")

@dp.message(Command("uploadvideo"))
async def upload_video_instruction(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return

    instruction = (
        f"{pe('outbox')} <b>Upload Videos via Telegram</b> {pe('outbox')}\n\n"
        "Use these commands to upload videos directly from Telegram:\n\n"
        f"{pe('sunrise')} <b>/uploadmorning</b> — then send the morning video\n"
        f"{pe('moon')} <b>/uploadnight</b> — then send the night video\n\n"
        "After upload:\n"
        "• /checkvideos — check if videos are saved\n"
        "• /test_morning — test morning video\n"
        "• /test_night — test night video\n\n"
        "━━━━━━━━━━━━━━━━━━━\n"
        "<b>Requirements:</b>\n"
        "• MP4 format recommended\n"
        "• Max 50MB (Telegram bot limit)\n"
        "• H.264 codec works best"
    )
    await message.answer(instruction, parse_mode="HTML")

@dp.message(Command("uploadmorning"))
async def upload_morning_command(message: Message, state: FSMContext):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return
    await state.set_state(VideoUploadStates.waiting_morning_video)
    await message.answer(
        f"{pe('sunrise')} <b>Send the Good Morning video now</b> {pe('sunrise')}\n\n"
        "Send it as a <b>video</b> (or as a <b>file/document</b> for better quality).\n"
        "It will be saved as <code>morning.mp4</code>.\n\n"
        "Type /cancel to abort.",
        parse_mode="HTML"
    )

@dp.message(Command("uploadnight"))
async def upload_night_command(message: Message, state: FSMContext):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return
    await state.set_state(VideoUploadStates.waiting_night_video)
    await message.answer(
        f"{pe('moon')} <b>Send the Good Night video now</b> {pe('moon')}\n\n"
        "Send it as a <b>video</b> (or as a <b>file/document</b> for better quality).\n"
        "It will be saved as <code>night.mp4</code>.\n\n"
        "Type /cancel to abort.",
        parse_mode="HTML"
    )

async def _save_uploaded_video(message: Message, state: FSMContext, target_filename: str, label: str):
    file_id = None
    if message.video:
        file_id = message.video.file_id
    elif message.document and (message.document.mime_type or "").startswith("video"):
        file_id = message.document.file_id
    elif message.animation:
        file_id = message.animation.file_id

    if not file_id:
        await message.answer(
            f"{pe('warn')} Please send a <b>video</b> file (or a video sent as document).\n"
            "Type /cancel to abort.",
            parse_mode="HTML"
        )
        return

    # Save the file_id to MongoDB ONLY. The video bytes stay on Telegram's
    # servers; we just keep a reference. No local .mp4 file is written.
    video_file_ids[target_filename] = file_id
    try:
        await db.save_dict("video_file_ids", video_file_ids)
        logger.info(f"{label} video file_id persisted to MongoDB: {file_id}")
    except Exception as e:
        logger.error(f"Failed to persist {label} video file_id: {e}")
        await message.answer(
            f"{pe('cross')} Failed to save {label} video to MongoDB: {str(e)[:120]}", 
        parse_mode="HTML")
        await state.clear()
        return

    await state.clear()
    await message.answer(
        f"{pe('check')} <b>{label} video saved to MongoDB!</b>\n\n"
        f"{pe('save')} file_id: <code>{html.escape(file_id[:32])}...</code>\n"
        f"{pe('cards')}  Logical name: <code>{target_filename}</code>\n\n"
        f"Use /test_morning or /test_night to preview.",
        parse_mode="HTML"
    )
    logger.info(
        f"{label} video uploaded by admin {message.from_user.id}"
        f" (file_id stored in MongoDB only, no local file)"
    )

@dp.message(VideoUploadStates.waiting_morning_video)
async def receive_morning_video(message: Message, state: FSMContext):
    await _save_uploaded_video(message, state, GOOD_MORNING_VIDEO_FILE, "Morning")

@dp.message(VideoUploadStates.waiting_night_video)
async def receive_night_video(message: Message, state: FSMContext):
    await _save_uploaded_video(message, state, GOOD_NIGHT_VIDEO_FILE, "Night")

@dp.message(Command("test_morning"))
async def test_good_morning(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return

    await message.answer(f"{pe('test')} Testing Good Morning message...", parse_mode="HTML")
    await send_good_morning()

@dp.message(Command("test_night"))
async def test_good_night(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return

    await message.answer(f"{pe('test')} Testing Good Night message...", parse_mode="HTML")
    await send_good_night()

@dp.message(Command("test_active"))
async def test_active_report(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return

    await message.answer(f"{pe('test')} Testing active users report...", parse_mode="HTML")
    await send_active_users_report()

@dp.message(Command("checkactive"))
async def check_active_command(message: Message):
    if not AUTHORIZED_GROUP_ID:
        await message.answer(f"{pe('warn')} Active tracking is not configured yet. Admin needs to set up the group first using /setgroup", parse_mode="HTML")
        return

    top_users = get_top_active_users(10)

    if not top_users:
        await message.answer(f"{pe('chart')} No activity data available yet. Send some messages in the group to get started!", parse_mode="HTML")
        return

    report = (
        f"{pe('chart')} <b>TOP 10 ACTIVE USERS</b> {pe('chart')}\n"
        f"<i>Last {ACTIVITY_WINDOW_HOURS}h activity</i>\n"
        f"━━━━━━━━━━━━━━━━━━━\n\n"
    )

    for idx, (user_id, data) in enumerate(top_users, 1):
        medal = f"{pe('medal_gold')}" if idx == 1 else f"{pe('medal_silver')}" if idx == 2 else f"{pe('medal_bronze')}" if idx == 3 else f"{pe('pin')}"
        safe_name = html.escape(data['full_name'] or "User")
        safe_username = html.escape(data['username'] or "NoUsername")
        mention = f'<a href="tg://user?id={user_id}">{safe_name}</a>'
        recent = data.get('recent_count', 0)
        total = data.get('message_count', recent)
        report += f"{medal} #{idx} {mention}\n"
        report += f"   {pe('speech')} Recent: <code>{recent}</code>  •  Total: <code>{total}</code>\n"
        report += f"   {pe('id_card')} @{safe_username}\n\n"

    report += "━━━━━━━━━━━━━━━━━━━"
    await message.answer(report, parse_mode="HTML", disable_web_page_preview=True)

@dp.message(Command("reset_stats"))
async def reset_stats_command(message: Message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        await message.answer(f"{pe('stop')} Only admins can use this command!", parse_mode="HTML")
        return

    await reset_daily_activity()
    await message.answer(f"{pe('check')} Activity statistics have been reset!", parse_mode="HTML")

@dp.message(Command("help"))
async def help_command(message: Message):
    help_text = f"""
{pe('books')} <b>VX Bot Help Menu</b> {pe('books')}

━━━━━━━━━━━━━━━━━━━
<b>BASIC COMMANDS</b>
━━━━━━━━━━━━━━━━━━━
• /start - Start the bot
• /help - Show this help
• /getid - Get your user ID
• /cancel - Cancel current operation

━━━━━━━━━━━━━━━━━━━
<b>ADMIN COMMANDS</b>
━━━━━━━━━━━━━━━━━━━
• /getgroupid - Get current group ID
• /setgroup - Set this group as authorized
• /setinvitegroup - Set group for invite links
• /reset_stats - Reset activity statistics
• /checkvideos - Check video files status
• /uploadvideo - Show video upload guide
• /uploadmorning - Upload Good Morning video
• /uploadnight - Upload Good Night video
• /check_names - Show pending name-tag warnings

━━━━━━━━━━━━━━━━━━━
<b>FILTER COMMANDS (Rose-style)</b>
━━━━━━━━━━━━━━━━━━━
• /filter keyword reply - Add a filter
• /filters - List all filters in this chat
• /stop keyword - Remove a filter
• /stopall - Remove all filters in this chat

━━━━━━━━━━━━━━━━━━━
<b>TEST COMMANDS</b>
━━━━━━━━━━━━━━━━━━━
• /test_morning - Test Good Morning post
• /test_night - Test Good Night post  
• /test_active - Test active users report
• /checkactive - Check top active users

━━━━━━━━━━━━━━━━━━━
<b>FEATURES</b>
━━━━━━━━━━━━━━━━━━━
{pe('warn')} IMPORTANT: You MUST join our channel first!
Join: @mgsweetk

{pe('memo')} <b>Name Tag System:</b>
• Display Name မှာ Vx / vx / Tz / tz တစ်ခု ထည့်ထားရမည်
• မထည့်ရင် DM warning + 24h အတွင်း Auto Kick

{pe('game')} <b>Clan Join Process:</b>
1️⃣ Apply through the bot
2️⃣ Wait for admin approval
3️⃣ Receive 1-time invite link
4️⃣ Join clan group

{pe('handshake')} <b>Collab Request:</b>
• Submit proposal through bot

{pe('chart')} <b>Auto Features:</b>
• {pe('sunrise')} 7:00 AM - Good Morning with video
• {pe('moon')} 10:30 PM - Good Night with video
• {pe('chart_up')} Hourly top 10 active users

━━━━━━━━━━━━━━━━━━━
<b>CONTACT</b>
━━━━━━━━━━━━━━━━━━━
{pe('crown')} LDR: @Chukiechukie_1
{pe('star')} FDR: @NgaSweeT
"""
    await message.answer(help_text, parse_mode="HTML")

@dp.message(Command("admin_info"))
async def admin_info(message: Message):
    user_id = message.from_user.id
    morning_exists = check_video_file_exists(GOOD_MORNING_VIDEO_FILE)
    night_exists = check_video_file_exists(GOOD_NIGHT_VIDEO_FILE)

    info_text = f"""
{pe('chart')} <b>Admin Configuration</b>

{pe('crown')} FDR:
• Username: @{FDR_USERNAME}
• User ID: <code>{FDR_USER_ID}</code>

{pe('star')} LDR:
• Username: @{LDR_USERNAME}
• User ID: <code>{LDR_USER_ID}</code>

━━━━━━━━━━━━━━━━━━━
<b>{pe('video')} VIDEO STATUS</b>
━━━━━━━━━━━━━━━━━━━
• Morning: {f'{pe("check")}' if morning_exists else f'{pe("cross")}'} <code>{GOOD_MORNING_VIDEO_FILE}</code>
• Night: {f'{pe("check")}' if night_exists else f'{pe("cross")}'} <code>{GOOD_NIGHT_VIDEO_FILE}</code>

━━━━━━━━━━━━━━━━━━━
<b>{pe('chart')} GROUPS</b>
━━━━━━━━━━━━━━━━━━━
• Authorized Group: <code>{AUTHORIZED_GROUP_ID or 'Not set'}</code>
• Invite Group: <code>{INVITE_GROUP_ID or 'Not set'}</code>

━━━━━━━━━━━━━━━━━━━
<b>{pe('chart_up')} ACTIVE TRACKING</b>
━━━━━━━━━━━━━━━━━━━
• Users Tracked: <code>{len(active_users)}</code>
• Total Messages: <code>{sum(u['message_count'] for u in active_users.values())}</code>

━━━━━━━━━━━━━━━━━━━
<b>{pe('link')} INVITE LINKS</b>
━━━━━━━━━━━━━━━━━━━
• Active Links: <code>{len(active_invite_links)}</code>
"""
    if user_id == FDR_USER_ID:
        info_text += f"\n{pe('crown')} You are the FDR admin! {pe('crown')}"
    elif user_id == LDR_USER_ID:
        info_text += f"\n{pe('star')} You are the LDR admin! {pe('star')}"

    await message.answer(info_text, parse_mode="HTML")

# ========== MONGODB PERSISTENCE ==========

async def load_all_state():
    """Load every persisted dict/set/list from MongoDB into the in-memory globals."""
    global AUTHORIZED_GROUP_ID, INVITE_GROUP_ID, ALLOWED_MENTION_USERS

    try:
        # dict-like state
        active_invite_links.update(await db.load_dict("active_invite_links"))
        pending_deny.update(await db.load_dict("pending_deny"))
        active_users.update(await db.load_dict("active_users"))
        name_warnings.update(await db.load_dict("name_warnings"))
        chat_filters.update(await db.load_dict("chat_filters"))
        spam_ignored.update(await db.load_dict("spam_ignored"))
        applications.update(await db.load_dict("applications", key_is_int=False))
        user_last_submission.update(await db.load_dict("user_last_submission"))
        bot_groups.update(await db.load_dict("bot_groups"))
        last_all_usage.update(await db.load_dict("last_all_usage"))
        user_forms.update(await db.load_dict("user_forms"))
        temp_form_data.update(await db.load_dict("temp_form_data"))
        collab_requests.update(await db.load_dict("collab_requests"))

        # user_pending_apps stores set values
        raw_pending = await db.load_dict("user_pending_apps")
        for uid, app_ids in raw_pending.items():
            if app_ids:
                user_pending_apps[uid] = set(app_ids)

        # set-like state
        bot_member_chats.update(await db.load_set("bot_member_chats"))

        # list-like state
        mention_list = await db.load_list("allowed_mention_users")
        if mention_list:
            ALLOWED_MENTION_USERS.clear()
            ALLOWED_MENTION_USERS.extend(int(x) for x in mention_list)

        # config (group ids and saved video file_ids)
        cfg_auth = await db.load_config("AUTHORIZED_GROUP_ID")
        if cfg_auth is not None:
            AUTHORIZED_GROUP_ID = int(cfg_auth)
        cfg_invite = await db.load_config("INVITE_GROUP_ID")
        if cfg_invite is not None:
            INVITE_GROUP_ID = int(cfg_invite)

        # Telegram file_ids for the morning/night videos (so they survive
        # restarts and we never need the .mp4 files on disk).
        vids = await db.load_dict("video_file_ids", key_is_int=False)
        if vids:
            video_file_ids.update(vids)

        # Re-hydrate the rolling `recent_msgs` window for every active user.
        # MongoDB returns plain lists; the leaderboard logic needs deques
        # (it calls .popleft()).
        for uid, data in list(active_users.items()):
            if not isinstance(data, dict):
                active_users.pop(uid, None)
                continue
            rm = data.get('recent_msgs')
            if rm is None:
                data['recent_msgs'] = deque(maxlen=ACTIVITY_WINDOW_MAX)
            elif not isinstance(rm, deque):
                data['recent_msgs'] = deque(rm, maxlen=ACTIVITY_WINDOW_MAX)

        logger.info(
            f"📦 Loaded state from MongoDB: "
            f"applications={len(applications)} "
            f"active_users={len(active_users)} "
            f"invite_links={len(active_invite_links)} "
            f"chats={len(bot_member_chats)} "
            f"videos={len(video_file_ids)}"
        )
    except Exception as e:
        logger.error(f"load_all_state error: {e}")


async def save_all_state():
    """Persist every in-memory dict/set/list to MongoDB."""
    try:
        await asyncio.gather(
            db.save_dict("active_invite_links", active_invite_links),
            db.save_dict("pending_deny", pending_deny),
            db.save_dict("active_users", active_users),
            db.save_dict("name_warnings", name_warnings),
            db.save_dict("chat_filters", chat_filters),
            db.save_dict("spam_ignored", spam_ignored),
            db.save_dict("applications", applications),
            db.save_dict(
                "user_pending_apps",
                {k: list(v) for k, v in user_pending_apps.items()},
            ),
            db.save_dict("user_last_submission", user_last_submission),
            db.save_set("bot_member_chats", bot_member_chats),
            db.save_dict("bot_groups", bot_groups),
            db.save_dict("last_all_usage", last_all_usage),
            db.save_dict("user_forms", user_forms),
            db.save_dict("temp_form_data", temp_form_data),
            db.save_dict("collab_requests", collab_requests),
            db.save_list("allowed_mention_users", list(ALLOWED_MENTION_USERS)),
            db.save_config("AUTHORIZED_GROUP_ID", AUTHORIZED_GROUP_ID),
            db.save_config("INVITE_GROUP_ID", INVITE_GROUP_ID),
            return_exceptions=True,
        )
    except Exception as e:
        logger.error(f"save_all_state error: {e}")


async def periodic_save_task(interval_seconds: int = 30):
    """Background task that flushes state to MongoDB on a fixed interval."""
    while True:
        try:
            await asyncio.sleep(interval_seconds)
            await save_all_state()
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.error(f"periodic_save_task error: {e}")


# ========== MAIN ==========

async def validate_premium_emojis():
    """Prune any custom-emoji IDs the bot can't access so pe() falls back to unicode.

    Telegram returns ENTITY_TEXT_INVALID for the WHOLE message if even one
    <tg-emoji> tag references an inaccessible custom_emoji_id. We probe all IDs
    once at startup with getCustomEmojiStickers and drop the unknown ones.
    """
    global TEXT_EMOJI_IDS
    try:
        ids = list({v for v in TEXT_EMOJI_IDS.values() if v})
        if not ids:
            return
        valid_ids = set()
        for i in range(0, len(ids), 200):
            chunk = ids[i:i + 200]
            try:
                stickers = await bot.get_custom_emoji_stickers(custom_emoji_ids=chunk)
                for s in stickers:
                    valid_ids.add(s.custom_emoji_id)
            except Exception as e:
                logger.warning(f"⚠️ get_custom_emoji_stickers failed for chunk: {e}")
        invalid_keys = [k for k, v in TEXT_EMOJI_IDS.items() if v and v not in valid_ids]
        for k in invalid_keys:
            TEXT_EMOJI_IDS.pop(k, None)
        if invalid_keys:
            logger.warning(
                f"⚠️ Disabled {len(invalid_keys)} invalid premium emoji keys "
                f"(falling back to unicode): {invalid_keys}"
            )
        logger.info(
            f"✨ Premium emojis validated: {len(valid_ids)} usable, "
            f"{len(invalid_keys)} pruned"
        )
    except Exception as e:
        logger.error(f"❌ Premium emoji validation failed, disabling all: {e}")
        TEXT_EMOJI_IDS.clear()


async def main():
    logger.info("🚀 Starting VX Bot with Invite Links...")

    # Connect to MongoDB and hydrate in-memory state
    try:
        await db.init_db()
        await load_all_state()
    except Exception as e:
        logger.error(f"❌ MongoDB init/load failed: {e}")

    bot_info = await bot.get_me()
    logger.info(f"✅ Bot started: @{bot_info.username}")

    await validate_premium_emojis()
    logger.info(f"📢 Required Channel: {CHANNEL_USERNAME}")
    logger.info(f"👑 FDR Admin: @{FDR_USERNAME} (ID: {FDR_USER_ID})")
    logger.info(f"⭐ LDR Admin: @{LDR_USERNAME} (ID: {LDR_USER_ID})")

    morning_video = check_video_file_exists(GOOD_MORNING_VIDEO_FILE)
    night_video = check_video_file_exists(GOOD_NIGHT_VIDEO_FILE)
    logger.info(f"🌅 Morning video: {'✅ Found' if morning_video else '❌ Not found'}")
    logger.info(f"🌙 Night video: {'✅ Found' if night_video else '❌ Not found'}")

    logger.info(f"📊 Authorized Group: {AUTHORIZED_GROUP_ID or 'Not set - use /setgroup'}")
    logger.info(f"🔗 Invite Group: {INVITE_GROUP_ID or 'Not set - use /setinvitegroup'}")

    asyncio.create_task(run_scheduler())
    logger.info("⏰ Scheduler started (Myanmar Time)")

    save_task = asyncio.create_task(periodic_save_task(30))
    logger.info("💾 MongoDB auto-save task started (every 30s)")

    try:
        await dp.start_polling(bot)
    except Exception as e:
        logger.error(f"Fatal error: {e}")
    finally:
        global scheduler_running
        scheduler_running = False
        save_task.cancel()
        try:
            await save_all_state()
            logger.info("💾 Final state saved to MongoDB")
        except Exception as e:
            logger.error(f"Final save error: {e}")
        await db.close_db()
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())