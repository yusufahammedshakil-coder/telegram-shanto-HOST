# notifier.py — Background Tasks: expire check, crash monitor, auto-restart

import asyncio, logging
from datetime import datetime
from config   import MAX_CRASH, PLANS
from database import (
    all_bots, all_users, get_bot, get_user,
    user_bots, users_expiring_soon, expire_users,
    mark_notified_1d, set_status, inc_crash, reset_crash,
    is_plan_active, days_left, clear_plan
)
from runner   import alive, start, stop, delete_files
from database import del_bot

logger = logging.getLogger(__name__)

# ─── Expire checker (প্রতি ঘণ্টায়) ──────────────────────

async def expire_checker(bot):
    while True:
        try:
            # ১ দিন আগে warning
            for u in users_expiring_soon():
                left = days_left(u['uid'])
                plan = PLANS.get(u['plan'], {}).get('name', u['plan'])
                try:
                    await bot.send_message(
                        u['uid'],
                        f"⚠️ <b>Plan Expire Warning!</b>\n\n"
                        f"আপনার <b>{plan}</b> plan আর মাত্র <b>{left} দিন</b> বাকি!\n\n"
                        f"Renew করতে Admin-এর সাথে যোগাযোগ করুন।",
                        parse_mode='HTML'
                    )
                    mark_notified_1d(u['uid'])
                except:
                    pass

            # Expired ইউজারের বট বন্ধ করো
            for u in expire_users():
                bots = user_bots(u['uid'])
                for b in bots:
                    if alive(b['bid']):
                        stop(b['bid'])
                try:
                    await bot.send_message(
                        u['uid'],
                        f"🔴 <b>Plan Expired!</b>\n\n"
                        f"আপনার plan expire হয়েছে। সব বট বন্ধ করা হয়েছে।\n\n"
                        f"Renew করতে Admin-এর সাথে যোগাযোগ করুন।",
                        parse_mode='HTML'
                    )
                except:
                    pass
                clear_plan(u['uid'])  # বারবার message না যাক

        except Exception as e:
            logger.error(f"expire_checker error: {e}")

        await asyncio.sleep(3600)  # ১ ঘণ্টা পর পর

# ─── Crash monitor (প্রতি ৫ মিনিটে) ─────────────────────

async def crash_monitor(bot):
    while True:
        try:
            for b in all_bots():
                bid = b['bid']
                if b['status'] != 'running':
                    continue
                if alive(bid):
                    reset_crash(bid)
                    continue

                # বট dead — crash count বাড়াও
                crash_n = inc_crash(bid)

                # plan active না হলে restart করব না
                if not is_plan_active(b['uid']):
                    set_status(bid, 'stopped')
                    continue

                if crash_n >= MAX_CRASH:
                    set_status(bid, 'stopped')
                    try:
                        await bot.send_message(
                            b['uid'],
                            f"🚨 <b>{b['name']}</b> বারবার crash করছে!\n\n"
                            f"<b>{MAX_CRASH}বার</b> restart এর পরেও চালু হয়নি।\n"
                            f"বট বন্ধ রাখা হয়েছে। Log দেখুন।",
                            parse_mode='HTML'
                        )
                    except:
                        pass
                else:
                    ok, res = start(bid)
                    if ok:
                        reset_crash(bid)
                        try:
                            await bot.send_message(
                                b['uid'],
                                f"🔄 <b>{b['name']}</b> crash করেছিল, auto-restart হয়েছে।\n"
                                f"(Crash #{crash_n})",
                                parse_mode='HTML'
                            )
                        except:
                            pass
                    else:
                        set_status(bid, 'stopped')

        except Exception as e:
            logger.error(f"crash_monitor error: {e}")

        await asyncio.sleep(300)  # ৫ মিনিট পর পর

# ─── Start all tasks ──────────────────────────────────────

async def start_tasks(app):
    bot = app.bot
    asyncio.create_task(expire_checker(bot))
    asyncio.create_task(crash_monitor(bot))
    logger.info("✅ Background tasks চালু হয়েছে")
