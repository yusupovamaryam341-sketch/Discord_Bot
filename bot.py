import discord
from discord.ext import commands
import sqlite3
import datetime

TOKEN = "MTU4MTYyNTgyMDE0MzY4OTkwMw.GIz5VX.eEmBr6mf3XaVf8XTHhNlHIWNlxf0MKPgNoO9gs"
PREFIX = "!"

POINTS_FULL_MUTE = 0.0
POINTS_SELF_MUTE = 0.5
POINTS_MIC_ON = 1.0
POINTS_STREAM = 1.25
CLAIM_COST = 10.0

def db():
    return sqlite3.connect("economy.db")

def init_db():
    with db() as conn:
        c = conn.cursor()
        c.execute("""CREATE TABLE IF NOT EXISTS users (
                        user_id INTEGER PRIMARY KEY,
                        balance REAL DEFAULT 0
                     )""")
        conn.commit()

def get_balance(user_id: int) -> float:
    with db() as conn:
        c = conn.cursor()
        c.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,))
        row = c.fetchone()
        return row[0] if row else 0.0

def add_balance(user_id: int, amount: float):
    with db() as conn:
        c = conn.cursor()
        c.execute("INSERT OR IGNORE INTO users (user_id, balance) VALUES (?, 0)", (user_id,))
        c.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
        conn.commit()

intents = discord.Intents.default()
intents.voice_states = True
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix=PREFIX, intents=intents)

sessions = {}

def rate_for(state: discord.VoiceState) -> float:
    if state.mute or state.deaf:
        return POINTS_FULL_MUTE
    if state.self_stream and not state.self_mute:
        return POINTS_STREAM
    if state.self_mute:
        return POINTS_SELF_MUTE
    return POINTS_MIC_ON

async def settle(uid: int, state_before: discord.VoiceState):
    s = sessions.pop(uid, None)
    if not s or state_before is None:
        return
    minutes = (datetime.datetime.utcnow() - s["join"]).total_seconds() / 60.0
    if minutes <= 0:
        return
    rate = rate_for(state_before)
    earned = minutes * rate
    if earned > 0:
        add_balance(uid, earned)

@bot.event
async def on_ready():
    init_db()
    print(f"✅ Бот запущен как {bot.user}")

@bot.event
async def on_voice_state_update(member: discord.Member,
                                before: discord.VoiceState,
                                after: discord.VoiceState):
    if member.bot:
        return
    uid = member.id
    if before.channel is not None and (after.channel is None or after.channel.id != before.channel.id):
        await settle(uid, before)
    if after.channel is not None and (before.channel is None or before.channel.id != after.channel.id):
        sessions[uid] = {"join": datetime.datetime.utcnow(), "channel": after.channel.id}

@bot.command(name="points")
async def points_cmd(ctx: commands.Context):
    bal = get_balance(ctx.author.id)
    await ctx.send(f"💎 **{ctx.author.display_name}**, ваш баланс: **{bal:.2f}** поинтов.")

@bot.command(name="claim")
async def claim_cmd(ctx: commands.Context):
    bal = get_balance(ctx.author.id)
    if bal < CLAIM_COST:
        await ctx.send(f"❌ Недостаточно поинтов. Нужно **{CLAIM_COST}**, у вас **{bal:.2f}**.")
        return
    fake_key = f"DEMO-{ctx.author.id}-{int(datetime.datetime.utcnow().timestamp())}"
    try:
        await ctx.author.send(f"🎁 **Ваш ключ:**\n```{fake_key}```\nСпасибо за активность! 💎")
    except discord.Forbidden:
        await ctx.send(f"❌ {ctx.author.mention}, не могу отправить ЛС. Включите ЛС от участников сервера.")
        return
    add_balance(ctx.author.id, -CLAIM_COST)
    await ctx.send(f"✅ {ctx.author.mention}, ключ отправлен в ЛС! (-{CLAIM_COST} 💎)")

bot.run(TOKEN)
