import asyncio
import hashlib
import os
from collections import Counter

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from dotenv import load_dotenv

from bot.announce import announce_current_pool, announce_new_servers
from bot.handlers import router
from bot.monitor import monitor_hosts
from database.database import add_pool, init_db, pool_status

WEBHOOK_PATH = "/telegram-webhook"


def webhook_url() -> str | None:
    """Public HTTPS webhook URL, or None for local polling.

    Railway exposes the service's public domain in RAILWAY_PUBLIC_DOMAIN.
    WEBHOOK_URL can override it (full URL, including the path).
    """
    explicit = os.getenv("WEBHOOK_URL", "").strip()
    if explicit:
        return explicit
    domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip()
    if domain:
        return f"https://{domain}{WEBHOOK_PATH}"
    return None


def webhook_secret(token: str) -> str:
    """Stable secret Telegram echoes back in a header on every update.

    Derived from the bot token, so nothing extra has to be configured or
    stored; rotating the token rotates the secret automatically.
    """
    return hashlib.sha256(token.encode()).hexdigest()[:32]


async def start_health_server(
    bot: Bot | None = None,
    dp: Dispatcher | None = None,
    secret: str | None = None,
) -> web.AppRunner:
    """Starts a lightweight HTTP server: health, pool status, and (in
    webhook mode) the Telegram update endpoint."""
    app = web.Application()

    async def health(_request: web.Request) -> web.Response:
        return web.Response(text="OK")

    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    async def pool(request):
        return web.json_response(pool_status())

    app.router.add_get("/pool-status", pool)

    async def pool_add(request):
        secret = os.getenv("POOL_ADD_SECRET", "")
        if not secret or request.headers.get("X-Pool-Secret", "") != secret:
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            data = await request.json()
            items = data["items"]
            added = Counter()
            for it in items:
                kind = it["kind"].lower()
                country = it["country"].lower()
                add_pool(kind, country, it["details"])
                added[(kind, country)] += 1
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)
        status = pool_status()
        if added and bot is not None:
            # Announce in the group; failure must not fail the refill.
            asyncio.create_task(announce_new_servers(bot, added))
        return web.json_response(status)

    app.router.add_post("/pool-add", pool_add)

    async def pool_announce(request):
        """Secured: post current pool counts to the group (test/manual)."""
        secret = os.getenv("POOL_ADD_SECRET", "")
        if not secret or request.headers.get("X-Pool-Secret", "") != secret:
            return web.json_response({"error": "unauthorized"}, status=401)
        sent = await announce_current_pool(bot)
        return web.json_response(
            {"announced": sent, **pool_status()},
            status=200 if sent else 502,
        )

    app.router.add_post("/pool-announce", pool_announce)

    if bot is not None and dp is not None:
        handler = SimpleRequestHandler(
            dispatcher=dp, bot=bot, secret_token=secret
        )
        handler.register(app, path=WEBHOOK_PATH)
        setup_application(app, dp, bot=bot)

    port = int(os.getenv("PORT", "8080"))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"🌐 Health check server listening on port {port}")
    return runner


async def keep_webhook(bot: Bot, dp: Dispatcher, url: str, secret: str):
    """Re-assert the webhook if it ever gets cleared.

    Webhook mode is what stops any other copy of this bot (same token,
    polling elsewhere) from stealing updates: Telegram refuses getUpdates
    while a webhook is set. If that other copy restarts and deletes the
    webhook, this puts it back within a minute, keeping pending updates.
    """
    while True:
        await asyncio.sleep(60)
        try:
            info = await bot.get_webhook_info()
            if info.url != url:
                print("⚠️ Webhook was cleared elsewhere — restoring it.")
                await bot.set_webhook(
                    url,
                    secret_token=secret,
                    drop_pending_updates=False,
                    allowed_updates=dp.resolve_used_update_types(),
                )
        except Exception as exc:  # keep the bot alive on transient errors
            print(f"Webhook check failed: {exc}")


async def main():
    load_dotenv()

    token = os.getenv("BOT_TOKEN")

    if not token:
        raise RuntimeError(
            "BOT_TOKEN is not configured."
        )

    # Initialize the database.
    init_db()

    bot = Bot(token=token)

    dp = Dispatcher()

    dp.include_router(router)

    url = webhook_url()
    secret = webhook_secret(token) if url else None

    # Start HTTP endpoint for cloud platforms (health + pool + webhook).
    health_runner = await start_health_server(
        bot=bot,
        dp=dp if url else None,
        secret=secret,
    )

    # Optional channel for monitoring alerts.
    channel_id = os.getenv("MONITOR_CHANNEL_ID")

    if channel_id:
        try:
            channel_id = int(channel_id)
        except ValueError:
            print(
                "MONITOR_CHANNEL_ID is not a valid number."
            )
            channel_id = None

    # Start the monitoring worker.
    monitor_task = asyncio.create_task(
        monitor_hosts(
            bot=bot,
            channel_id=channel_id,
        )
    )

    print("🇿🇲 Zed SNI Scanner is starting...")
    print("🔄 Monitoring worker started.")

    webhook_task = None
    try:
        if url:
            # Webhook mode: updates are pushed to this service. Any other
            # instance polling with the same token gets refused by
            # Telegram, so it can no longer steal commands.
            await bot.set_webhook(
                url,
                secret_token=secret,
                drop_pending_updates=False,
                allowed_updates=dp.resolve_used_update_types(),
            )
            print(f"🔗 Webhook mode: updates pushed to {url}")
            webhook_task = asyncio.create_task(
                keep_webhook(bot, dp, url, secret)
            )
            await asyncio.Event().wait()
        else:
            await dp.start_polling(bot)

    finally:
        if webhook_task:
            webhook_task.cancel()
        monitor_task.cancel()
        await bot.session.close()
        await health_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
