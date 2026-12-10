import os
import logging
from datetime import datetime, time, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from app.jobs.phase2_jobs import refresh_market, sync_daily_prices
from app.providers import provider_name
from app.services.market_regime import snapshot_market_regime

logger = logging.getLogger("dalal_street.scheduler")

_scheduler = None


def _reset_demo_accounts():
    from app.demo import guest_login_enabled, reset_all

    if guest_login_enabled():
        reset_all()
        logger.info("Demo accounts reset")


def _clean_auth_tables():
    """Drop refresh tokens that expired a week ago and audit entries older than 90 days."""
    from app.database import query

    query("DELETE FROM refresh_tokens WHERE expires_at < app_now() - INTERVAL '7 days'")
    query("DELETE FROM auth_events WHERE created_at < app_now() - INTERVAL '90 days'")


SIP_RUN_TIME = time(9, 20)


def sip_catch_up_due(now: datetime) -> bool:
    """Should a freshly started server run the SIPs once, straight away?

    The SIP jobs live in this process. On a host that sleeps when idle (Render's
    free plan), a run time that passes while asleep is simply lost, so on start
    we run once if today's 9:20 run time has already passed on a weekday. It's
    safe to repeat: each instalment is claimed before it's bought. Before 9:20,
    or at weekends, the cron jobs below handle it.
    """
    return now.weekday() < 5 and now.time() >= SIP_RUN_TIME


PRICE_SYNC_TIME = time(18, 0)


def last_price_sync_time(now: datetime) -> datetime:
    """The most recent 18:00 IST at or before `now`, as a plain IST time (like the database's)."""
    day = now.date() if now.time() >= PRICE_SYNC_TIME else now.date() - timedelta(days=1)
    return datetime.combine(day, PRICE_SYNC_TIME)


def price_sync_missed(now: datetime) -> bool:
    """Has the 18:00 daily price sync been missed (for example, the server was asleep)?

    True when no sync_daily_prices run has succeeded since the most recent 18:00.
    Running it again is safe: the bars are upserted.
    """
    from app.database import query

    rows = query(
        """
        SELECT 1 FROM data_sync_log
        WHERE job_name = 'sync_daily_prices' AND status IN ('SUCCESS','PARTIAL')
          AND started_at >= %s
        LIMIT 1
        """,
        (last_price_sync_time(now),),
        fetch=True,
    )
    return not rows


def start_scheduler():
    global _scheduler

    if os.getenv("ENABLE_SCHEDULER", "false").lower() != "true":
        logger.info("Scheduler disabled (set ENABLE_SCHEDULER=true in .env to enable)")
        return None

    if _scheduler is not None:
        return _scheduler

    _scheduler = BackgroundScheduler(timezone="Asia/Kolkata")

    # The simulated market costs nothing to ask, so refresh it every minute.
    # A real broker is asked every 15 minutes to stay well inside its rate limits.
    every = 1 if provider_name() == "fake" else 15
    _scheduler.add_job(refresh_market, "interval", minutes=every, id="refresh_market", max_instances=1, coalesce=True)

    _scheduler.add_job(snapshot_market_regime, "interval", hours=4, id="snapshot_market_regime")

    # Daily after market close
    _scheduler.add_job(sync_daily_prices, "cron", hour=18, minute=0, id="sync_daily_prices",
                       misfire_grace_time=2 * 3600, coalesce=True)

    # Every night, put the guest demo accounts back to their starting state.
    _scheduler.add_job(_reset_demo_accounts, "cron", hour=0, minute=30, id="reset_demo_accounts")
    _scheduler.add_job(_clean_auth_tables, "cron", hour=1, minute=0, id="clean_auth_tables")

    # SIP instalments: after the open, and again after the close to catch anything missed.
    # A run that is late (the process was busy or just woke up) still counts for 2 hours.
    from app.providers.base import now_ist
    from app.services.sips import run_due_sips
    late_ok = {"misfire_grace_time": 2 * 3600, "coalesce": True}
    _scheduler.add_job(run_due_sips, "cron", day_of_week="mon-fri", hour=9, minute=20, id="run_sips_open", **late_ok)
    _scheduler.add_job(run_due_sips, "cron", day_of_week="mon-fri", hour=15, minute=35, id="run_sips_close", **late_ok)

    now = now_ist()
    if sip_catch_up_due(now):
        # In the background, a moment after start, so the server answers first.
        _scheduler.add_job(run_due_sips, "date", run_date=now + timedelta(seconds=30),
                           id="run_sips_catch_up")
        logger.info("SIP catch-up run scheduled for 30 seconds after start")

    try:
        if price_sync_missed(now):
            _scheduler.add_job(sync_daily_prices, "date", run_date=now + timedelta(seconds=60),
                               id="sync_daily_prices_catch_up")
            logger.info("Daily price sync missed; catch-up run scheduled for 60 seconds after start")
    except Exception:  # noqa: BLE001 - a failed check must never stop the server starting
        logger.exception("Could not check whether the daily price sync was missed")

    _scheduler.start()

    logger.info(
        "Scheduler started (%s): market every %s min, regime every 4h, "
        "daily prices 18:00 IST, demo reset 00:30 IST",
        provider_name(),
        every,
    )

    return _scheduler


def shutdown_scheduler():
    global _scheduler

    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
