import asyncio
import datetime
import json
import os
import sys
from typing import Optional

import aiohttp
import discord
from discord.ext import commands, tasks

# ================= НАСТРОЙКИ =================
BOT_TOKEN = "MTU4MTYyNTgyMDE0MzY4OTkwMw.GIz5VX.eEmBr6mf3XaVf8XTHhNlHIWNlxf0MKPgNoO9gs"

WEBHOOK_URL: Optional[str] = None

COMMAND_CHANNEL_ID: Optional[int] = None
AUTO_DELETE_SECONDS = 10

RATES_PER_MINUTE = {
    "muted": 0.0,
    "deafened": 0.5,
    "mic_on": 1.0,
    "stream_mic_on": 1.25,
}

KEY_COST = 150.0
DAILY_KEY_LIMIT = 4
KEY_DURATION_HOURS = 3
KEY_TYPE_LABEL = "3 часа"

ALLOWED_PREFIX_COMMANDS = {"points", "claim"}


# ================= ПУТИ =================
def get_app_dir() -> str:
    """Папка, рядом с которой лежат keys.txt и state.json.
    Для exe (PyInstaller) — папка с exe. Для .py — папка со скриптом."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = get_app_dir()
STATE_FILE = os.path.join(APP_DIR, "state.json")
KEYS_TXT_FILE = os.path.join(APP_DIR, "keys.txt")
# ========================================

USERS_DATA: dict[int, dict] = {}


# ================= ДИАГНОСТИКА =================
def diagnose_keys_file() -> None:
    print("=" * 60)
    print(f"[DIAG] APP_DIR         = {APP_DIR}")
    print(f"[DIAG] cwd             = {os.getcwd()}")
    print(f"[DIAG] KEYS_TXT_FILE   = {KEYS_TXT_FILE!r}")
    print(f"[DIAG] file exists     = {os.path.exists(KEYS_TXT_FILE)}")

    if os.path.isdir(APP_DIR):
        try:
            names = os.listdir(APP_DIR)
            print(f"[DIAG] files in APP_DIR ({len(names)}):")
            for n in names:
                print(f"        {n!r}")
        except Exception as e:
            print(f"[DIAG] listdir error: {e}")

    if os.path.exists(KEYS_TXT_FILE):
        try:
            print(f"[DIAG] file size       = {os.path.getsize(KEYS_TXT_FILE)} bytes")
            with open(KEYS_TXT_FILE, "rb") as f:
                print(f"[DIAG] first 64 bytes  = {f.read(64)!r}")
        except Exception as e:
            print(f"[DIAG] read error: {e}")

    lines = _read_keys_lines(KEYS_TXT_FILE)
    print(f"[DIAG] non-empty lines = {len(lines)}")
    if lines:
        print(f"[DIAG] first keys      = {lines[:3]}")
    print("=" * 60)
# ===============================================


def today_str() -> str:
    return datetime.date.today().isoformat()


def load_state() -> None:
    global USERS_DATA
    if not os.path.exists(STATE_FILE):
        return
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            USERS_DATA = {
                int(uid): {
                    "points": float(info.get("points", 0.0)),
                    "keys_today": int(info.get("keys_today", 0)),
                    "date": str(info.get("date", today_str())),
                }
                for uid, info in raw.items()
            }
    except Exception as exc:
        print(f"[WARN] Не удалось загрузить {STATE_FILE}: {exc}")


def save_state() -> None:
    try:
        serializable = {str(uid): info for uid, info in USERS_DATA.items()}
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(serializable, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"[WARN] Не удалось сохранить {STATE_FILE}: {exc}")


def get_user(user_id: int) -> dict:
    current_day = today_str()
    info = USERS_DATA.get(user_id)
    if info is None:
        info = {"points": 0.0, "keys_today": 0, "date": current_day}
        USERS_DATA[user_id] = info
    elif info.get("date") != current_day:
        info["keys_today"] = 0
        info["date"] = current_day
    return info


def add_points(user_id: int, delta: float) -> float:
    info = get_user(user_id)
    info["points"] = round(max(0.0, float(info["points"]) + delta), 4)
    save_state()
    return info["points"]


def _read_keys_lines(path: str) -> list[str]:
    """Читает keys.txt с автоопределением кодировки."""
    if not os.path.exists(path):
        return []
    for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1251"):
        try:
            with open(path, "r", encoding=enc) as f:
                content = f.read()
            if "\x00" in content:
                continue
            return [line.strip() for line in content.splitlines() if line.strip()]
        except (UnicodeDecodeError, UnicodeError):
            continue
        except Exception as exc:
            print(f"[KEY] Ошибка чтения {path} ({enc}): {exc}")
            return []
    print(f"[KEY] Не удалось декодировать {path} ни в одной кодировке")
    return []


def pop_single_key() -> str:
    """Берёт 1 ключ из keys.txt, иначе генерирует уникальный."""
    lines = _read_keys_lines(KEYS_TXT_FILE)
    print(f"[KEY] Файл: {KEYS_TXT_FILE} | строк: {len(lines)}")

    if lines:
        single_key = lines[0]
        remaining = lines[1:]
        try:
            with open(KEYS_TXT_FILE, "w", encoding="utf-8") as f:
                f.write(("\n".join(remaining) + "\n") if remaining else "")
            print(f"[KEY] ✅ Из файла: {single_key} | осталось: {len(remaining)}")
            return single_key
        except Exception as exc:
            print(f"[KEY] ❌ Ошибка перезаписи: {exc} — ключ всё равно выдан")
            return single_key

    print("[KEY] 🎲 Файл пуст/не найден — генерирую случайный ключ")
    stamp = datetime.datetime.now().strftime("%H%M%S")
    rand_part = os.urandom(3).hex().upper()
    return f"KEY-{KEY_DURATION_HOURS}H-{stamp}-{rand_part}"


def claim_one_key(user_id: int) -> tuple[bool, str, Optional[str], float, int]:
    info = get_user(user_id)
    points = float(info["points"])
    keys_today = int(info["keys_today"])

    if keys_today >= DAILY_KEY_LIMIT:
        return (
            False,
            f"Дневной лимит исчерпан: **{DAILY_KEY_LIMIT} / {DAILY_KEY_LIMIT}**.",
            None,
            points,
            keys_today,
        )

    if points < KEY_COST:
        need = KEY_COST - points
        return (
            False,
            f"Не хватает **{need:.2f}** поинтов (нужно **{KEY_COST:g}**, сейчас **{points:.2f}**).",
            None,
            points,
            keys_today,
        )

    single_key = pop_single_key()
    new_points = round(points - KEY_COST, 4)
    new_keys_today = keys_today + 1

    info["points"] = new_points
    info["keys_today"] = new_keys_today
    save_state()

    return (
        True,
        f"Выдан **1 ключ**. Остаток: **{new_points:.2f}** поинтов.",
        single_key,
        new_points,
        new_keys_today,
    )


async def send_webhook_log(user: discord.abc.User, remaining_points: float, keys_today: int) -> None:
    if not WEBHOOK_URL:
        return
    payload = {
        "embeds": [
            {
                "title": "🔑 Выдан ключ (!claim)",
                "color": 0x57F287,
                "fields": [
                    {"name": "Пользователь", "value": f"{user} (`{user.id}`)", "inline": False},
                    {"name": "Тип", "value": f"`{KEY_TYPE_LABEL}`", "inline": True},
                    {"name": "Лимит сегодня", "value": f"`{keys_today} / {DAILY_KEY_LIMIT}`", "inline": True},
                    {"name": "Остаток", "value": f"`{remaining_points:.2f} PTS`", "inline": True},
                ],
            }
        ]
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(WEBHOOK_URL, json=payload, timeout=10) as resp:
                if resp.status not in (200, 204):
                    print(f"[WEBHOOK WARN] Статус ответа: {resp.status}")
    except Exception as exc:
        print(f"[WEBHOOK ERROR] Не удалось отправить лог: {exc}")


def make_progress_bar(current: float, target: float, length: int = 16) -> str:
    ratio = min(1.0, max(0.0, current / target)) if target > 0 else 1.0
    filled = int(round(ratio * length))
    bar = "▰" * filled + "▱" * (length - filled)
    percent = int(ratio * 100)
    return f"`{bar}` **{percent}%**"


def build_points_embed(user: discord.abc.User) -> discord.Embed:
    info = get_user(user.id)
    points = float(info["points"])
    keys_today = int(info["keys_today"])
    can_buy = max(0, min(DAILY_KEY_LIMIT - keys_today, int(points // KEY_COST)))

    embed = discord.Embed(
        title="💎 ПОИНТЫ",
        description=f"**{user.display_name}** • Профиль активности",
        color=0x5865F2,
    )
    embed.set_thumbnail(url=user.display_avatar.url)

    embed.add_field(name="💰 Баланс", value=f"```yaml\n{points:.2f} PTS\n```", inline=True)
    embed.add_field(name="🔑 Сегодня", value=f"```fix\n{keys_today} / {DAILY_KEY_LIMIT}\n```", inline=True)
    embed.add_field(name="📦 Доступно", value=f"```css\n[{can_buy} шт.]\n```", inline=True)
    embed.add_field(
        name="📊 Прогресс до ключа",
        value=f"{make_progress_bar(points, KEY_COST)}  •  `{min(points, KEY_COST):.1f} / {KEY_COST:g}`",
        inline=False,
    )
    embed.set_footer(text=f"Удаление через {AUTO_DELETE_SECONDS} сек. • !claim")
    return embed


def build_claim_channel_embed(user: discord.abc.User, remaining_points: float, keys_today: int) -> discord.Embed:
    embed = discord.Embed(
        title="✨ !CLAIM",
        description=f"**{user.display_name}**, ключ отправлен вам в **личные сообщения**.",
        color=0x57F287,
    )
    embed.set_thumbnail(url=user.display_avatar.url)
    embed.add_field(name="🔑 Выдано", value="`1 ключ`", inline=True)
    embed.add_field(name="💰 Остаток", value=f"`{remaining_points:.2f} PTS`", inline=True)
    embed.add_field(name="📅 Лимит", value=f"`{keys_today} / {DAILY_KEY_LIMIT}`", inline=True)
    embed.set_footer(text=f"Удаление через {AUTO_DELETE_SECONDS} сек.")
    return embed


def build_key_dm_embed(user: discord.abc.User, key_code: str, remaining_points: float, keys_today: int) -> discord.Embed:
    embed = discord.Embed(
        title="🔑 ВЫДАЧА КЛЮЧА",
        description=f"**{user.display_name}**, ваш ключ готов.",
        color=0x57F287,
    )
    embed.add_field(name="Тип", value=f"`{KEY_TYPE_LABEL}`", inline=True)
    embed.add_field(name="Лимит сегодня", value=f"`{keys_today} / {DAILY_KEY_LIMIT}`", inline=True)
    embed.add_field(name="Остаток", value=f"`{remaining_points:.2f} PTS`", inline=True)
    embed.add_field(name="Ключ", value=f"```{key_code}```", inline=False)
    return embed


def classify_voice_state(member: discord.Member) -> Optional[str]:
    voice = member.voice
    if voice is None or voice.channel is None or member.bot:
        return None
    if voice.self_deaf or voice.deaf:
        return "deafened"
    if voice.self_mute or voice.mute:
        return "muted"
    if voice.self_stream:
        return "stream_mic_on"
    return "mic_on"


class VoicePointsBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.guilds = True
        intents.voice_states = True
        intents.members = True
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents, help_command=None)

    async def setup_hook(self) -> None:
        load_state()
        diagnose_keys_file()
        self.voice_tick_loop.start()

    @tasks.loop(minutes=1)
    async def voice_tick_loop(self) -> None:
        for guild in self.guilds:
            for vc in guild.voice_channels:
                if guild.afk_channel and vc.id == guild.afk_channel.id:
                    continue
                for member in vc.members:
                    state = classify_voice_state(member)
                    if state is None:
                        continue
                    rate = RATES_PER_MINUTE[state]
                    if rate > 0:
                        add_points(member.id, rate)

    @voice_tick_loop.before_loop
    async def before_voice_tick_loop(self) -> None:
        await self.wait_until_ready()


bot = VoicePointsBot()


async def safe_delete_message(message: discord.Message, delay: float = 0.0) -> None:
    try:
        if delay > 0:
            await asyncio.sleep(delay)
        await message.delete()
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        pass


@bot.event
async def on_ready() -> None:
    print(f"Бот запущен: {bot.user} (ID: {bot.user.id})")


@bot.event
async def on_message(message: discord.Message) -> None:
    if message.author.bot:
        return
    if message.guild is None:
        await bot.process_commands(message)
        return
    if COMMAND_CHANNEL_ID is not None and message.channel.id != COMMAND_CHANNEL_ID:
        return

    content = message.content.strip()
    is_valid_command = False
    if content.startswith("!"):
        cmd_word = content[1:].split(maxsplit=1)[0].lower() if len(content) > 1 else ""
        if cmd_word in ALLOWED_PREFIX_COMMANDS:
            is_valid_command = True

    if is_valid_command:
        asyncio.create_task(safe_delete_message(message, delay=AUTO_DELETE_SECONDS))
        await bot.process_commands(message)
    else:
        await safe_delete_message(message, delay=0.0)


@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError) -> None:
    if isinstance(error, commands.CommandNotFound):
        return
    print(f"[CMD ERROR] {ctx.command}: {error}")
    try:
        await ctx.send(f"⚠️ {ctx.author.mention}, `{error}`", delete_after=AUTO_DELETE_SECONDS)
    except Exception:
        pass


@bot.command(name="points")
async def points_cmd(ctx: commands.Context) -> None:
    await ctx.send(embed=build_points_embed(ctx.author), delete_after=AUTO_DELETE_SECONDS)


@bot.command(name="claim")
async def claim_cmd(ctx: commands.Context) -> None:
    info = get_user(ctx.author.id)
    if int(info["keys_today"]) >= DAILY_KEY_LIMIT:
        await ctx.send(
            f"❌ {ctx.author.mention}, дневной лимит исчерпан (`{DAILY_KEY_LIMIT} / {DAILY_KEY_LIMIT}`).",
            delete_after=AUTO_DELETE_SECONDS,
        )
        return

    if float(info["points"]) < KEY_COST:
        need = KEY_COST - float(info["points"])
        await ctx.send(
            f"❌ {ctx.author.mention}, не хватает **{need:.2f}** поинтов (`{float(info['points']):.2f} / {KEY_COST:g}`).",
            delete_after=AUTO_DELETE_SECONDS,
        )
        return

    try:
        dm_channel = await ctx.author.create_dm()
    except discord.Forbidden:
        await ctx.send(
            f"⚠️ {ctx.author.mention}, откройте личные сообщения и повторите `!claim`.",
            delete_after=AUTO_DELETE_SECONDS,
        )
        return

    ok, msg, key_code, remaining_points, keys_today = claim_one_key(ctx.author.id)
    if not ok or key_code is None:
        await ctx.send(f"❌ {ctx.author.mention}, {msg}", delete_after=AUTO_DELETE_SECONDS)
        return

    try:
        await dm_channel.send(embed=build_key_dm_embed(ctx.author, key_code, remaining_points, keys_today))
        await send_webhook_log(ctx.author, remaining_points, keys_today)
        await ctx.send(
            embed=build_claim_channel_embed(ctx.author, remaining_points, keys_today),
            delete_after=AUTO_DELETE_SECONDS,
        )
    except discord.Forbidden:
        info["points"] = round(float(info["points"]) + KEY_COST, 4)
        info["keys_today"] = max(0, int(info["keys_today"]) - 1)
        save_state()
        await ctx.send(
            f"⚠️ {ctx.author.mention}, не удалось отправить в ЛС — откройте ЛС и попробуйте снова.",
            delete_after=AUTO_DELETE_SECONDS,
        )


if __name__ == "__main__":
    if not BOT_TOKEN or BOT_TOKEN.startswith("ВАШ_"):
        raise RuntimeError("Укажите актуальный токен бота в переменной BOT_TOKEN перед запуском.")
    bot.run(BOT_TOKEN)