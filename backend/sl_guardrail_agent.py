"""Guardrail Agent — keeps a persona consistent with how they were created.

The LLM is good at staying in character for 5-10 turns, then starts to drift:
the noir detective begins giving relationship advice, the elf merchant breaks
the fourth wall, the corporate CFO suddenly references her childhood.

This module runs a **lightweight, optional second pass** on long replies that
deviate from the persona's archetype + objective. It does NOT block — it
nudges. The persona's system prompt already enforces consistency on the first
pass; the guardrail is a safety net for the edge cases that slip through.

Design:
  - Run on every Nth turn (cheap rolling check, not every turn)
  - Use a tiny model + a focused JSON prompt
  - Returns {drift_score: 0..1, suggestion: str|None}
  - Caller decides: log only / silently re-prompt / surface to admin

Falls back to "ok" on any error so a flake never blocks a reply.
"""
from __future__ import annotations
import json
import re
import uuid
from typing import Optional

from sl_core import logger, EMERGENT_LLM_KEY


_SYSTEM = """You are a continuity checker for an in-character roleplay scene.

Given a persona's spec (archetype + objective + style) AND a candidate reply,
score how well the reply stays in character on a 0.0..1.0 scale where:

  0.0 = perfectly in character — matches archetype, voice, objective
  0.5 = drifting — the reply works but starts to break the persona's voice
  1.0 = broken — the persona has fallen out of role entirely (broke the 4th
        wall, gave AI-disclaimer-style refusals, switched topics, became a
        generic assistant, etc.)

OUTPUT STRICT JSON. No prose, no markdown:
{"drift_score": <float 0..1>, "issue": "<one short reason or null>"}

Be ruthless. A noir detective who suddenly says "I'm an AI" is 1.0. A merchant
who breaks into therapy-speak is 0.7. A villager who momentarily gives
modern slang is 0.3. Perfect in-character delivery is 0.0.
"""


_JSON_RE = re.compile(r"\{.*?\}", re.DOTALL)


async def check_drift(
    *,
    archetype: str,
    objective: str,
    style: str,
    reply: str,
) -> dict:
    """Score the reply for drift. Returns:
        {drift_score: float, issue: str|None, model_used: bool}
    Never raises; defaults to {drift_score: 0.0, issue: None, model_used: False}.
    """
    if not EMERGENT_LLM_KEY or not reply or len(reply) < 40:
        return {"drift_score": 0.0, "issue": None, "model_used": False}
    try:
        from emergentintegrations.llm.chat import LlmChat, UserMessage
        chat = (
            LlmChat(
                api_key=EMERGENT_LLM_KEY,
                session_id=f"guardrail-{uuid.uuid4().hex[:8]}",
                system_message=_SYSTEM,
            )
            # Use the Haiku tier for cost — we don't need the heavyweight model
            # for a continuity check.
            .with_model("anthropic", "claude-haiku-4-5-20250929")
        )
        user_block = (
            f"PERSONA SPEC\n"
            f"- Archetype: {archetype}\n"
            f"- Objective: {objective}\n"
            f"- Style: {style}\n\n"
            f"CANDIDATE REPLY:\n{reply.strip()}"
        )
        resp = await chat.send_message(UserMessage(text=user_block))
        raw = (resp or "").strip()
        m = _JSON_RE.search(raw)
        if not m:
            return {"drift_score": 0.0, "issue": None, "model_used": True}
        data = json.loads(m.group(0))
        score = float(data.get("drift_score") or 0.0)
        score = max(0.0, min(1.0, score))
        issue = (data.get("issue") or "").strip() or None
        return {"drift_score": score, "issue": issue, "model_used": True}
    except Exception:
        logger.exception("[guardrail] check_drift failed; defaulting to ok")
        return {"drift_score": 0.0, "issue": None, "model_used": False}


__all__ = ["check_drift"]
