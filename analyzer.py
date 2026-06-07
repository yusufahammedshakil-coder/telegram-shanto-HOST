# analyzer.py — TachZone Hosting Pro v2 (Fixed)

import os, zipfile, shutil

PYTHON_MAINS = ['main.py', 'bot.py', 'app.py', 'run.py', 'start.py', 'index.py', '__main__.py']
NODE_MAINS   = ['index.js', 'bot.js', 'app.js', 'main.js', 'server.js', 'start.js']

def extract(zip_path, dest):
    os.makedirs(dest, exist_ok=True)

    # ══════════════════════════════════════════════════════════
    # [BUG FIX #2] ZIP Slip vulnerability ঠিক করা হয়েছে।
    # আগে z.extractall(dest) সরাসরি ব্যবহার করা হতো।
    # কেউ যদি ZIP-এর ভেতরে ../../etc/passwd এর মতো path দেয়,
    # তাহলে সার্ভারের যেকোনো ফাইল overwrite হতে পারত।
    # এখন প্রতিটি entry আলাদাভাবে চেক করে extract করা হচ্ছে।
    # ══════════════════════════════════════════════════════════
    dest_abs = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path, 'r') as z:
        for member in z.infolist():
            target_path = os.path.realpath(os.path.join(dest_abs, member.filename))
            # Zip slip চেক: target path অবশ্যই dest এর ভেতরে থাকতে হবে
            if not target_path.startswith(dest_abs + os.sep) and target_path != dest_abs:
                raise ValueError(f"❌ Unsafe ZIP path detected: {member.filename}")
            z.extract(member, dest_abs)

    _flatten(dest)

def _flatten(folder):
    """
    ZIP-এর ভেতরে শুধু একটা subfolder থাকলে সেটা উপরে তুলে আনো।
    Fix: multiple subfolders থাকলে আর flatten করবে না।
    """
    for _ in range(8):
        try:
            items = os.listdir(folder)
        except:
            break

        dirs  = [i for i in items
                 if os.path.isdir(os.path.join(folder, i))
                 and not i.startswith('.')
                 and i not in ('__pycache__', 'node_modules', '.git')]
        files = [i for i in items
                 if os.path.isfile(os.path.join(folder, i))]

        # শুধু তখনই flatten করো যখন ঠিক ১টা dir আর ০টা file আছে
        if len(dirs) == 1 and len(files) == 0:
            sub = os.path.join(folder, dirs[0])
            moved = False
            for f in os.listdir(sub):
                src = os.path.join(sub, f)
                dst = os.path.join(folder, f)
                if not os.path.exists(dst):
                    shutil.move(src, dst)
                    moved = True
            if moved:
                try:
                    shutil.rmtree(sub)
                except:
                    pass
        else:
            break  # আর flatten করা লাগবে না

def detect(folder):
    info = {
        'lang': None,
        'main': None,
        'framework': None,
        'files': [],
        'error': None
    }

    if not os.path.exists(folder):
        info['error'] = 'ফোল্ডার পাওয়া যায়নি'
        return info

    all_files = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs
                   if d not in ('__pycache__', '.git', 'node_modules')]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), folder)
            all_files.append(rel.replace('\\', '/'))  # Windows path fix

    info['files'] = all_files

    py_files = [f for f in all_files if f.endswith('.py')]
    js_files = [f for f in all_files if f.endswith('.js')]

    if py_files:
        info['lang'] = 'python'

        # root-এ আছে কিনা আগে দেখো (priority)
        root_files = [f for f in all_files if '/' not in f]

        for m in PYTHON_MAINS:
            if m in root_files:
                info['main'] = m
                break

        # root-এ না থাকলে subdirectory-তে খোঁজো
        if not info['main']:
            for m in PYTHON_MAINS:
                matches = [f for f in all_files if f.endswith('/' + m)]
                if matches:
                    info['main'] = matches[0]
                    break

        # এখনো না পেলে যেকোনো root .py
        if not info['main']:
            root_py = [f for f in root_files if f.endswith('.py') and not f.startswith('_')]
            if root_py:
                info['main'] = root_py[0]
            elif py_files:
                info['main'] = py_files[0]

        # Framework detect
        req = os.path.join(folder, 'requirements.txt')
        req_txt = ''
        if os.path.exists(req):
            try:
                req_txt = open(req, encoding='utf-8', errors='ignore').read().lower()
            except:
                pass

        for pyf in py_files[:5]:
            try:
                req_txt += open(os.path.join(folder, pyf), encoding='utf-8', errors='ignore').read().lower()
            except:
                pass

        if 'python-telegram-bot' in req_txt or 'from telegram' in req_txt:
            info['framework'] = 'python-telegram-bot'
        elif 'aiogram' in req_txt:
            info['framework'] = 'aiogram'
        elif 'pyrogram' in req_txt:
            info['framework'] = 'pyrogram'
        elif 'telethon' in req_txt:
            info['framework'] = 'telethon'

    elif js_files and any('package.json' in f for f in all_files):
        info['lang'] = 'node'

        root_files = [f for f in all_files if '/' not in f]

        for m in NODE_MAINS:
            if m in root_files:
                info['main'] = m
                break

        if not info['main']:
            for m in NODE_MAINS:
                matches = [f for f in all_files if f.endswith('/' + m)]
                if matches:
                    info['main'] = matches[0]
                    break

        if not info['main']:
            root_js = [f for f in root_files if f.endswith('.js')]
            if root_js:
                info['main'] = root_js[0]

    if not info['lang']:
        info['error'] = 'কোনো Python বা Node.js ফাইল পাওয়া যায়নি'
    elif not info['main']:
        info['error'] = 'main ফাইল খুঁজে পাওয়া যায়নি'

    return info
