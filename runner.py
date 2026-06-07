# runner.py — TachZone Hosting Pro v2 (Fixed)

import os, sys, subprocess, shutil, psutil, time, logging, re
from database import get_bot, set_status

logger = logging.getLogger(__name__)

# সাধারণ Telegram bot-এ যেসব package বেশি ব্যবহার হয়
# import নাম → pip package নাম
KNOWN_PACKAGES = {
    'telegram':        'python-telegram-bot',
    'aiogram':         'aiogram',
    'pyrogram':        'pyrogram',
    'telethon':        'telethon',
    'flask':           'flask',
    'fastapi':         'fastapi',
    'uvicorn':         'uvicorn',
    'requests':        'requests',
    'aiohttp':         'aiohttp',
    'httpx':           'httpx',
    'dotenv':          'python-dotenv',
    'PIL':             'Pillow',
    'cv2':             'opencv-python',
    'numpy':           'numpy',
    'pandas':          'pandas',
    'sqlalchemy':      'SQLAlchemy',
    'peewee':          'peewee',
    'pymongo':         'pymongo',
    'redis':           'redis',
    'motor':           'motor',
    'tortoise':        'tortoise-orm',
    'bs4':             'beautifulsoup4',
    'lxml':            'lxml',
    'yaml':            'PyYAML',
    'toml':            'toml',
    'pytz':            'pytz',
    'dateutil':        'python-dateutil',
    'crypto':          'pycryptodome',
    'jwt':             'PyJWT',
    'googletrans':     'googletrans==4.0.0rc1',
    'gtts':            'gTTS',
    'speech_recognition': 'SpeechRecognition',
    'pydub':           'pydub',
    'qrcode':          'qrcode',
    'barcode':         'python-barcode',
    'psutil':          'psutil',
    'schedule':        'schedule',
    'apscheduler':     'APScheduler',
}

def _detect_imports(folder):
    """Python ফাইল স্ক্যান করে import করা packages বের করো"""
    imports = set()
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in ('__pycache__', '.git', 'node_modules')]
        for fname in files:
            if not fname.endswith('.py'):
                continue
            fpath = os.path.join(root, fname)
            try:
                content = open(fpath, encoding='utf-8', errors='ignore').read()
                # import telegram / from telegram import ...
                for m in re.finditer(r'^\s*(?:import|from)\s+([a-zA-Z_][a-zA-Z0-9_]*)', content, re.MULTILINE):
                    imports.add(m.group(1))
            except:
                pass
    return imports

def _auto_requirements(folder):
    """requirements.txt না থাকলে code থেকে detect করে বানাও"""
    req_path = os.path.join(folder, 'requirements.txt')
    if os.path.exists(req_path):
        return  # আগে থেকেই আছে

    imports = _detect_imports(folder)
    packages = []
    for imp in imports:
        if imp in KNOWN_PACKAGES:
            packages.append(KNOWN_PACKAGES[imp])

    if packages:
        # duplicate সরাও
        packages = list(dict.fromkeys(packages))
        with open(req_path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(packages) + '\n')
        logger.info(f"Auto requirements.txt তৈরি হয়েছে: {packages}")


def _kill(pid):
    """Windows ও Linux দুটোতেই কাজ করে"""
    if not pid:
        return

    # প্রথমে psutil দিয়ে children kill করো
    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
        for child in children:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        parent.kill()
    except psutil.NoSuchProcess:
        pass
    except Exception as e:
        logger.warning(f"_kill psutil error: {e}")

    # Windows-এ extra safety
    if sys.platform == 'win32':
        try:
            subprocess.call(
                ['taskkill', '/F', '/T', '/PID', str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except Exception as e:
            logger.warning(f"_kill taskkill error: {e}")
    else:
        # Linux-এ process group kill
        try:
            import signal
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except (ProcessLookupError, OSError):
            pass  # process already gone
        except Exception as e:
            logger.warning(f"_kill killpg error: {e}")

    # ০.৫ সেকেন্ড অপেক্ষা করো
    time.sleep(0.5)

def _is_alive(pid):
    if not pid:
        return False
    try:
        p = psutil.Process(pid)
        return p.is_running() and p.status() not in (
            psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD
        )
    except psutil.NoSuchProcess:
        return False
    except Exception:
        return False

def alive(bid):
    bot = get_bot(bid)
    if not bot or not bot['pid']:
        return False
    return _is_alive(bot['pid'])

def _needs_install(folder, lang):
    if lang == 'python':
        req  = os.path.join(folder, 'requirements.txt')
        flag = os.path.join(folder, '_tz_installed')
        if not os.path.exists(req):
            return False
        if not os.path.exists(flag):
            return True
        # requirements.txt নতুন হলে অথবা _tz_installed এর চেয়ে নতুন হলে install করো
        return os.path.getmtime(req) >= os.path.getmtime(flag)
    elif lang == 'node':
        pkg = os.path.join(folder, 'package.json')
        nm  = os.path.join(folder, 'node_modules')
        return os.path.exists(pkg) and not os.path.exists(nm)
    return False

def _install(folder, lang):
    if not _needs_install(folder, lang):
        return True, ""
    try:
        if lang == 'python':
            req = os.path.join(folder, 'requirements.txt')
            # shared lib dir — সব subprocess এখানে পাবে
            shared_lib = '/data/site-packages'
            os.makedirs(shared_lib, exist_ok=True)
            # PYTHONPATH-এ shared_lib যোগ করো যাতে subprocess import করতে পারে
            env = os.environ.copy()
            existing = env.get('PYTHONPATH', '')
            env['PYTHONPATH'] = shared_lib + (':' + existing if existing else '')
            result = subprocess.run(
                [sys.executable, '-m', 'pip', 'install', '-r', req, '-q',
                 '--target', shared_lib, '--no-warn-script-location'],
                timeout=300,
                capture_output=True,
                text=True,
                env=env
            )
            if result.returncode != 0:
                result = subprocess.run(
                    [sys.executable, '-m', 'pip', 'install', '-r', req, '-q',
                     '--user', '--no-warn-script-location'],
                    timeout=300,
                    capture_output=True,
                    text=True
                )
            if result.returncode == 0:
                open(os.path.join(folder, '_tz_installed'), 'w').close()
                return True, ""
            else:
                # ══════════════════════════════════════════════════════════
                # [BUG FIX #5] _install() এর error আগে silently swallow
                # হয়ে যেত। এখন error message return করা হচ্ছে।
                # ══════════════════════════════════════════════════════════
                err = result.stderr[-300:] if result.stderr else "Unknown pip error"
                logger.error(f"pip install failed: {err}")
                return False, err
        elif lang == 'node':
            result = subprocess.run(
                ['npm', 'install', '--prefix', folder, '-q'],
                timeout=300,
                capture_output=True,
                text=True
            )
            if result.returncode != 0:
                err = result.stderr[-300:] if result.stderr else "Unknown npm error"
                logger.error(f"npm install failed: {err}")
                return False, err
            return True, ""
    except subprocess.TimeoutExpired:
        logger.error(f"_install timeout for {folder}")
        return False, "Install timeout (5 min)"
    except Exception as e:
        logger.error(f"_install error: {e}")
        return False, str(e)
    return True, ""

def start(bid):
    bot = get_bot(bid)
    if not bot:
        return False, "বট পাওয়া যায়নি"

    folder    = bot['folder']
    main_file = bot['main_file']
    lang      = bot['lang']
    log_path  = os.path.join(folder, '_tz.log')

    # requirements.txt না থাকলে code থেকে auto detect করে বানাও
    if lang == 'python':
        _auto_requirements(folder)
        # auto-generate হলে flag delete করো যাতে install হয়
        flag = os.path.join(folder, '_tz_installed')
        if os.path.exists(flag):
            try: os.remove(flag)
            except: pass

    # main file আছে কিনা চেক করো
    main_full = os.path.join(folder, main_file)
    if not os.path.exists(main_full):
        return False, f"`{main_file}` ফাইল পাওয়া যায়নি"

    # আগেরটা চলছে থাকলে বন্ধ করো
    if alive(bid):
        stop(bid)
        time.sleep(0.5)

    ok, install_err = _install(folder, lang)
    if not ok:
        set_status(bid, 'stopped')
        logger.error(f"Install failed for {bid}: {install_err}")
        return False, f"❌ Requirements install হয়নি:\n<code>{install_err}</code>"

    if lang == 'python':
        cmd = [sys.executable, '-u', main_file]
    else:
        cmd = ['node', main_file]

    log_f = None
    try:
        # ══════════════════════════════════════════════════════════
        # [BUG FIX #6] Log file handle leak ঠিক করা হয়েছে।
        # আগে log_f খোলার পর process fail হলে file কখনো close
        # হতো না। এখন try/except-এ proper cleanup আছে।
        # ══════════════════════════════════════════════════════════
        log_f = open(log_path, 'a', encoding='utf-8', errors='replace')

        # PYTHONPATH সেট করো যাতে /data/site-packages থেকে import হয়
        shared_lib = '/data/site-packages'
        os.makedirs(shared_lib, exist_ok=True)
        run_env = os.environ.copy()
        existing_pp = run_env.get('PYTHONPATH', '')
        run_env['PYTHONPATH'] = shared_lib + (':' + existing_pp if existing_pp else '')
        kwargs = {'cwd': folder, 'env': run_env}

        if sys.platform == 'win32':
            kwargs['creationflags'] = (
                subprocess.CREATE_NEW_PROCESS_GROUP |
                subprocess.CREATE_NO_WINDOW
            )
        else:
            kwargs['start_new_session'] = True

        proc = subprocess.Popen(
            cmd,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            **kwargs
        )

        time.sleep(0.5)
        if proc.poll() is not None:
            set_status(bid, 'stopped')
            try:
                with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
                    err = f.read()[-500:]
            except:
                err = "Log পড়া যায়নি"
            return False, f"Process শুরু হয়নি:\n{err}"

        set_status(bid, 'running', proc.pid)
        return True, proc.pid

    except FileNotFoundError:
        set_status(bid, 'stopped')
        if lang == 'python':
            return False, "Python পাওয়া যায়নি"
        else:
            return False, "Node.js পাওয়া যায়নি। Node install করুন।"
    except Exception as e:
        set_status(bid, 'stopped')
        logger.error(f"start() error for {bid}: {e}")
        return False, str(e)
    finally:
        # log_f সবসময় close করো, process চলুক বা না চলুক
        if log_f and not log_f.closed:
            try:
                log_f.close()
            except:
                pass

def stop(bid):
    bot = get_bot(bid)
    if not bot:
        return False, "বট পাওয়া যায়নি"
    _kill(bot['pid'])
    set_status(bid, 'stopped')
    return True, "বন্ধ হয়েছে"

def restart(bid):
    stop(bid)
    time.sleep(0.8)
    return start(bid)

def get_logs(bid, lines=40):
    bot = get_bot(bid)
    if not bot:
        return "বট পাওয়া যায়নি"
    log = os.path.join(bot['folder'], '_tz.log')
    if not os.path.exists(log):
        return "এখনো কোনো log নেই।"
    try:
        with open(log, 'r', encoding='utf-8', errors='replace') as f:
            ls = f.readlines()
        result = ''.join(ls[-lines:]).strip()
        return result or "Log খালি।"
    except Exception as e:
        return f"Log error: {e}"

def clear_log(bid):
    bot = get_bot(bid)
    if not bot:
        return
    try:
        open(os.path.join(bot['folder'], '_tz.log'), 'w').close()
    except Exception as e:
        logger.warning(f"clear_log error: {e}")

def delete_files(bid):
    bot = get_bot(bid)
    if not bot:
        return
    stop(bid)
    time.sleep(1)
    if os.path.exists(bot['folder']):
        shutil.rmtree(bot['folder'], ignore_errors=True)

def server_stats():
    cpu  = psutil.cpu_percent(interval=0.5)
    ram  = psutil.virtual_memory()
    disk = psutil.disk_usage('.')
    uptime_sec = int(time.time() - psutil.boot_time())
    h, m = divmod(uptime_sec // 60, 60)
    d, h = divmod(h, 24)
    return {
        'cpu':        cpu,
        'ram_used':   round(ram.used   / 1024**3, 1),
        'ram_total':  round(ram.total  / 1024**3, 1),
        'ram_pct':    ram.percent,
        'disk_used':  round(disk.used  / 1024**3, 1),
        'disk_total': round(disk.total / 1024**3, 1),
        'uptime':     f"{d}d {h}h {m}m",
    }
