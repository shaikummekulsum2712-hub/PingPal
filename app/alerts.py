"""
FILE: app/alerts.py
WHAT: Sends a message to a Discord channel.
WHY:  This is the "external API". People need to hear about downtime without
      keeping our website open.
HOW:  Discord gives you a "webhook" URL. POST some JSON to it and the text appears
      in the channel. A failed alert is logged and must never crash the checker.
"""
import logging

import httpx

logger = logging.getLogger(__name__)


async def send_discord(webhook: str, message: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            # allowed_mentions stops a monitor called "@everyone" from pinging people
            body = {"content": message[:1900], "allowed_mentions": {"parse": []}}
            (await client.post(webhook, json=body)).raise_for_status()
        return True
    except httpx.HTTPError as error:
        # Don't log the webhook URL itself, it works like a password
        logger.warning("Discord alert failed: %s", type(error).__name__)
        return False
