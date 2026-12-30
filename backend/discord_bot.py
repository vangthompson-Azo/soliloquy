"""
Soliloquy Discord bot.

Two commands:
  /link <code>   — links the DM-ing Discord user to a Soliloquy account using a
                   one-time code generated in the web app's Settings page.
  (anything else in a DM) — treated as a roleplay turn against the linked user's
                   currently active persona (most recently used session).

Runs as a background asyncio task inside the FastAPI process. If the token is
missing or invalid the bot logs a warning and the rest of the app keeps working.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
from datetime import datetime, timezone

import discord

from emergentintegrations.llm.chat import LlmChat, UserMessage

logger = logging.getLogger("soliloquy.discord")


class SoliloquyBot(discord.Client):
    def __init__(self, *, db, build_system_prompt, split_meta, synthesize, emergent_llm_key, link_lookup, link_consume):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.dm_messages = True
        super().__init__(intents=intents)
        self.db = db
        self.build_system_prompt = build_system_prompt
        self.split_meta = split_meta
        self.synthesize = synthesize
        self.emergent_llm_key = emergent_llm_key
        self.link_lookup = link_lookup
        self.link_consume = link_consume

    async def on_ready(self):
        logger.info("[discord] Logged in as %s (id=%s)", self.user, getattr(self.user, "id", "?"))

    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        # Only handle DMs
        if message.guild is not None:
            return

        content = (message.content or "").strip()
        discord_user_id = str(message.author.id)

        if content.lower().startswith("/link"):
            parts = content.split(maxsplit=1)
            if len(parts) < 2:
                await message.channel.send(
                    "Send `/link <CODE>` where CODE is the value shown in your Soliloquy Settings page."
                )
                return
            code = parts[1].strip()
            user_id = await self.link_consume(code, discord_user_id)
            if not user_id:
                await message.channel.send("That link code is invalid or expired. Generate a new one in Settings.")
                return
            await message.channel.send(
                "✓ Linked. Send any message and your active persona will reply here. Use `/unlink` to disconnect."
            )
            return

        if content.lower() == "/unlink":
            await self.db.users.update_one({"discord_id": discord_user_id}, {"$set": {"discord_id": None}})
            await message.channel.send("Unlinked. Use /link <CODE> from your Settings page to reconnect.")
            return

        if not content:
            return

        user = await self.db.users.find_one({"discord_id": discord_user_id}, {"_id": 0})
        if not user:
            await message.channel.send(
                "I don't know which Soliloquy account this Discord user belongs to. Open your Soliloquy Settings, "
                "click Generate Discord Link Code, then DM me: `/link <CODE>`"
            )
            return

        # Use the most recently active session for this user
        sess = await self.db.sessions.find_one({"user_id": user["id"]}, {"_id": 0}, sort=[("last_active", -1)])
        if not sess:
            await message.channel.send(
                "You don't have any active sessions yet. Open Soliloquy on the web, pick a persona, "
                "start a session, then come back here."
            )
            return

        persona = sess["persona_snapshot"]
        scene = sess.get("scene", "")

        try:
            async with message.channel.typing():
                chat = LlmChat(
                    api_key=self.emergent_llm_key,
                    session_id=f"discord-{sess['id']}",
                    system_message=self.build_system_prompt(persona, nsfw=bool(user.get("nsfw_enabled")), scene=scene),
                ).with_model("anthropic", "claude-sonnet-4-5-20250929")

                # Rebuild recent history
                history = await self.db.messages.find(
                    {"session_id": sess["id"]}, {"_id": 0}
                ).sort("created_at", 1).to_list(200)

                transcript = ""
                if history:
                    lines = []
                    for m in history[-10:]:
                        who = "USER" if m["role"] == "user" else persona["name"].upper()
                        lines.append(f"{who}: {m['text']}")
                    transcript = "\n".join(lines)

                composed = (
                    (f"PREVIOUS DIALOGUE:\n{transcript}\n\n" if transcript else "")
                    + f"USER: {content}\n\n"
                    + f"Respond as {persona['name']}. META line FIRST, then a blank line, then 1-3 short sentences."
                )
                resp = await chat.send_message(UserMessage(text=composed))
                spoken, meta = self.split_meta((resp or "").strip())

                # Persist
                await self.db.messages.insert_one({
                    "id": _uuid(),
                    "session_id": sess["id"],
                    "role": "user",
                    "text": content,
                    "audio_b64": None,
                    "created_at": _now_iso(),
                })
                audio = await self.synthesize(
                    spoken or "...",
                    persona.get("voice", "onyx"),
                    float(persona.get("speed", 1.0)),
                    persona,
                )
                audio_b64 = base64.b64encode(audio).decode()
                await self.db.messages.insert_one({
                    "id": _uuid(),
                    "session_id": sess["id"],
                    "role": "assistant",
                    "text": spoken,
                    "audio_b64": audio_b64,
                    "mood": meta.get("mood"),
                    "progress": meta.get("progress"),
                    "intent": meta.get("intent"),
                    "created_at": _now_iso(),
                })
                await self.db.sessions.update_one(
                    {"id": sess["id"]},
                    {"$set": {"last_active": _now_iso()}, "$inc": {"turn_count": 1}},
                )

            # Send text reply + audio file
            await message.channel.send(f"**{persona['name']}:** {spoken}")
            try:
                file = discord.File(fp=io.BytesIO(audio), filename="reply.mp3")
                await message.channel.send(file=file)
            except Exception:
                logger.exception("[discord] Audio attachment failed; text-only reply already sent")
        except Exception:
            logger.exception("[discord] Reply pipeline crashed")
            await message.channel.send("Something broke on my end. Try again, or check the web app for details.")


def _uuid() -> str:
    import uuid
    return str(uuid.uuid4())


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_bot_task: asyncio.Task | None = None


def start_discord_bot(**kwargs):
    """Spin up the Discord bot as a background task. Safe no-op if no token."""
    global _bot_task
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        logger.info("[discord] DISCORD_BOT_TOKEN not set — bot disabled")
        return None
    if _bot_task is not None and not _bot_task.done():
        logger.info("[discord] Bot already running")
        return _bot_task

    async def runner():
        try:
            bot = SoliloquyBot(**kwargs)
            await bot.start(token)
        except Exception:
            logger.exception("[discord] Bot crashed (will not auto-restart)")

    _bot_task = asyncio.create_task(runner())
    logger.info("[discord] Bot launch task scheduled")
    return _bot_task
