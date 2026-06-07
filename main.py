# main.py — TachZone Hosting Pro v2

import os, sys, logging, asyncio, re, functools, html
from dotenv import load_dotenv
load_dotenv()
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ContextTypes, filters, ConversationHandler
)
from telegram.constants import ParseMode

from config   import BOT_TOKEN, ADMIN_ID, BASE_DIR, PLANS, REFERRAL_DAYS, DATA_DIR
from database import (
    init, reg, get_user, is_banned, ban, unban, all_users,
    is_admin, set_admin, remove_admin, get_role,
    next_bid, add_bot, get_bot, user_bots, all_bots,
    set_status, del_bot, count_bots, set_name,
    set_plan, is_plan_active, days_left, get_max_bots,
    get_referral_count, apply_referral,
    is_maintenance, set_setting, clear_plan
)
from runner   import start, stop, restart, get_logs, alive, delete_files, server_stats, clear_log
from analyzer import extract, detect
from notifier import start_tasks

logging.basicConfig(format='%(asctime)s · %(levelname)s · %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

# Data directory নিশ্চিত করো (Railway Volume)
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(BASE_DIR, exist_ok=True)

HTML       = ParseMode.HTML
ASK_NAME   = 1
ASK_RENAME = 2

# ══════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════

def _safe_name(name):
    return re.sub(r'[\\/:*?"<>|]', '_', name).strip() or 'user'

def _user_folder(uid, full_name):
    safe = _safe_name(full_name or str(uid))
    return os.path.join(BASE_DIR, f"{safe}_{uid}")

# ══════════════════════════════════════════════════════════
# GUARDS
# ══════════════════════════════════════════════════════════

def guard(fn):
    @functools.wraps(fn)
    async def w(update: Update, ctx: ContextTypes.DEFAULT_TYPE, *a, **kw):
        u = update.effective_user
        reg(u.id, u.username or '', u.full_name or '')
        if is_banned(u.id):
            await update.effective_message.reply_text("⛔ আপনি ব্যান হয়েছেন।")
            return
        return await fn(update, ctx, *a, **kw)
    return w

def admin_guard(fn):
    @functools.wraps(fn)
    async def w(update: Update, ctx: ContextTypes.DEFAULT_TYPE, *a, **kw):
        uid = update.effective_user.id
        if not is_admin(uid) and uid != ADMIN_ID:
            await update.effective_message.reply_text("⛔ শুধু Admin।"); return
        return await fn(update, ctx, *a, **kw)
    return w

# ══════════════════════════════════════════════════════════
# KEYBOARDS
# ══════════════════════════════════════════════════════════

def home_kb(uid=None):
    rows = [
        [KeyboardButton("📊 My Dashboard"), KeyboardButton("📋 Check Files")],
        [KeyboardButton("📤 Upload File"),  KeyboardButton("🔑 Referral")],
        [KeyboardButton("📢 Updates"),      KeyboardButton("📞 Contact")],
    ]
    if uid and (is_admin(uid) or uid == ADMIN_ID):
        rows.append([KeyboardButton("👑 Admin Panel")])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)

def admin_kb():
    return ReplyKeyboardMarkup([
        [KeyboardButton("👥 Users"),        KeyboardButton("🤖 All Bots")],
        [KeyboardButton("📢 Broadcast"),    KeyboardButton("📊 Server Stats")],
        [KeyboardButton("⚙️ Settings"),     KeyboardButton("🔙 Home")],
    ], resize_keyboard=True)

def admin_users_kb():
    return ReplyKeyboardMarkup([
        [KeyboardButton("👤 User Info"),    KeyboardButton("📦 Give Plan")],
        [KeyboardButton("⛔ Ban User"),     KeyboardButton("✅ Unban User")],
        [KeyboardButton("👑 Make Admin"),   KeyboardButton("🚫 Remove Admin")],
        [KeyboardButton("🔙 Admin Panel")],
    ], resize_keyboard=True)

def admin_bots_kb():
    return ReplyKeyboardMarkup([
        [KeyboardButton("🔴 Force Stop Bot"),  KeyboardButton("🗑 Force Delete Bot")],
        [KeyboardButton("📥 Download Bot"),    KeyboardButton("🔙 Admin Panel")],
    ], resize_keyboard=True)

def files_kb(uid):
    bots = user_bots(uid)
    rows = []
    for b in bots:
        dot = "🟢" if alive(b['bid']) else "🔴"
        rows.append([KeyboardButton(f"{dot} {b['name']} [{b['bid']}]")])
    rows.append([KeyboardButton("🔙 Home")])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)

def file_running_kb(bid):
    return ReplyKeyboardMarkup([
        [KeyboardButton(f"🔴 Stop [{bid}]"),    KeyboardButton(f"🔄 Restart [{bid}]")],
        [KeyboardButton(f"📋 Logs [{bid}]"),    KeyboardButton(f"🗑 Delete [{bid}]")],
        [KeyboardButton("🔙 Back to Files")],
    ], resize_keyboard=True)

def file_stopped_kb(bid):
    return ReplyKeyboardMarkup([
        [KeyboardButton(f"▶️ Start [{bid}]"),   KeyboardButton(f"🗑 Delete [{bid}]")],
        [KeyboardButton(f"📋 Logs [{bid}]"),    KeyboardButton(f"✏️ Rename [{bid}]")],
        [KeyboardButton("🔙 Back to Files")],
    ], resize_keyboard=True)

def del_confirm_kb(bid):
    return ReplyKeyboardMarkup([
        [KeyboardButton(f"✅ হ্যাঁ মুছব [{bid}]"), KeyboardButton("❌ না, বাতিল")],
    ], resize_keyboard=True)

def cancel_kb():
    return ReplyKeyboardMarkup([[KeyboardButton("❌ বাতিল")]], resize_keyboard=True)

def extract_bid(text):
    m = re.search(r'\[(TZ-\d+)\]', text)
    return m.group(1) if m else None

# ══════════════════════════════════════════════════════════
# /start
# ══════════════════════════════════════════════════════════

@guard
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    u    = update.effective_user
    user = get_user(u.id)

    if is_maintenance() and u.id != ADMIN_ID and not is_admin(u.id):
        await update.effective_message.reply_text(
            "🔧 <b>Maintenance Mode চলছে।</b>\n\nকিছুক্ষণ পর আবার চেষ্টা করুন।",
            parse_mode=HTML)
        return

    is_new = user and not user['plan']
    if is_new:
        from datetime import datetime as _dt
        try:
            joined_dt  = _dt.fromisoformat(user['joined'])
            just_joined = (_dt.now() - joined_dt).total_seconds() < 60
        except Exception:
            just_joined = False
        if just_joined:
            set_plan(u.id, 'trial', PLANS['trial']['days'])
            await update.message.reply_text(
                f"🎉 <b>স্বাগতম, {u.first_name}!</b>\n\n"
                f"আপনাকে <b>{PLANS['trial']['days']} দিনের Free Trial</b> দেওয়া হয়েছে!\n"
                f"Trial শেষে Admin-এর সাথে যোগাযোগ করুন।",
                parse_mode=HTML
            )

    if ctx.args and ctx.args[0].startswith('ref_'):
        try:
            referrer_uid = int(ctx.args[0][4:])
        except:
            referrer_uid = None
        if referrer_uid and referrer_uid != u.id:
            ok, result = apply_referral(u.id, referrer_uid)
            if ok:
                set_plan(u.id, get_user(u.id)['plan'] or 'trial', REFERRAL_DAYS, extend=True)
                set_plan(referrer_uid, get_user(referrer_uid)['plan'] or 'trial', REFERRAL_DAYS, extend=True)
                ref_user = get_user(referrer_uid)
                await update.message.reply_text(
                    f"🎉 Referral apply হয়েছে!\n"
                    f"✅ আপনি ও <b>{ref_user['name'] if ref_user else referrer_uid}</b> দুজনেই +{REFERRAL_DAYS} দিন পেয়েছেন!",
                    parse_mode=HTML
                )
                try:
                    await ctx.bot.send_message(
                        referrer_uid,
                        f"🎉 <b>{u.full_name}</b> আপনার referral link ব্যবহার করেছে!\n"
                        f"✅ আপনার plan-এ +{REFERRAL_DAYS} দিন যোগ হয়েছে।",
                        parse_mode=HTML)
                except:
                    pass

    await _show_home(update, u.id)

async def _show_home(update, uid):
    user   = get_user(uid)
    bots   = user_bots(uid)
    run    = sum(1 for b in bots if alive(b['bid']))
    plan   = PLANS.get(user['plan'], {}).get('name', '❌ No Plan') if user else '❌ No Plan'
    left   = days_left(uid)
    active = is_plan_active(uid)
    text = (
        f"🚀 <b>TachZone Hosting Pro</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📦 Plan: <b>{plan}</b>\n"
        f"⏳ বাকি: <b>{left} দিন</b>  {'✅' if active else '❌ Expired'}\n"
        f"🤖 বট: <b>{len(bots)}টা</b> | ✅ চলছে: <b>{run}টা</b>\n\n"
        f"নিচের বাটন থেকে manage করুন 👇"
    )
    await update.message.reply_text(text, parse_mode=HTML, reply_markup=home_kb(uid))

# ══════════════════════════════════════════════════════════
# DASHBOARD
# ══════════════════════════════════════════════════════════

async def show_dashboard(update, uid):
    user   = get_user(uid)
    bots   = user_bots(uid)
    run    = sum(1 for b in bots if alive(b['bid']))
    plan   = PLANS.get(user['plan'], {}).get('name', '❌ No Plan') if user else '❌ No Plan'
    left   = days_left(uid)
    active = is_plan_active(uid)
    max_b  = get_max_bots(uid)
    refs   = get_referral_count(uid)
    text = (
        f"📊 <b>My Dashboard</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👤 Name: <b>{user['name'] if user else '-'}</b>\n"
        f"🆔 UID: <code>{uid}</code>\n\n"
        f"📦 Plan: <b>{plan}</b>\n"
        f"⏳ বাকি: <b>{left} দিন</b>  {'✅ Active' if active else '❌ Expired'}\n"
        f"🤖 Bots: <b>{len(bots)}/{max_b}</b> | ✅ Running: <b>{run}</b>\n"
        f"👥 Referrals: <b>{refs}জন</b>\n"
    )
    await update.message.reply_text(text, parse_mode=HTML, reply_markup=home_kb(uid))

# ══════════════════════════════════════════════════════════
# UPLOAD FILE
# ══════════════════════════════════════════════════════════

@guard
async def cmd_upload(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not is_plan_active(uid):
        await update.message.reply_text(
            "❌ <b>আপনার কোনো active plan নেই!</b>\n\nAdmin-এর সাথে যোগাযোগ করুন।",
            parse_mode=HTML, reply_markup=home_kb(uid)); return
    nb = count_bots(uid)
    mx = get_max_bots(uid)
    if nb >= mx:
        await update.message.reply_text(
            f"❌ আপনার plan-এ সর্বোচ্চ <b>{mx}টা</b> বট।\nআগে কোনো বট মুছুন।",
            parse_mode=HTML, reply_markup=home_kb(uid)); return
    ctx.user_data['waiting_file'] = True
    await update.message.reply_text(
        "📤 <b>.zip</b>, <b>.py</b> বা <b>.js</b> ফাইল পাঠান:",
        parse_mode=HTML, reply_markup=cancel_kb())

@guard
async def file_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u   = update.effective_user
    doc = update.message.document
    if not doc:
        return ConversationHandler.END

    if not ctx.user_data.get('waiting_file'):
        await update.message.reply_text("📤 ফাইল দিতে আগে Upload File বাটন চাপুন।")
        return ConversationHandler.END

    fname = doc.file_name or ''
    ext   = os.path.splitext(fname)[1].lower()
    if ext not in ('.zip', '.py', '.js'):
        await update.message.reply_text("❌ শুধু <b>.zip</b>, <b>.py</b> বা <b>.js</b> দিন।", parse_mode=HTML)
        return ConversationHandler.END

    msg    = await update.message.reply_text("⏳ ফাইল নামাচ্ছি...")
    bid    = next_bid()
    folder = os.path.join(_user_folder(u.id, u.full_name or u.username), 'bots', bid)
    os.makedirs(folder, exist_ok=True)

    try:
        f  = await doc.get_file()
        fp = os.path.join(folder, fname)
        await f.download_to_drive(fp)
    except Exception as e:
        await msg.edit_text(f"❌ Download error: {e}")
        return ConversationHandler.END

    await msg.edit_text("🧠 ফাইল analyze করছি...")
    if ext == '.zip':
        try:
            extract(fp, folder)
            os.remove(fp)
        except Exception as e:
            await msg.edit_text(f"❌ ZIP error: {e}")
            return ConversationHandler.END

    info = detect(folder)
    if info['error']:
        import shutil as _sh
        _sh.rmtree(folder, ignore_errors=True)
        await msg.edit_text(f"❌ <b>Detect error:</b>\n{info['error']}", parse_mode=HTML)
        return ConversationHandler.END

    ctx.user_data['pending']      = {'bid': bid, 'folder': folder, 'main': info['main'], 'lang': info['lang']}
    ctx.user_data['waiting_file'] = False

    lang_e = '🐍' if info['lang'] == 'python' else '🟨'
    fw     = f"\n🔧 Framework: <b>{info['framework']}</b>" if info['framework'] else ''
    await msg.edit_text(
        f"✅ <b>ফাইল detect হয়েছে!</b>\n\n"
        f"{lang_e} Language: <b>{info['lang'].title()}</b>{fw}\n"
        f"▶️ Main: <code>{info['main']}</code>\n"
        f"📁 Files: <b>{len(info['files'])}টা</b>\n\n"
        f"📝 বটের <b>নাম</b> দিন:", parse_mode=HTML
    )
    return ASK_NAME

@guard
async def get_name(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if name == "❌ বাতিল":
        ctx.user_data.clear()
        await update.message.reply_text("বাতিল।", reply_markup=home_kb(update.effective_user.id))
        return ConversationHandler.END
    if not name or len(name) > 30:
        await update.message.reply_text("❌ নাম ১-৩০ অক্ষর দিন।")
        return ASK_NAME
    p = ctx.user_data.get('pending')
    if not p:
        await update.message.reply_text("❌ সমস্যা। আবার চেষ্টা করুন।", reply_markup=home_kb(update.effective_user.id))
        return ConversationHandler.END
    uid = update.effective_user.id
    add_bot(p['bid'], uid, name, p['folder'], p['main'], p['lang'])
    await update.message.reply_text(f"⚙️ <b>{name}</b> চালু হচ্ছে...", parse_mode=HTML)
    ok, result = start(p['bid'])
    ctx.user_data.clear()
    if ok:
        await update.message.reply_text(
            f"✅ <b>'{p['main']}' started!</b>\n\n"
            f"🆔 Bot ID: <code>{p['bid']}</code>\n🟢 Status: <b>Running</b>",
            parse_mode=HTML, reply_markup=file_running_kb(p['bid']))
    else:
        await update.message.reply_text(
            f"⚠️ চালু হয়নি!\n❌ Error: <code>{html.escape(str(result))}</code>",
            parse_mode=HTML, reply_markup=file_stopped_kb(p['bid']))
    return ConversationHandler.END

# ══════════════════════════════════════════════════════════
# RENAME
# ══════════════════════════════════════════════════════════

@guard
async def rename_entry(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ''
    bid  = extract_bid(text)
    if not bid:
        return ConversationHandler.END
    uid = update.effective_user.id
    bot = get_bot(bid)
    if not bot or bot['uid'] != uid:
        return ConversationHandler.END
    ctx.user_data['renaming'] = bid
    await update.message.reply_text("✏️ নতুন নাম লিখুন:", reply_markup=cancel_kb())
    return ASK_RENAME

async def get_rename(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    bid  = ctx.user_data.get('renaming')
    if not bid:
        return ConversationHandler.END
    name = update.message.text.strip()
    if name == "❌ বাতিল":
        ctx.user_data.pop('renaming', None)
        running = alive(bid)
        await update.message.reply_text(
            "বাতিল।",
            reply_markup=file_running_kb(bid) if running else file_stopped_kb(bid))
        return ConversationHandler.END
    if not name or len(name) > 30:
        await update.message.reply_text("❌ নাম ১-৩০ অক্ষর দিন।")
        return ASK_RENAME
    set_name(bid, name)
    ctx.user_data.pop('renaming', None)
    running = alive(bid)
    await update.message.reply_text(
        f"✅ নাম পরিবর্তন: <b>{name}</b>", parse_mode=HTML,
        reply_markup=file_running_kb(bid) if running else file_stopped_kb(bid))
    return ConversationHandler.END

# ══════════════════════════════════════════════════════════
# REFERRAL
# ══════════════════════════════════════════════════════════

async def show_referral(update, uid):
    refs    = get_referral_count(uid)
    bot_me  = await update.get_bot().get_me()
    ref_link = f"https://t.me/{bot_me.username}?start=ref_{uid}"
    text = (
        f"🔑 <b>Referral System</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🔗 আপনার Referral Link:\n"
        f"<code>{ref_link}</code>\n\n"
        f"বন্ধুকে link পাঠান। সে click করলে auto apply!\n"
        f"✅ আপনি পাবেন: <b>+{REFERRAL_DAYS} দিন</b>\n"
        f"✅ বন্ধু পাবেন: <b>+{REFERRAL_DAYS} দিন</b>\n\n"
        f"👥 এখন পর্যন্ত refer করেছেন: <b>{refs}জন</b>\n"
        f"🎁 মোট bonus: <b>{refs * REFERRAL_DAYS} দিন</b>"
    )
    await update.message.reply_text(text, parse_mode=HTML, reply_markup=home_kb(uid))

# ══════════════════════════════════════════════════════════
# MAIN MESSAGE HANDLER
# ══════════════════════════════════════════════════════════

@guard
async def msg_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ''
    uid  = update.effective_user.id

    if is_maintenance() and uid != ADMIN_ID and not is_admin(uid):
        await update.message.reply_text(
            "🔧 <b>Maintenance Mode চলছে।</b>\n\nকিছুক্ষণ পর আবার চেষ্টা করুন।",
            parse_mode=HTML); return

    if text in ("❌ বাতিল", "❌ না, বাতিল"):
        ctx.user_data.clear()
        await update.message.reply_text("বাতিল।", reply_markup=home_kb(uid)); return
    if text == "🔙 Home":
        ctx.user_data.clear()
        await _show_home(update, uid); return

    if text == "📊 My Dashboard":
        await show_dashboard(update, uid); return
    if text == "🔑 Referral":
        await show_referral(update, uid); return
    if text == "📢 Updates":
        from config import UPDATES_URL
        await update.message.reply_text(f"📢 Updates Channel:\n{UPDATES_URL}", reply_markup=home_kb(uid)); return
    if text == "📞 Contact":
        from config import CONTACT_URL
        await update.message.reply_text(f"📞 Contact:\n{CONTACT_URL}", reply_markup=home_kb(uid)); return
    if text == "📤 Upload File":
        await cmd_upload(update, ctx); return

    if text in ("📋 Check Files", "🔙 Back to Files"):
        bots = user_bots(uid)
        if not bots:
            await update.message.reply_text(
                "📋 <b>কোনো ফাইল নেই।</b>\n\nআপলোড করতে Upload File চাপুন।",
                parse_mode=HTML, reply_markup=home_kb(uid)); return
        txt = "📋 <b>আপনার ফাইলসমূহ:</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
        for b in bots:
            dot    = "🟢" if alive(b['bid']) else "🔴"
            status = "Running" if alive(b['bid']) else "Stopped"
            txt += f"{dot} <b>{b['name']}</b> | <code>{b['bid']}</code> | {status}\n"
        await update.message.reply_text(txt, parse_mode=HTML, reply_markup=files_kb(uid)); return

    if text == "👑 Admin Panel":
        if not is_admin(uid) and uid != ADMIN_ID:
            await update.message.reply_text("⛔ শুধু Admin।"); return
        await update.message.reply_text("👑 <b>Admin Panel</b>", parse_mode=HTML, reply_markup=admin_kb()); return

    if is_admin(uid) or uid == ADMIN_ID:
        if text == "🔙 Admin Panel":
            await update.message.reply_text("👑 <b>Admin Panel</b>", parse_mode=HTML, reply_markup=admin_kb()); return
        if text == "👥 Users":
            await admin_show_users(update, uid); return
        if text == "🤖 All Bots":
            await admin_show_bots(update, uid); return
        if text == "📊 Server Stats":
            await admin_server(update); return
        if text == "⚙️ Settings":
            await admin_settings(update); return
        if text == "👤 User Info":
            ctx.user_data['admin_action'] = 'user_info'
            await update.message.reply_text("🆔 UID দিন:", reply_markup=cancel_kb()); return
        if text == "📦 Give Plan":
            ctx.user_data['admin_action'] = 'give_plan_uid'
            await update.message.reply_text("🆔 UID দিন:", reply_markup=cancel_kb()); return
        if text == "⛔ Ban User":
            ctx.user_data['admin_action'] = 'ban_uid'
            await update.message.reply_text("🆔 UID দিন:", reply_markup=cancel_kb()); return
        if text == "✅ Unban User":
            ctx.user_data['admin_action'] = 'unban_uid'
            await update.message.reply_text("🆔 UID দিন:", reply_markup=cancel_kb()); return
        if text == "👑 Make Admin":
            ctx.user_data['admin_action'] = 'make_admin_uid'
            await update.message.reply_text("🆔 UID দিন:", reply_markup=cancel_kb()); return
        if text == "🚫 Remove Admin":
            ctx.user_data['admin_action'] = 'remove_admin_uid'
            await update.message.reply_text("🆔 UID দিন:", reply_markup=cancel_kb()); return
        if text == "🔴 Force Stop Bot":
            ctx.user_data['admin_action'] = 'force_stop'
            await update.message.reply_text("🆔 Bot ID (TZ-XXXX) দিন:", reply_markup=cancel_kb()); return
        if text == "🗑 Force Delete Bot":
            ctx.user_data['admin_action'] = 'force_delete'
            await update.message.reply_text("🆔 Bot ID (TZ-XXXX) দিন:", reply_markup=cancel_kb()); return
        if text == "📥 Download Bot":
            ctx.user_data['admin_action'] = 'download_bot'
            await update.message.reply_text("🆔 Bot ID দিন (যেমন: TZ-0001):", reply_markup=cancel_kb()); return
        if text == "🛠 Toggle Maintenance":
            cur = is_maintenance()
            set_setting('maintenance', '0' if cur else '1')
            status = "❌ বন্ধ" if cur else "✅ চালু"
            await update.message.reply_text(
                f"🛠 Maintenance Mode: <b>{status}</b>", parse_mode=HTML,
                reply_markup=ReplyKeyboardMarkup([
                    [KeyboardButton("🛠 Toggle Maintenance")],
                    [KeyboardButton("🔙 Admin Panel")],
                ], resize_keyboard=True)); return
        if text == "📢 Broadcast":
            ctx.user_data['broadcasting'] = True
            await update.message.reply_text("📢 Broadcast মেসেজ লিখুন:", reply_markup=cancel_kb()); return
        if ctx.user_data.get('broadcasting'):
            ctx.user_data.pop('broadcasting')
            sent = 0
            # FIX: variable name 'u' shadowing — renamed to 'usr'
            for usr in all_users():
                try:
                    await ctx.bot.send_message(usr['uid'], f"📢 <b>TachZone:</b>\n\n{text}", parse_mode=HTML)
                    sent += 1
                except:
                    pass
            await update.message.reply_text(f"✅ {sent}জনকে পাঠানো হয়েছে।", reply_markup=admin_kb()); return
        action = ctx.user_data.get('admin_action')
        if action:
            await _handle_admin_action(update, ctx, action, text, uid); return

    bid = extract_bid(text)

    if text.startswith("🔴 Stop") and bid:
        bot = get_bot(bid)
        if not bot or bot['uid'] != uid: return
        stop(bid)
        running = alive(bid)
        await update.message.reply_text(
            f"🔴 <b>বট বন্ধ করা হয়েছে!</b>\n\n"
            f"📁 File: <code>{bot['main_file']}</code>\n"
            f"Status: {'🟢 <b>Running</b>' if running else '🔴 <b>Stopped</b>'}",
            parse_mode=HTML,
            reply_markup=file_running_kb(bid) if running else file_stopped_kb(bid)); return

    file_match = re.match(r'^[🟢🔴] .+ \[TZ-\d+\]$', text)
    if file_match and bid and not any(text.startswith(x) for x in ["🔴 Stop", "🔄 Restart", "▶️ Start", "🗑 Delete", "📋 Logs", "✏️ Rename", "✅ হ্যাঁ"]):
        bot = get_bot(bid)
        if not bot or bot['uid'] != uid:
            await update.message.reply_text("❌ বট পাওয়া যায়নি।", reply_markup=home_kb(uid)); return
        running = alive(bid)
        await update.message.reply_text(
            f"📋 <b>ফাইল বিস্তারিত:</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📁 File: <code>{bot['main_file']}</code>\n"
            f"🔤 Lang: <b>{bot['lang'].title()}</b>\n"
            f"Status: {'🟢 <b>Running</b>' if running else '🔴 <b>Stopped</b>'}",
            parse_mode=HTML,
            reply_markup=file_running_kb(bid) if running else file_stopped_kb(bid)); return

    if text.startswith("🔄 Restart") and bid:
        bot = get_bot(bid)
        if not bot or bot['uid'] != uid: return
        await update.message.reply_text("🔄 Restart হচ্ছে...")
        ok, res = restart(bid)
        await update.message.reply_text(
            f"{'🟢 <b>Running</b>' if ok else f'❌ {res}'}",
            parse_mode=HTML,
            reply_markup=file_running_kb(bid) if ok else file_stopped_kb(bid)); return

    if text.startswith("▶️ Start") and bid:
        bot = get_bot(bid)
        if not bot or bot['uid'] != uid: return
        if not is_plan_active(uid):
            await update.message.reply_text("❌ Plan নেই বা Expired!", reply_markup=home_kb(uid)); return
        await update.message.reply_text("⚙️ চালু হচ্ছে...")
        ok, res = start(bid)
        await update.message.reply_text(
            f"{'🟢 <b>Running</b>' if ok else f'❌ {res}'}",
            parse_mode=HTML,
            reply_markup=file_running_kb(bid) if ok else file_stopped_kb(bid)); return

    if text.startswith("📋 Logs") and bid:
        bot = get_bot(bid)
        if not bot or bot['uid'] != uid: return
        log = get_logs(bid, 35)
        if len(log) > 3500: log = "...\n" + log[-3500:]
        running = alive(bid)
        await update.message.reply_text(
            f"📋 <b>{bot['name']} — Logs:</b>\n<pre>{html.escape(log)}</pre>",
            parse_mode=HTML,
            reply_markup=file_running_kb(bid) if running else file_stopped_kb(bid)); return

    if text.startswith("🗑 Delete") and bid:
        bot = get_bot(bid)
        if not bot or bot['uid'] != uid: return
        await update.message.reply_text(
            f"⚠️ <b>{bot['name']}</b> মুছে দেবেন?", parse_mode=HTML,
            reply_markup=del_confirm_kb(bid)); return

    del_confirm = re.match(r'^✅ হ্যাঁ মুছব \[(TZ-\d+)\]$', text)
    if del_confirm:
        bid = del_confirm.group(1)
        bot = get_bot(bid)
        if not bot or bot['uid'] != uid: return
        name = bot['name']
        delete_files(bid); del_bot(bid)
        await update.message.reply_text(f"🗑 <b>{name}</b> মুছে গেছে।", parse_mode=HTML, reply_markup=files_kb(uid)); return

# ══════════════════════════════════════════════════════════
# ADMIN ACTION HANDLER
# ══════════════════════════════════════════════════════════

async def _handle_admin_action(update, ctx, action, text, admin_uid):

    if action == 'download_bot':
        bid = text.strip().upper()
        if not re.match(r'^TZ-\d+$', bid):
            await update.message.reply_text("❌ সঠিক Bot ID দিন (যেমন: TZ-0001)।"); return
        bot = get_bot(bid)
        if not bot:
            await update.message.reply_text("❌ Bot পাওয়া যায়নি।", reply_markup=admin_bots_kb()); return
        ctx.user_data.pop('admin_action', None)
        folder = bot['folder']
        if not os.path.exists(folder):
            await update.message.reply_text("❌ বটের ফাইল পাওয়া যায়নি।", reply_markup=admin_bots_kb()); return
        import shutil, tempfile
        u_info   = get_user(bot['uid'])
        uname    = u_info['name'] if u_info else str(bot['uid'])
        username = f"@{u_info['username']}" if u_info and u_info['username'] else ''
        zip_name = f"{_safe_name(bot['name'])}_{bid}"
        msg = await update.message.reply_text("📦 ZIP বানাচ্ছি...")
        try:
            tmp_dir  = tempfile.mkdtemp()
            zip_path = os.path.join(tmp_dir, zip_name)
            shutil.make_archive(zip_path, 'zip', folder)
            zip_file = zip_path + '.zip'
            await msg.edit_text("📤 পাঠাচ্ছি...")
            caption = (
                f"📥 <b>Bot Download</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"🤖 Bot: <b>{bot['name']}</b>\n"
                f"🆔 ID: <code>{bid}</code>\n"
                f"👤 Owner: <b>{uname}</b> {username}\n"
                f"🔢 UID: <code>{bot['uid']}</code>\n"
                f"🔤 Lang: <b>{bot['lang'].title()}</b>\n"
                f"▶️ Main: <code>{bot['main_file']}</code>"
            )
            with open(zip_file, 'rb') as zf:
                await update.message.reply_document(
                    document=zf,
                    filename=f"{zip_name}.zip",
                    caption=caption,
                    parse_mode=HTML
                )
            await msg.delete()
        except Exception as e:
            await msg.edit_text(f"❌ Download error: {e}")
        finally:
            try:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            except:
                pass
        return

    if action in ('user_info', 'ban_uid', 'unban_uid', 'make_admin_uid', 'remove_admin_uid', 'give_plan_uid'):
        try:
            target_uid = int(text.strip())
        except:
            await update.message.reply_text("❌ সঠিক UID দিন (শুধু নম্বর)।"); return

        if action == 'user_info':
            usr = get_user(target_uid)
            if not usr:
                await update.message.reply_text("❌ ইউজার পাওয়া যায়নি।", reply_markup=admin_users_kb()); return
            plan = PLANS.get(usr['plan'], {}).get('name', '❌') if usr['plan'] else '❌'
            left = days_left(target_uid)
            bots = user_bots(target_uid)
            ctx.user_data.pop('admin_action', None)
            await update.message.reply_text(
                f"👤 <b>User Info</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
                f"Name: <b>{usr['name']}</b>\n"
                f"UID: <code>{usr['uid']}</code>\n"
                f"Username: @{usr['username'] or '-'}\n"
                f"Role: <b>{usr['role']}</b>\n"
                f"Banned: <b>{'হ্যাঁ ⛔' if usr['banned'] else 'না ✅'}</b>\n"
                f"Plan: <b>{plan}</b> | বাকি: <b>{left} দিন</b>\n"
                f"Bots: <b>{len(bots)}টা</b>\n"
                f"Joined: {usr['joined'][:10]}",
                parse_mode=HTML, reply_markup=admin_users_kb()); return

        if action == 'ban_uid':
            ban(target_uid); ctx.user_data.pop('admin_action', None)
            usr = get_user(target_uid)
            await update.message.reply_text(f"⛔ <b>{usr['name'] if usr else target_uid}</b> ban হয়েছে।", parse_mode=HTML, reply_markup=admin_users_kb()); return

        if action == 'unban_uid':
            unban(target_uid); ctx.user_data.pop('admin_action', None)
            usr = get_user(target_uid)
            await update.message.reply_text(f"✅ <b>{usr['name'] if usr else target_uid}</b> unban হয়েছে।", parse_mode=HTML, reply_markup=admin_users_kb()); return

        if action == 'make_admin_uid':
            set_admin(target_uid); ctx.user_data.pop('admin_action', None)
            usr = get_user(target_uid)
            await update.message.reply_text(f"👑 <b>{usr['name'] if usr else target_uid}</b> Admin হয়েছে।", parse_mode=HTML, reply_markup=admin_users_kb()); return

        if action == 'remove_admin_uid':
            remove_admin(target_uid); ctx.user_data.pop('admin_action', None)
            usr = get_user(target_uid)
            await update.message.reply_text(f"🚫 <b>{usr['name'] if usr else target_uid}</b> Admin থেকে সরানো হয়েছে।", parse_mode=HTML, reply_markup=admin_users_kb()); return

        if action == 'give_plan_uid':
            ctx.user_data['admin_action'] = 'give_plan_plan'
            ctx.user_data['give_plan_uid'] = target_uid
            plan_rows = [[KeyboardButton(f"📦 {p['name']} ({k})")] for k, p in PLANS.items()]
            plan_rows.append([KeyboardButton("❌ বাতিল")])
            await update.message.reply_text(
                f"👤 UID: <code>{target_uid}</code>\n\nকোন Plan দেবেন?",
                parse_mode=HTML,
                reply_markup=ReplyKeyboardMarkup(plan_rows, resize_keyboard=True)); return

    if action == 'give_plan_plan':
        matched_key = None
        for k, p in PLANS.items():
            if f"📦 {p['name']} ({k})" == text:
                matched_key = k; break
        if not matched_key:
            await update.message.reply_text("❌ সঠিক Plan সিলেক্ট করুন।"); return
        ctx.user_data['admin_action'] = 'give_plan_days'
        ctx.user_data['give_plan_plan'] = matched_key
        await update.message.reply_text(
            f"📦 Plan: <b>{PLANS[matched_key]['name']}</b>\n\nকত দিনের জন্য?\nDefault: {PLANS[matched_key]['days']}",
            parse_mode=HTML, reply_markup=cancel_kb()); return

    if action == 'give_plan_days':
        try:
            days_ = int(text.strip())
        except:
            await update.message.reply_text("❌ শুধু নম্বর দিন।"); return
        target_uid = ctx.user_data.pop('give_plan_uid', None)
        plan_key   = ctx.user_data.pop('give_plan_plan', None)
        ctx.user_data.pop('admin_action', None)
        if not target_uid or not plan_key:
            await update.message.reply_text("❌ সমস্যা। আবার চেষ্টা করুন।", reply_markup=admin_kb()); return
        set_plan(target_uid, plan_key, days_)
        usr = get_user(target_uid)
        await update.message.reply_text(
            f"✅ <b>{usr['name'] if usr else target_uid}</b> কে\n"
            f"📦 <b>{PLANS[plan_key]['name']}</b> ({days_} দিন) দেওয়া হয়েছে।",
            parse_mode=HTML, reply_markup=admin_kb())
        try:
            await ctx.bot.send_message(
                target_uid,
                f"🎉 <b>Plan Activated!</b>\n\n"
                f"📦 Plan: <b>{PLANS[plan_key]['name']}</b>\n"
                f"⏳ Validity: <b>{days_} দিন</b>\n\n"
                f"এখন Upload File করতে পারবেন!",
                parse_mode=HTML)
        except:
            pass
        return

    if action in ('force_stop', 'force_delete'):
        bid = text.strip().upper()
        if not re.match(r'^TZ-\d+$', bid):
            await update.message.reply_text("❌ সঠিক Bot ID দিন (যেমন: TZ-0001)।"); return
        bot = get_bot(bid)
        if not bot:
            await update.message.reply_text("❌ Bot পাওয়া যায়নি।", reply_markup=admin_bots_kb()); return
        ctx.user_data.pop('admin_action', None)
        if action == 'force_stop':
            stop(bid)
            await update.message.reply_text(f"🔴 <b>{bot['name']}</b> [{bid}] বন্ধ করা হয়েছে।", parse_mode=HTML, reply_markup=admin_bots_kb())
        else:
            name = bot['name']
            delete_files(bid); del_bot(bid)
            await update.message.reply_text(f"🗑 <b>{name}</b> [{bid}] মুছে গেছে।", parse_mode=HTML, reply_markup=admin_bots_kb())
        return

# ══════════════════════════════════════════════════════════
# ADMIN DISPLAY FUNCTIONS
# ══════════════════════════════════════════════════════════

async def admin_show_users(update, uid):
    users = all_users()
    text  = "👥 <b>সব ইউজার:</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
    for usr in users[:20]:
        role  = "👑" if usr['role'] in ('admin', 'superadmin') else "👤"
        ban_  = "⛔" if usr['banned'] else ""
        plan  = PLANS.get(usr['plan'], {}).get('name', '❌') if usr['plan'] else '❌'
        left  = days_left(usr['uid'])
        text += f"{role}{ban_} <b>{usr['name']}</b> | <code>{usr['uid']}</code>\n   {plan} | {left}d | 🤖{count_bots(usr['uid'])}\n\n"
    if len(users) > 20:
        text += f"... আরো {len(users)-20}জন"
    await update.message.reply_text(text, parse_mode=HTML, reply_markup=admin_users_kb())

async def admin_show_bots(update, uid):
    bots = all_bots()
    text = "🤖 <b>সব বট:</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
    run  = 0
    for b in bots[:25]:
        dot    = "🟢" if alive(b['bid']) else "🔴"
        if alive(b['bid']): run += 1
        u_info   = get_user(b['uid'])
        uname    = u_info['name'] if u_info else '-'
        username = f"@{u_info['username']}" if u_info and u_info['username'] else '(username নেই)'
        text += (
            f"{dot} <b>{b['name']}</b> | <code>{b['bid']}</code>\n"
            f"   👤 <b>{uname}</b> {username} | <code>{b['uid']}</code>\n\n"
        )
    text += f"✅ Running: <b>{run}</b> | Total: <b>{len(bots)}</b>"
    await update.message.reply_text(text, parse_mode=HTML, reply_markup=admin_bots_kb())

async def admin_server(update):
    s     = server_stats()
    bots  = all_bots()
    run   = sum(1 for b in bots if alive(b['bid']))
    users = all_users()
    await update.message.reply_text(
        f"📊 <b>Server Stats</b>\n━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🖥 CPU: <b>{s['cpu']}%</b>\n"
        f"💾 RAM: <b>{s['ram_used']}GB / {s['ram_total']}GB</b> ({s['ram_pct']}%)\n"
        f"💿 Disk: <b>{s['disk_used']}GB / {s['disk_total']}GB</b>\n"
        f"⏱ Uptime: <b>{s['uptime']}</b>\n\n"
        f"👥 Users: <b>{len(users)}</b>\n"
        f"🤖 Bots: <b>{len(bots)}</b> | ✅ Running: <b>{run}</b>",
        parse_mode=HTML, reply_markup=admin_kb())

async def admin_settings(update):
    maintenance = "✅ চালু" if is_maintenance() else "❌ বন্ধ"
    await update.message.reply_text(
        f"⚙️ <b>Settings</b>\n\n🛠 Maintenance Mode: <b>{maintenance}</b>",
        parse_mode=HTML,
        reply_markup=ReplyKeyboardMarkup([
            [KeyboardButton("🛠 Toggle Maintenance")],
            [KeyboardButton("🔙 Admin Panel")],
        ], resize_keyboard=True))

# ══════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════

def main():
    init()
    application = Application.builder().token(BOT_TOKEN).build()

    upload_conv = ConversationHandler(
        entry_points=[MessageHandler(filters.Document.ALL, file_handler)],
        states={
            ASK_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_name)],
        },
        fallbacks=[CommandHandler('start', cmd_start)],
        per_user=True,
    )

    rename_conv = ConversationHandler(
        entry_points=[MessageHandler(
            filters.TEXT & filters.Regex(r'^✏️ Rename \[TZ-\d+\]$'),
            rename_entry
        )],
        states={
            ASK_RENAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_rename)],
        },
        fallbacks=[CommandHandler('start', cmd_start)],
        per_user=True,
    )

    application.add_handler(CommandHandler('start', cmd_start))
    application.add_handler(upload_conv)
    application.add_handler(rename_conv)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, msg_handler))

    async def _post_init(app):
        await start_tasks(app)
    application.post_init = _post_init

    logger.info("🚀 TachZone Hosting Pro v2 চালু!")
    application.run_polling(drop_pending_updates=True)

if __name__ == '__main__':
    main()
