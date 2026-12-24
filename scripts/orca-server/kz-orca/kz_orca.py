#!/usr/bin/env python3
"""
kz_orca - layout builder|reviewer|debug va vong review tu dong cho Orca SERVER
tren kztek-build (Ubuntu 18.04). Ban Linux cua scripts/orca/*.ps1 tren laptop.

Mot file, nhieu lenh con:

  watch                  daemon (systemd kz-orca-watcher): bam project -> dung layout,
                         client dong tab layout -> cho ngu han, Orca server khoi dong
                         lai -> cho moi project ngu, project khong chay gi qua
                         IDLE_SLEEP_MIN phut -> cho ngu
  layout <path>          dung layout cho mot project (bo qua neu da lanh)
  sleep  <path>          cho project ngu: dong het terminal bang --all
  register <role> <path> pane.sh goi luc pane khoi dong: ghi vai tro vao so dang ky
  claude-args <role> <path>  pane.sh goi: in tham so cho claude (resume dung phien)
  session-start          hook SessionStart: ghi ma phien theo vai tro
  relay                  hook Stop: builder xong -> reviewer; reviewer xong -> builder

KHAC LAPTOP - do that 29/10/2026:
  - 'orca terminal rename' tren Linux DE TEN MOI PANE trong tab thanh ten tab, nen
    KHONG nhan vai tro bang ten pane duoc. Moi pane tu ghi vai tro + ORCA_TERMINAL_HANDLE
    vao so dang ky (panes.json); moi thu tra so nay.
  - Khong co 'check-ignore' / 'sidebar_worktree_activate' trong trace cua server. Tin
    hieu "dang xem project" la 'git status' chay trong worktree do (client lam moi
    dinh ky, CHI cho worktree dang xem: ~15 s do 29/10, ~60 s do 10/11).
  - Bam project tren sidebar (ca bam lai project dang xem) -> 'git for-each-ref' trong
    worktree do. Lenh nay KHONG chay dinh ky (do 10/11: khoang cach giua cac lan bat
    thuong, 3 s .. vai ngay) -> dung lam tin hieu "nguoi dung bam".
  - Orca 1.4.277 (28/11/2026): gan nhu MOI git.exec co "git.admission_tier":"status" (ca
    'worktree list' chay nen cho tung project) -> phai khop DUNG "git.subcommand". Het lam
    moi status dinh ky. for-each-ref con chay nen cho nhieu worktree trong 1-3 s.
  - Client dong tab -> 'runtime.session-tabs.close' kem deviceId + tabId. Lenh dong chay
    tai server (chinh watcher nay) KHONG ghi su kien nay -> khong tu hieu nham minh.
"""

import fcntl
import io
import json
import os
import re
import subprocess
import sys
import time
import uuid

HOME = os.path.expanduser('~')
# Goi THANG launcher, khong qua ~/.local/bin/orca: tu Orca 1.4.277 file do la "dispatcher",
# ngoai pane Orca (watcher chay bang systemd) no do PATH va exec /usr/bin/orca = trinh doc
# man hinh GNOME -> 'status' loi mai, watcher ket o buoc cho runtime (28/11/2026).
ORCA = os.path.join(HOME, '.local', 'opt', 'orca', 'app', 'resources', 'bin', 'orca-ide')
BASE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HOME, '.local', 'state', 'kz-orca')
PANES = os.path.join(STATE, 'panes.json')
SESSIONS = os.path.join(STATE, 'sessions.json')
WATCH_STATE = os.path.join(STATE, 'watch.json')
LOG = os.path.join(STATE, 'kz-orca.log')
TRACE = os.path.join(HOME, '.config', 'orca', 'logs', 'main.trace.ndjson')
PROJECTS_FILE = os.path.join(BASE, 'projects.json')
REVIEWER_PROMPT = os.path.join(BASE, 'reviewer-prompt.md')
ROLES = ('builder', 'reviewer', 'debug')

# Mot "lan xem" project ket thuc khi khong thay git status cua no trong chung nay giay.
# Client lam moi ~60 s mot lan khi dang xem (do 10/11/2026; 29/10 la ~15 s). Duoi 60 s
# thi MOI lan lam moi deu thanh "lan xem moi" -> project vua ngu tu dung lai sau <=60 s.
VIEW_GAP = 90
# Hai lan 'for-each-ref' cach nhau it hon chung nay giay coi la cung mot cu bam (moi cu
# bam chay 2-3 lenh; neu roi vao 2 lan doc trace thi lan sau den sau khi da dung layout).
CLICK_GAP = 15
# Cho Orca khoi phuc tab cu xong (pane tu dang ky vai tro) truoc khi ket luan project
# hong va dung lai. Chi cho khi project da co terminal; project trong thi dung ngay.
RESTORE_SETTLE = 8
# Tu cho ngu project khong chay gi trong chung nay phut (0 = tat). "Chay" = pane co tien
# trinh dang lam (Claude goi tool, debug chay lenh), Claude vua ghi transcript, pane debug
# vua co output, nguoi dung vua bam / xem project. Kiem tra moi IDLE_CHECK giay.
IDLE_SLEEP_MIN = 60
IDLE_CHECK = 60
# Client 1.4.277 lam moi nen: for-each-ref cho NHIEU worktree trong 1-3 s (do 30/11/2026:
# KzFlashTool, kz_e32, smart_lock cung mot giay). Cu bam that chi cham 1 worktree.
FER_BURST = 3
GIT_SUB = re.compile(r'"git\.subcommand":"([^"]+)"')
# Nguoi dung bam Sleep cua Orca: moi pane da dang ky chet nhung tab + ban ghi agent van con.
# Moi SLEPT_CHECK giay xem, thay 2 lan lien tiep thi don nhu watcher cho ngu.
SLEPT_CHECK = 5
MAX_ROUNDS = 3
MARKER = '[auto-review]'


# ---------------------------------------------------------------- tien ich chung
def log(msg):
    os.makedirs(STATE, exist_ok=True)
    with io.open(LOG, 'a', encoding='utf-8') as f:
        f.write('%s  %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg))


def norm(p):
    return os.path.normpath(os.path.expanduser(p)).rstrip('/')


def load_json(path, default):
    try:
        with io.open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def update_json(path, fn, default):
    """Doc-sua-ghi co khoa: ba pane khoi dong cung luc cung ghi panes.json."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path + '.lock', 'w') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        data = load_json(path, default)
        new = fn(data)
        # KHONG viet 'fn(data) or data': loc het thi fn tra {} - rong la "falsy" nen
        # giu lai du lieu cu. Da gap: dong project xong so dang ky van con pane chet.
        if new is not None:
            data = new
        tmp = path + '.tmp'
        with io.open(tmp, 'w', encoding='utf-8') as f:
            f.write(json.dumps(data, ensure_ascii=False, indent=1))
        os.replace(tmp, path)
        return data


def run(argv, timeout=60):
    """Chay lenh, tra (returncode, stdout chuoi). Tu giai ma UTF-8: Python 3.6 tren
    18.04 voi locale C mac dinh giai ma ASCII -> vo ngay khi gap tieng Viet (do that:
    'terminal list' co tieu de tab tieng Viet). KHONG dung universal_newlines."""
    p = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, timeout=timeout)
    return p.returncode, p.stdout.decode('utf-8', 'replace')


def orca(*args):
    """Goi orca CLI cua server, tra ve JSON (None neu loi). stdin dong: CLI khong doc."""
    try:
        return json.loads(run([ORCA] + list(args) + ['--json'])[1])
    except Exception:
        return None


def terminals():
    r = orca('terminal', 'list')
    if not r or not r.get('ok'):
        return None
    # Tu Orca 1.4.318 (do tren PC 22/12/2026) pane da ngu (Sleep) VAN nam trong list, kem
    # ptyId=null, connected=false, verdict='exited' - tinh la song thi khong bao gio dung lai.
    return [t for t in r['result']['terminals'] if not t.get('orphaned')
            and t.get('verdict') != 'exited'
            and not (t.get('ptyId') is None and t.get('connected') is False)]


def projects():
    return [dict(p, path=norm(p['path'])) for p in load_json(PROJECTS_FILE, [])]


def project_of(path):
    path = norm(path)
    for p in projects():
        if path == p['path'] or path.startswith(p['path'] + '/'):
            return p
    return None


def claude_dir(path):
    return os.path.join(HOME, '.claude', 'projects', re.sub(r'[^A-Za-z0-9]', '-', norm(path)))


def session_exists(path, sid):
    return bool(sid) and os.path.isfile(os.path.join(claude_dir(path), sid + '.jsonl'))


def live_roles(path, terms):
    """Vai tro dang song trong project = so dang ky giao voi terminal dang song."""
    live = {t['handle'] for t in terms if norm(t.get('worktreePath', '')) == path}
    reg = load_json(PANES, {})
    return {v['role']: h for h, v in reg.items() if h in live and v.get('path') == path}


# ---------------------------------------------------------------- layout / ngu
def handle_of(r):
    if not r or not r.get('ok'):
        return None
    res = r['result']
    # 'create' tra result.terminal.handle, 'split' tra result.split.handle (do 29/10)
    return (res.get('terminal') or res.get('split') or res).get('handle')


def build_layout(path, why=''):
    p = project_of(path)
    if not p:
        return False
    path = p['path']
    roles = p.get('roles') or list(ROLES)
    terms = terminals()
    if terms is None:
        log('LOI: khong doc duoc terminal list')
        return False
    alive = {t['handle'] for t in terms}
    # Chi bo pane chet CUA project nay. Bo ca pane chet project khac la xoa dau vet Orca
    # Sleep truoc khi slept_projects kip thay: 24/12/2026 E02 bi Sleep 13:30:08, nguoi dung
    # sang RV1126B 13:30:12 -> build_layout(RV1126B) xoa so E02 -> tab ngu E02 o lai, bam
    # E02 luc 14:47 Orca tu danh thuc tab cu, watcher giet + dung moi, client dong tab moi.
    update_json(PANES, lambda d: {h: v for h, v in d.items()
                                  if h in alive or v.get('path') != path}, {})
    have = live_roles(path, terms)
    if all(r in have for r in roles):
        return False                                   # da lanh

    mine = [t for t in terms if norm(t.get('worktreePath', '')) == path]
    if mine:
        # Co the Orca DANG khoi phuc tab cu: pane khoi phuc chay lai pane.sh va tu dang ky
        # vai tro sau vai giay. Danh gia ngay thi giet dung tab client vua gan vao -> client
        # hien "Reconnecting to remote runtime" toi 1 phut. Do that 29/10/2026: smart_lock
        # khoi phuc 12:00:26, watcher giet + dung lai 12:00:27.
        deadline = time.time() + RESTORE_SETTLE
        while time.time() < deadline:
            time.sleep(1)
            terms = terminals()
            if terms is None:
                break
            if all(r in live_roles(path, terms) for r in roles):
                log('%s: Orca da khoi phuc du pane - giu nguyen' % p['name'])
                return False
        mine = [t for t in (terms or []) if norm(t.get('worktreePath', '')) == path]
    # --all: xoa luon tab, layout va resume record (PITFALLS #4). Goi ca khi khong con
    # terminal song: tab Orca Sleep de lai khong hien trong terminal list, giu lai thi bam
    # project Orca danh thuc tab cu + watcher dung tab moi = 4 agent (EV_CS 15/12/2026).
    orca('terminal', 'close', '--worktree', 'path:' + path, '--all')
    forget_panes(path)

    cmd = lambda role: '. %s %s' % (os.path.join(BASE, 'pane.sh'), role)
    # KHONG dat --title luc tao: co --title thi pane khong nhan ten OSC cua tien trinh
    first = handle_of(orca('terminal', 'create', '--worktree', 'path:' + path, '--command', cmd(roles[0])))
    if not first:
        log('LOI: tao pane %s cho %s that bai' % (roles[0], p['name']))
        return False
    # Dua tab len truoc ngay sau pane dau - nguoi dung thay som hon
    orca('terminal', 'switch', '--terminal', first)
    prev = first
    for i, role in enumerate(roles[1:], start=1):
        h = handle_of(orca('terminal', 'split', '--terminal', prev,
                           '--direction', 'vertical' if i == 1 else 'horizontal', '--command', cmd(role)))
        if not h:
            log('LOI: tao pane %s cho %s that bai' % (role, p['name']))
            break
        prev = h
    orca('terminal', 'rename', '--terminal', first, '--title', p['name'])
    log('dung layout %s%s' % (p['name'], ' (' + why + ')' if why else ''))
    return True


def sleep_project(path, why=''):
    p = project_of(path)
    if not p:
        return
    # Dong ca khi khong con terminal song - xem build_layout (tab Orca Sleep de lai)
    orca('terminal', 'close', '--worktree', 'path:' + p['path'], '--all')
    forget_panes(p['path'])
    log('cho ngu %s%s' % (p['name'], ' (' + why + ')' if why else ''))


def layout_tab(path, tab):
    """Tab vua dong co chua pane vai tro (builder/reviewer/debug) da dang ky khong. Doc so
    dang ky KHONG loc pane chet: pane vua bi dong van con ghi tab cua no. Khong chac thi
    tra False - bo sot chi la khong don, con nham thi giet ca project."""
    return any(v.get('tab') == tab for v in load_json(PANES, {}).values()
               if v.get('path') == path)


def forget_panes(path):
    update_json(PANES, lambda d: {h: v for h, v in d.items() if v.get('path') != path}, {})


def slept_projects(terms):
    """Project quan ly co pane da dang ky ma khong pane nao con song. Do 15/12/2026: nut
    Sleep cua Orca giet ca 3 pane trong 1 s, giu tab + ban ghi agent (agent list: 'done');
    bam lai thi Orca tu danh thuc tab cu bang lenh resume rieng (khong qua pane.sh) trong
    khi watcher dung them layout moi -> sidebar hien 4-5 agent."""
    alive = {t['handle'] for t in terms}
    reg = load_json(PANES, {})
    paths = {v.get('path') for v in reg.values()} & {p['path'] for p in projects()}
    return {path for path in paths
            if not any(h in alive for h, v in reg.items() if v.get('path') == path)}


# ---------------------------------------------------------------- tu ngu khi ranh
def busy_handles(handles):
    """Pane nao dang chay gi do (doc /proc). Moi tien trinh trong pane mang bien
    ORCA_TERMINAL_HANDLE cua pane. Khong tinh: shell goc (session leader, cha ngoai pane),
    chinh Claude va shell boc Claude. Do 30/11/2026: Claude ranh KHONG co tien trinh con,
    dang goi tool thi co (bash -c, cung la session leader nhung cha la claude); debug ranh
    chi co bash. Tien trinh nen bi doi cha (nohup, &) van mang bien -> van tinh."""
    handles = set(handles)
    owner, parent, name, state, sess = {}, {}, {}, {}, {}
    for d in os.listdir('/proc'):
        if not d.isdigit():
            continue
        pid = int(d)
        try:
            with open('/proc/%d/environ' % pid, 'rb') as f:
                m = re.search(rb'(?:^|\0)ORCA_TERMINAL_HANDLE=([^\0]*)', f.read())
            h = m.group(1).decode('ascii', 'replace') if m else None
            if h not in handles:
                continue
            with open('/proc/%d/stat' % pid) as f:
                st = f.read()
        except Exception:
            continue
        rest = st[st.rfind(')') + 2:].split()          # state ppid pgrp session ...
        owner[pid], name[pid] = h, st[st.find('(') + 1:st.rfind(')')]
        state[pid], parent[pid], sess[pid] = rest[0], int(rest[1]), int(rest[3])
    wrap = set()                                       # claude + to tien boc no trong pane
    for pid in owner:
        if name[pid] == 'claude':
            q = pid
            while q in owner and q not in wrap:
                wrap.add(q)
                q = parent[q]
    busy = set()
    for pid, h in owner.items():
        root = sess[pid] == pid and owner.get(parent[pid]) != h
        if not root and pid not in wrap and state[pid] != 'Z':
            busy.add(h)
    return busy


def transcript_time(path):
    """Lan cuoi Claude (bat ky phien nao cua project) ghi transcript."""
    try:
        return max(e.stat().st_mtime for e in os.scandir(claude_dir(path))
                   if e.name.endswith('.jsonl'))
    except (OSError, ValueError):
        return 0


def idle_projects(active, since):
    """Project quan ly dang co terminal ma khong chay gi qua IDLE_SLEEP_MIN phut.
    active: path -> lan cuoi nguoi dung bam / xem (watcher ghi); since: luc watcher chay."""
    terms = terminals()
    if not terms:
        return []
    busy = busy_handles(t['handle'] for t in terms)
    reg = load_json(PANES, {})
    now = time.time()
    out = []
    for p in projects():
        mine = [t for t in terms if norm(t.get('worktreePath', '')) == p['path']]
        if not mine:
            continue
        if any(t['handle'] in busy for t in mine):
            active[p['path']] = now
            continue
        # Output chi tinh pane KHONG phai builder/reviewer: Claude ve lai man hinh moi khi
        # client noi lai (do 30/11: moi pane Claude cung co output mot luc, debug thi khong)
        outs = [(t.get('lastOutputAt') or 0) / 1000.0 for t in mine
                if reg.get(t['handle'], {}).get('role') not in ('builder', 'reviewer')]
        last = max([active.get(p['path'], since), transcript_time(p['path'])] + outs)
        if now - last >= IDLE_SLEEP_MIN * 60:
            out.append(p['path'])
    return out


def trace_time(line):
    m = re.search(r'"startTimeUnixNano":"(\d+)"', line)
    return int(m.group(1)) / 1e9 if m else 0


def fer_burst(line, path):
    """Cac worktree KHAC cung chay for-each-ref trong +-FER_BURST s quanh dong nay (doc
    duoi trace, cho du FER_BURST s sau moc cua dong). Khac rong = client lam moi nen."""
    t = trace_time(line)
    wait = t + FER_BURST + 0.5 - time.time()
    if wait > 0:
        time.sleep(min(wait, FER_BURST + 1))
    others = set()
    try:
        with io.open(TRACE, 'rb') as f:
            f.seek(max(0, os.path.getsize(TRACE) - 512 * 1024))
            tail = f.read().decode('utf-8', 'replace')
    except OSError:
        return others
    for l in tail.split('\n'):
        sub = GIT_SUB.search(l)
        if sub and sub.group(1) == 'for-each-ref' and abs(trace_time(l) - t) <= FER_BURST:
            m = re.search(r'"cwd":"([^"]+)"', l)
            if m and norm(m.group(1)) != path:
                others.add(norm(m.group(1)))
    return others


# ---------------------------------------------------------------- pane.sh goi
def cmd_register(role, path):
    h = os.environ.get('ORCA_TERMINAL_HANDLE')
    if not h:
        return
    p = project_of(path)
    entry = {'role': role, 'path': p['path'] if p else norm(path),
             'tab': os.environ.get('ORCA_TAB_ID', ''), 'ts': int(time.time())}
    update_json(PANES, lambda d: dict(d, **{h: entry}), {})


def cmd_claude_args(role, path):
    p = project_of(path)
    root = p['path'] if p else norm(path)
    sid = load_json(SESSIONS, {}).get(root, {}).get(role)
    args = ['--permission-mode', 'auto', '--model', "'opus[1m]'"]
    if role == 'reviewer' and os.path.isfile(REVIEWER_PROMPT):
        args += ['--append-system-prompt-file', "'%s'" % REVIEWER_PROMPT]
    cdir = claude_dir(root)
    has_history = os.path.isdir(cdir) and any(f.endswith('.jsonl') for f in os.listdir(cdir))
    if session_exists(root, sid):
        args += ['--resume', sid]
    elif role == 'builder' and has_history:
        # --continue o thu muc chua co phien nao thi Claude thoat (PITFALLS 10c)
        args += ['--continue']
    print(' '.join(args))


def cmd_session_start():
    role = os.environ.get('KZ_ROLE')
    root = os.environ.get('KZ_PROJECT_DIR')
    try:
        hook = json.load(io.TextIOWrapper(sys.stdin.buffer, encoding='utf-8'))
    except Exception:
        return
    if role not in ('builder', 'reviewer') or not root or not hook.get('session_id'):
        return
    root = norm(root)
    update_json(SESSIONS, lambda d: dict(d, **{root: dict(d.get(root, {}), **{role: hook['session_id']})}), {})


# ---------------------------------------------------------------- hook Stop: relay
def git(root, *args):
    rc, out = run(['git', '-C', root] + list(args))
    return out.strip() if rc == 0 else ''


def read_turn(hook):
    """(tin nhan cuoi cua Claude, cau lenh mo dau luot nay)."""
    last = hook.get('last_assistant_message') or ''
    prompt = ''
    tp = hook.get('transcript_path')
    if tp and os.path.isfile(tp):
        with io.open(tp, encoding='utf-8', errors='replace') as f:
            lines = f.readlines()[-600:]
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except Exception:
                continue
            c = (e.get('message') or {}).get('content')
            if not last and e.get('type') == 'assistant' and isinstance(c, list):
                t = '\n'.join(b.get('text', '') for b in c if b.get('type') == 'text')
                if t.strip():
                    last = t
            if e.get('type') == 'user' and not e.get('isMeta'):
                if isinstance(c, str):
                    prompt = c
                    break
                if isinstance(c, list) and not any(b.get('type') == 'tool_result' for b in c):
                    prompt = '\n'.join(b.get('text', '') for b in c if b.get('type') == 'text')
                    break
    return last, prompt


def cmd_relay():
    role = os.environ.get('KZ_ROLE')
    if role not in ('builder', 'reviewer') or os.environ.get('ORCA_REVIEW_RELAY') == '0':
        return
    dry = os.environ.get('ORCA_REVIEW_RELAY_DRYRUN') == '1'
    try:
        hook = json.load(io.TextIOWrapper(sys.stdin.buffer, encoding='utf-8'))
    except Exception:
        hook = {}
    root = norm(os.environ.get('KZ_PROJECT_DIR') or hook.get('cwd') or os.getcwd())

    # Pane doi dien: cung tab, vai tro con lai, dang song (tra so dang ky, khong tra ten)
    other_role = 'reviewer' if role == 'builder' else 'builder'
    tab = os.environ.get('ORCA_TAB_ID', '')
    terms = terminals() or []
    live = {t['handle'] for t in terms}
    other = [h for h, v in load_json(PANES, {}).items()
             if h in live and v.get('role') == other_role and v.get('tab') == tab]
    if not other:
        return
    other = other[0]

    gitdir = git(root, 'rev-parse', '--absolute-git-dir')
    if not gitdir:
        return
    sdir = os.path.join(gitdir, 'orca-review')
    os.makedirs(sdir, exist_ok=True)
    if os.path.exists(os.path.join(sdir, 'off')):
        return
    sfile = os.path.join(sdir, 'state.json')
    state = load_json(sfile, {'fingerprint': '', 'head': '', 'rounds': 0})

    last, prompt = read_turn(hook)
    auto = prompt.lstrip().startswith(MARKER)

    def save():
        if not dry:
            with io.open(sfile, 'w', encoding='utf-8') as f:
                json.dump(state, f)

    def write(name, text):
        if not dry:
            with io.open(os.path.join(sdir, name), 'w', encoding='utf-8') as f:
                f.write(text)

    def send(text):
        if dry:
            print('[thu] %s -> %s: %s' % (role, other_role, text))
            return
        orca('terminal', 'send', '--terminal', other, '--text', text, '--enter')
        log('relay %s -> %s [%s] %s' % (role, other_role, os.path.basename(root), text[:90]))

    if role == 'builder':
        head = git(root, 'rev-parse', 'HEAD')
        status = git(root, 'status', '--porcelain')
        diff = git(root, 'diff', 'HEAD')
        import hashlib
        fp = hashlib.sha256(('%s\n%s\n%s' % (head, status, diff)).encode('utf-8')).hexdigest()
        if fp == state.get('fingerprint'):
            return                                     # khong doi gi tu lan gui truoc
        if not status and (not state.get('head') or head == state.get('head')):
            state.update(fingerprint=fp, head=head)   # cay sach, khong commit moi
            save()
            return
        rounds = int(state.get('rounds', 0)) + 1 if auto else 1
        if rounds > MAX_ROUNDS:
            log('relay builder [%s] da %d vong tu dong - dung' % (os.path.basename(root), MAX_ROUNDS))
            state['fingerprint'] = fp
            save()
            return
        write('builder-last.md', last)
        since = (' va cac commit moi tu %s den HEAD' % state['head'][:8]
                 if state.get('head') and state['head'] != head else '')
        send('%s Vong %d/%d. Builder vua sua code. Tom tat cua builder o file .git/orca-review/builder-last.md. '
             'Hay review cac thay doi chua commit (git status, git diff HEAD)%s theo chi dan reviewer: chi neu loi '
             'that, kem file:dong va kich ban hong. Khong sua code. Dong CUOI CUNG cua tra loi ghi dung mot trong '
             'hai: KET LUAN: OK  hoac  KET LUAN: CON LOI' % (MARKER, rounds, MAX_ROUNDS, since))
        state.update(fingerprint=fp, head=head, rounds=rounds)
        save()
    else:
        m = re.search(r'KET LUAN:\s*(OK|CON LOI)', last)
        if not m:
            return                                     # tra loi cau hoi thuong
        write('review-last.md', last)
        if m.group(1) == 'OK':
            send('%s Reviewer ket luan OK - khong con loi. Chi tiet o file .git/orca-review/review-last.md. '
                 'Khong can sua gi, chi xac nhan mot dong.' % MARKER)
        else:
            send('%s Reviewer bao CON LOI (vong %s/%d). Chi tiet o file .git/orca-review/review-last.md. Doc va '
                 'sua cac loi ban dong y; loi nao khong dong y thi neu ly do. Sua xong khong can goi reviewer - he '
                 'thong tu gui lai.' % (MARKER, state.get('rounds', 0), MAX_ROUNDS))


# ---------------------------------------------------------------- watcher
def runtime_id():
    r = orca('status')
    try:
        rt = r['result']['runtime']
        return rt['runtimeId'] if rt.get('state') == 'ready' else None
    except Exception:
        return None


def cmd_watch():
    log('watcher bat dau (%d project)' % len(projects()))
    # Doi runtime san sang
    rid = None
    while not rid:
        rid = runtime_id()
        if not rid:
            time.sleep(2)
    st = load_json(WATCH_STATE, {})
    if st.get('runtime') != rid:
        # Orca server vua khoi dong lai: PTY cu da chet, tab con lai la vo. Cho ngu het.
        # Watcher tu khoi dong lai voi CUNG runtime thi KHONG cho ngu - khong dong mat
        # project nguoi dung dang mo (bai hoc tu laptop, PITFALLS watcher).
        log('Orca server moi (runtime %s) - cho moi project ngu' % rid)
        for p in projects():
            sleep_project(p['path'], 'server khoi dong lai')
        st = {'runtime': rid}
        update_json(WATCH_STATE, lambda d: st, {})

    offset = os.path.getsize(TRACE) if os.path.exists(TRACE) else 0
    last_seen = {}          # path -> lan cuoi thay git status
    last_click = {}         # path -> lan cuoi thay for-each-ref (nguoi dung bam project)
    suppressed = set()      # client vua dong tab: khong dung lai cho toi khi bam lai
    last_view = None
    last_rid_check = time.time()
    started = last_idle_check = time.time()
    active = {}             # path -> lan cuoi nguoi dung bam / xem (tu ngu khi ranh)
    last_slept_check = time.time()
    slept_seen = set()      # lan kiem truoc thay moi pane chet (Sleep cua Orca)
    paths = {p['path'] for p in projects()}

    while True:
        time.sleep(0.5)
        now = time.time()
        if now - last_rid_check > 15:
            last_rid_check = now
            r = runtime_id()
            if r and r != rid:
                log('runtime doi %s -> %s - khoi dong lai watcher' % (rid, r))
                sys.exit(1)                            # systemd chay lai, nhanh "server moi"
        if IDLE_SLEEP_MIN and now - last_idle_check > IDLE_CHECK:
            last_idle_check = now
            for path in idle_projects(active, started):
                suppressed.add(path)                   # chi mo lai khi nguoi dung bam
                sleep_project(path, 'khong chay %d phut' % IDLE_SLEEP_MIN)
        if now - last_slept_check > SLEPT_CHECK:
            last_slept_check = now
            terms = terminals()
            # Danh sach rong cung bo qua: doc loi luc Orca ban thi tuong moi project chet.
            # Bo sot khong sao - build_layout luon don tab cu truoc khi dung.
            slept = slept_projects(terms) if terms else set()
            for path in slept & slept_seen:            # 2 lan lien tiep, khong phai doc lech
                if now - last_click.get(path, 0) < 3 * SLEPT_CHECK:
                    # Sleep roi bam lai ngay (trong CLICK_GAP nen khong tinh la bam)
                    build_layout(path, 'Orca Sleep roi bam lai')
                else:
                    suppressed.add(path)               # chi mo lai khi nguoi dung bam
                    sleep_project(path, 'nguoi dung bam Sleep cua Orca')
            slept_seen = slept
        try:
            size = os.path.getsize(TRACE)
        except OSError:
            continue
        if size < offset:
            offset = 0                                 # file vua xoay vong
        if size == offset:
            continue
        with io.open(TRACE, 'rb') as f:
            f.seek(offset)
            chunk = f.read()
        cut = chunk.rfind(b'\n')
        if cut < 0:
            continue
        offset += cut + 1
        for raw in chunk[:cut].split(b'\n'):
            line = raw.decode('utf-8', 'replace')
            # Khop DUNG ten lenh: tu 1.4.277 moi git.exec co "git.admission_tier":"status"
            # -> khop '"status"' tran la danh thuc ca 10 project (28/11/2026)
            sub = GIT_SUB.search(line) if 'git.exec' in line else None
            if sub and sub.group(1) in ('status', 'for-each-ref'):
                m = re.search(r'"cwd":"([^"]+)"', line)
                if not m:
                    continue
                path = norm(m.group(1))
                if path not in paths:
                    continue
                click = False
                if sub.group(1) == 'for-each-ref':
                    # Bam project tren sidebar. Bam lai project vua ngu phai mo duoc ngay -
                    # truoc day phai roi project >45 s moi mo lai (do 10/11/2026).
                    click = now - last_click.get(path, 0) > CLICK_GAP
                    last_click[path] = now
                    if not click:
                        continue
                    others = fer_burst(line, path)
                    if others:
                        log('%s: for-each-ref cung luc %d worktree khac - client lam moi nen,'
                            ' khong tinh la bam' % (os.path.basename(path), len(others)))
                        continue
                new_view = now - last_seen.get(path, 0) > VIEW_GAP
                last_seen[path] = now
                active[path] = now
                changed = path != last_view
                # Chuyen tu project khac sang cung tinh la mo lai: tu 1.4.277 bam project
                # thuong CHI ra git status, khong co for-each-ref -> client dong tab E02 roi
                # bam lai E02 khong mo duoc (23/12/2026). O nguyen project (changed=False)
                # thi van ngu - nguoi dung vua dong tab / bam Sleep o day.
                if new_view or click or changed:
                    suppressed.discard(path)
                last_view = path
                if (new_view or changed or click) and path not in suppressed:
                    build_layout(path, 'nguoi dung bam' if click else 'nguoi dung mo')
            elif 'session-tabs.close' in line and '"deviceId"' in line:
                m = re.search(r'"worktree":"id:[^"]*?::([^"]+)"', line)
                if m and norm(m.group(1)) in paths:
                    path = norm(m.group(1))
                    last_view = path
                    t = re.search(r'"tabId":"([^"]+)"', line)
                    if t and not layout_tab(path, t.group(1)):
                        # Dong tab phu (terminal tu mo them) - layout van song, KHONG ngu.
                        # Truoc day dong tab nao cung ngu ca project (SDK_RV1126B 10/11).
                        log('%s: client dong tab phu - giu layout' % project_of(path)['name'])
                        continue
                    suppressed.add(path)
                    sleep_project(path, 'client dong tab')


# ---------------------------------------------------------------- main
def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    cmd = a[0]
    try:
        if cmd == 'watch':
            cmd_watch()
        elif cmd == 'layout':
            build_layout(a[1], 'chay tay')
        elif cmd == 'sleep':
            sleep_project(a[1], 'lenh ngu')
        elif cmd == 'register':
            cmd_register(a[1], a[2])
        elif cmd == 'claude-args':
            cmd_claude_args(a[1], a[2])
        elif cmd == 'session-start':
            cmd_session_start()
        elif cmd == 'relay':
            cmd_relay()
        else:
            print(__doc__)
    except SystemExit:
        raise
    except Exception as e:
        log('LOI %s: %r' % (cmd, e))
        if cmd in ('watch',):
            raise


if __name__ == '__main__':
    main()
