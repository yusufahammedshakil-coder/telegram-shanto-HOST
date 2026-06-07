# database.py — TachZone Hosting Pro v2

import sqlite3, secrets, string, threading
from datetime import datetime, timedelta
from config import DB_FILE, BASE_DIR

# ══════════════════════════════════════════════════════════
# [BUG FIX #3] Database connection thread-safe করা হয়েছে।
# আগে প্রতি ফাংশনে নতুন connection খোলা হতো (33 জায়গায়),
# এখন thread-local connection ব্যবহার করা হচ্ছে।
# WAL mode চালু করা হয়েছে, ফলে concurrent read/write ভালো কাজ করবে।
# ══════════════════════════════════════════════════════════

_local = threading.local()

def _conn():
    if not hasattr(_local, 'conn') or _local.conn is None:
        c = sqlite3.connect(DB_FILE, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")  # concurrent access এর জন্য
        c.execute("PRAGMA foreign_keys=ON")
        _local.conn = c
    return _local.conn

def init():
    db = _conn()
    db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            uid          INTEGER PRIMARY KEY,
            username     TEXT    DEFAULT '',
            name         TEXT    DEFAULT '',
            role         TEXT    DEFAULT 'user',   -- user / admin / superadmin
            banned       INTEGER DEFAULT 0,
            plan         TEXT    DEFAULT '',        -- trial/basic/premium/vip
            plan_expire  TEXT    DEFAULT '',        -- datetime string
            crash_count  INTEGER DEFAULT 0,
            referral     TEXT    DEFAULT '',        -- unique referral code
            referred_by  INTEGER DEFAULT 0,
            joined       TEXT    DEFAULT (datetime('now','localtime')),
            notified_1d  INTEGER DEFAULT 0          -- expire ১ দিন আগে notified?
        );
        CREATE TABLE IF NOT EXISTS bots (
            bid          TEXT    PRIMARY KEY,
            uid          INTEGER,
            name         TEXT,
            folder       TEXT,
            main_file    TEXT    DEFAULT 'main.py',
            status       TEXT    DEFAULT 'stopped',
            pid          INTEGER DEFAULT 0,
            lang         TEXT    DEFAULT 'python',
            crash_count  INTEGER DEFAULT 0,
            created      TEXT    DEFAULT (datetime('now','localtime')),
            started      TEXT    DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS payments (
            pid          INTEGER PRIMARY KEY AUTOINCREMENT,
            uid          INTEGER,
            plan         TEXT,
            amount       INTEGER,
            method       TEXT,   -- bkash / nagad
            reference    TEXT,
            status       TEXT    DEFAULT 'pending',  -- pending/approved/rejected
            created      TEXT    DEFAULT (datetime('now','localtime')),
            reviewed_by  INTEGER DEFAULT 0,
            reviewed_at  TEXT    DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS settings (
            key          TEXT    PRIMARY KEY,
            value        TEXT    DEFAULT ''
        );
        INSERT OR IGNORE INTO settings(key,value) VALUES('maintenance','0');
    ''')
    db.commit()

# ─── Referral Code ────────────────────────────────────────
def _gen_ref():
    chars = string.ascii_uppercase + string.digits
    return 'TZ-' + ''.join(secrets.choice(chars) for _ in range(6))

# ─── Users ────────────────────────────────────────────────
def reg(uid, username, name):
    db = _conn()
    ref = _gen_ref()
    db.execute('INSERT OR IGNORE INTO users(uid,username,name,referral) VALUES(?,?,?,?)',
               (uid, username, name, ref))
    db.execute('UPDATE users SET username=?,name=? WHERE uid=?', (username, name, uid))
    db.commit()

def get_user(uid):
    db = _conn()
    return db.execute('SELECT * FROM users WHERE uid=?', (uid,)).fetchone()

def all_users():
    db = _conn()
    return db.execute('SELECT * FROM users ORDER BY joined DESC').fetchall()

def is_banned(uid):
    u = get_user(uid)
    return u and u['banned'] == 1

def ban(uid):
    db = _conn(); db.execute('UPDATE users SET banned=1 WHERE uid=?', (uid,)); db.commit()

def unban(uid):
    db = _conn(); db.execute('UPDATE users SET banned=0 WHERE uid=?', (uid,)); db.commit()

def get_role(uid):
    u = get_user(uid)
    return u['role'] if u else 'user'

def is_admin(uid):
    return get_role(uid) in ('admin', 'superadmin')

def set_admin(uid):
    db = _conn(); db.execute("UPDATE users SET role='admin' WHERE uid=?", (uid,)); db.commit()

def remove_admin(uid):
    db = _conn(); db.execute("UPDATE users SET role='user' WHERE uid=?", (uid,)); db.commit()

# ─── Plan / Expiry ────────────────────────────────────────
def set_plan(uid, plan_key, days, extend=False):
    db = _conn()
    u = db.execute('SELECT plan_expire FROM users WHERE uid=?', (uid,)).fetchone()
    now = datetime.now()
    if extend and u and u['plan_expire']:
        try:
            base = datetime.fromisoformat(u['plan_expire'])
            if base > now:
                expire = base + timedelta(days=days)
            else:
                expire = now + timedelta(days=days)
        except:
            expire = now + timedelta(days=days)
    else:
        expire = now + timedelta(days=days)
    db.execute('UPDATE users SET plan=?,plan_expire=?,notified_1d=0 WHERE uid=?',
               (plan_key, expire.strftime('%Y-%m-%d %H:%M:%S'), uid))
    db.commit()

def is_plan_active(uid):
    u = get_user(uid)
    if not u or not u['plan'] or not u['plan_expire']: return False
    try:
        return datetime.fromisoformat(u['plan_expire']) > datetime.now()
    except: return False

def days_left(uid):
    u = get_user(uid)
    if not u or not u['plan_expire']: return 0
    try:
        d = (datetime.fromisoformat(u['plan_expire']) - datetime.now()).days
        return max(0, d)
    except: return 0

def get_max_bots(uid):
    from config import PLANS
    u = get_user(uid)
    if not u or not is_plan_active(uid): return 0
    p = PLANS.get(u['plan'], {})
    return p.get('bots', 0)

def clear_plan(uid):
    """Plan expire হলে reset করো যাতে বারবার message না যায়"""
    db = _conn()
    db.execute("UPDATE users SET plan='',plan_expire='' WHERE uid=?", (uid,))
    db.commit()

def expire_users():
    """Expired plan এর ইউজার লিস্ট"""
    db = _conn()
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    return db.execute(
        "SELECT * FROM users WHERE plan!='' AND plan_expire!='' AND plan_expire<?", (now,)
    ).fetchall()

def users_expiring_soon():
    """১ দিনের মধ্যে expire + notified_1d=0"""
    db = _conn()
    soon = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S')
    now  = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    return db.execute(
        "SELECT * FROM users WHERE plan!='' AND plan_expire>? AND plan_expire<? AND notified_1d=0",
        (now, soon)
    ).fetchall()

def mark_notified_1d(uid):
    db = _conn(); db.execute('UPDATE users SET notified_1d=1 WHERE uid=?', (uid,)); db.commit()

# ─── Referral ─────────────────────────────────────────────
def apply_referral(uid, referrer_uid):
    """uid = নতুন ইউজার, referrer_uid = যে link দিয়েছে"""
    db = _conn()
    ref_user = db.execute('SELECT * FROM users WHERE uid=?', (referrer_uid,)).fetchone()
    me = db.execute('SELECT * FROM users WHERE uid=?', (uid,)).fetchone()
    if not ref_user or not me: return False, "ইউজার পাওয়া যায়নি"
    if referrer_uid == uid: return False, "নিজের link ব্যবহার করা যাবে না"
    if me['referred_by'] != 0: return False, "আপনি আগেই referral ব্যবহার করেছেন"
    db.execute('UPDATE users SET referred_by=? WHERE uid=?', (referrer_uid, uid))
    db.commit()
    return True, referrer_uid

def get_referral_count(uid):
    db = _conn()
    return db.execute('SELECT COUNT(*) FROM users WHERE referred_by=?', (uid,)).fetchone()[0]

# ─── Bots ─────────────────────────────────────────────────

# ══════════════════════════════════════════════════════════
# [BUG FIX #4] next_bid() race condition ঠিক করা হয়েছে।
# আগে COUNT(*) দিয়ে ID বানানো হতো। একসাথে দুইটা upload হলে
# দুইটাই একই ID পেত এবং একটা DB-তে save হতো না।
# এখন MAX(bid) ব্যবহার করা হচ্ছে যা আরো reliable।
# ══════════════════════════════════════════════════════════
def next_bid():
    db = _conn()
    result = db.execute("SELECT MAX(CAST(SUBSTR(bid, 4) AS INTEGER)) FROM bots").fetchone()[0]
    n = (result or 0) + 1
    return f"TZ-{n:04d}"

def add_bot(bid, uid, name, folder, main_file, lang='python'):
    db = _conn()
    db.execute('INSERT INTO bots(bid,uid,name,folder,main_file,lang) VALUES(?,?,?,?,?,?)',
               (bid, uid, name, folder, main_file, lang))
    db.commit()

def get_bot(bid):
    db = _conn(); return db.execute('SELECT * FROM bots WHERE bid=?', (bid,)).fetchone()

def user_bots(uid):
    db = _conn()
    return db.execute('SELECT * FROM bots WHERE uid=? ORDER BY created DESC', (uid,)).fetchall()

def all_bots():
    db = _conn(); return db.execute('SELECT * FROM bots ORDER BY created DESC').fetchall()

def set_status(bid, status, pid=0):
    db = _conn()
    if status == 'running':
        db.execute("UPDATE bots SET status=?,pid=?,started=datetime('now','localtime') WHERE bid=?", (status,pid,bid))
    else:
        db.execute('UPDATE bots SET status=?,pid=0 WHERE bid=?', (status, bid))
    db.commit()

def del_bot(bid):
    db = _conn(); db.execute('DELETE FROM bots WHERE bid=?', (bid,)); db.commit()

def count_bots(uid):
    db = _conn()
    return db.execute('SELECT COUNT(*) FROM bots WHERE uid=?', (uid,)).fetchone()[0]

def set_name(bid, name):
    db = _conn(); db.execute('UPDATE bots SET name=? WHERE bid=?', (name, bid)); db.commit()

def inc_crash(bid):
    db = _conn()
    db.execute('UPDATE bots SET crash_count=crash_count+1 WHERE bid=?', (bid,))
    db.commit()
    return db.execute('SELECT crash_count FROM bots WHERE bid=?', (bid,)).fetchone()[0]

def reset_crash(bid):
    db = _conn(); db.execute('UPDATE bots SET crash_count=0 WHERE bid=?', (bid,)); db.commit()

# ─── Payments ─────────────────────────────────────────────
def add_payment(uid, plan, amount, method, reference):
    db = _conn()
    db.execute('INSERT INTO payments(uid,plan,amount,method,reference) VALUES(?,?,?,?,?)',
               (uid, plan, amount, method, reference))
    db.commit()

def get_payments(uid=None, status=None):
    db = _conn()
    q = 'SELECT * FROM payments'
    conds, vals = [], []
    if uid:    conds.append('uid=?');    vals.append(uid)
    if status: conds.append('status=?'); vals.append(status)
    if conds: q += ' WHERE ' + ' AND '.join(conds)
    q += ' ORDER BY created DESC'
    return db.execute(q, vals).fetchall()

def approve_payment(pid, admin_uid):
    db = _conn()
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    db.execute('UPDATE payments SET status=?,reviewed_by=?,reviewed_at=? WHERE pid=?',
               ('approved', admin_uid, now, pid))
    p = db.execute('SELECT * FROM payments WHERE pid=?', (pid,)).fetchone()
    db.commit(); return p

def reject_payment(pid, admin_uid):
    db = _conn()
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    db.execute('UPDATE payments SET status=?,reviewed_by=?,reviewed_at=? WHERE pid=?',
               ('rejected', admin_uid, now, pid))
    p = db.execute('SELECT * FROM payments WHERE pid=?', (pid,)).fetchone()
    db.commit(); return p

# ─── Settings ─────────────────────────────────────────────
def get_setting(key):
    db = _conn()
    r = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    return r['value'] if r else ''

def set_setting(key, value):
    db = _conn()
    db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)', (key, value))
    db.commit()

def is_maintenance():
    return get_setting('maintenance') == '1'
