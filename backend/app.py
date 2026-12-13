"""CRM Messenger backend + embedded Persian PWA. Secrets are read from environment/.env/config.txt."""
import json, os, re, threading, time, urllib.error, urllib.request

HERE = os.environ.get("DATA_DIR") or (os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd())
os.makedirs(HERE, exist_ok=True)   # database + state live here (use a persistent disk!)
_lock = threading.Lock()

CONFIG = {   # مقدارهای محرمانه را در پنل هاست (Environment Variables) وارد کنید، نه اینجا
    "SOROUSH_BOT_TOKEN": "",
    "SOROUSH_API_BASE": "https://api.splus.ir",
    "SOROUSH_BOT_LINK": "https://splus.ir/Crmappbot",
    "BAZAAR_RSA_KEY": "MIHNMA0GCSqGSIb3DQEBAQUAA4G7ADCBtwKBrwC0l4oRF1ylw7U/L9dMlUBGWvlrjHS7Arw0H9POimUUpTr/e2ukH7+sya3/3hJ6Nqtmy35yMaJyFXgfCyQTxovNVos6BcU/lc9Nv8G6g1wGiPgO6BxtBFG0RvBScO5aK3FgAy2dN9aEjZCOwUqtdocurtaBLzdkHEPESjfzDJV7gNe0frrywEmbAgRy4mff58uHlC51h552ELdQog5eoxKUTPsFaopZpFMq2PGVrJUCAwEAAQ==",  # کلید عمومی تستی بازار؛ برای انتشار نهایی عوض شود
    "BAZAAR_PACKAGE": "com.crm.messenger",
    "CLAN_BOT_TOKEN": "",
    "GAPGPT_API_KEY": "",
    "CREATOR_PHONE": "",
}


def log(*a):
    with _lock:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


def _cfg_files():
    out, dirs = {}, []
    for d in (HERE, os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else "", os.getcwd()):
        if d and d not in dirs:
            dirs.append(d)
    for d in dirs:
        for name in (".env", "config.txt", "requirements.txt"):
            try:
                lines = open(os.path.join(d, name), encoding="utf-8").read().splitlines()
            except OSError:
                continue
            for ln in lines:
                ln = ln.strip()
                if name == "requirements.txt":
                    if not ln.startswith("#CRM "):
                        continue
                    ln = ln[5:].strip()
                elif not ln or ln.startswith("#"):
                    continue
                elif name == ".env" and ln.startswith("export "):
                    ln = ln[7:].strip()
                if "=" in ln:
                    k, v = ln.split("=", 1)
                    k, v = k.strip(), v.strip().strip('"\'')
                    if k in CONFIG and v:
                        out.setdefault(k, v)
    return out


def load_env():
    found = _cfg_files()
    for k, v in CONFIG.items():
        if os.environ.get(k):
            continue                        # values set in the host panel always win
        val = found.get(k) or v
        if val:
            os.environ[k] = val
    log("config loaded; from files:", ", ".join(sorted(found)) or "none")


def post(url, body, timeout=40):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"_http_error": e.code, "body": e.read().decode(errors="replace")[:300]}
    except Exception as e:  # no internet, timeout, bad JSON...
        return {"ok": False, "_error": str(e)}


def find_key(o, k):
    """Find the first dict (anywhere inside o) that has a non-empty key k."""
    if isinstance(o, dict):
        if o.get(k):
            return o
        for v in o.values():
            r = find_key(v, k)
            if r:
                return r
    elif isinstance(o, list):
        for v in o:
            r = find_key(v, k)
            if r:
                return r
    return None


def norm_phone(raw):
    d = re.sub(r"\D", "", str(raw or ""))
    for p in ("0098", "98", "0"):
        if d.startswith(p):
            d = d[len(p):]
            break
    return "+98" + d if re.fullmatch(r"9\d{9}", d) else None


def mask(p):
    return p[:6] + "****" + p[-2:] if p else p


# ---------------- members + owner notification ----------------
STATE_FILE = os.path.join(HERE, "state.json")
SENDERS = {}  # provider -> function(chat_id, text)


def load_state():
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except Exception:
        return {"owner": {}, "members": {}}


STATE = load_state()


def save_state():
    try:
        json.dump(STATE, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception as e:
        log("could not save state:", e)


def on_verified(prov, chat, phone, name, username, trusted=True):
    """Called after a user shared their OWN verified number."""
    if phone == norm_phone(os.getenv("CREATOR_PHONE")):
        if not trusted:  # reserved for providers that cannot prove number ownership
            SENDERS[prov](chat, "برای ثبت به‌عنوان صاحب برنامه، از طریق سروش+ وارد شوید.")
            return
        STATE["owner"][prov] = chat
        save_state()
        SENDERS[prov](chat, "👑 شما به‌عنوان صاحب برنامه ثبت شدید. از این به بعد عضوهای جدید را اینجا می‌فرستم.")
        log(prov, "owner registered")
        return
    if phone in STATE["members"]:
        return  # already counted
    STATE["members"][phone] = {"provider": prov, "name": name, "username": username, "verified": trusted,
                               "time": time.strftime("%Y-%m-%d %H:%M")}
    save_state()
    text = ("🆕 عضو جدید (%s)\nنام: %s\nنام‌کاربری: %s\nشماره: %s\nمجموع اعضا: %d"
            % (prov, name, username, phone, len(STATE["members"])))
    if not trusted:
        text += "\n⚠️ مالکیت شماره تأیید نشده (ممکن است مخاطب فورواردی باشد)"
    log("NEW MEMBER", prov, mask(phone))
    for p, oc in STATE["owner"].items():
        try:
            SENDERS[p](oc, text)
        except Exception as e:
            log("notify failed:", e)
    if not STATE["owner"]:
        log("no owner registered yet; the owner must verify their own number in a bot")


# ======================= web page (embedded) =======================
HTML = r"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>پیام‌رسان CRM</title>
<link rel="manifest" href="/manifest.json"><meta name="theme-color" content="#e91e63"><link rel="apple-touch-icon" href="/icon-192.png">
<link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;700&family=Lalezar&family=Mirza&family=Rakkas&family=Aref+Ruqaa&family=Reem+Kufi&family=Katibeh&family=Lemonada&family=El+Messiri&family=Changa&family=Harmattan&family=Amiri&family=Noto+Nastaliq+Urdu&display=swap" rel="stylesheet">
<style>
:root{--bg:#f2f3f7;--card:#fff;--tx:#1c1c1e;--mut:#6f6f76;--line:#e3e3e8;--ac:#e91e63;--blue:#2d9cdb;box-sizing:border-box}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#2b2b2d;--card:#38383a;--tx:#f2f2f2;--mut:#a3a3a8;--line:#4a4a4d;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#2b2b2d;--card:#38383a;--tx:#f2f2f2;--mut:#a3a3a8;--line:#4a4a4d;color-scheme:dark}
html,body{width:100%;height:100%;min-height:100%;margin:0}
body{background:var(--bg);color:var(--tx);font-family:Vazirmatn,Tahoma,sans-serif;font-size:15px}
#app{position:fixed;top:env(safe-area-inset-top,0px);bottom:env(safe-area-inset-bottom,0px);left:0;right:0;display:flex;flex-direction:column;max-width:520px;margin:0 auto;overflow:hidden}
html.app #app{top:0;bottom:0}
header{display:flex;align-items:center;justify-content:space-between;padding:12px 16px;background:var(--card);border-bottom:1px solid var(--line)}
.cr-th header{background:linear-gradient(90deg,#111,#3b2d00);color:#ffd54f;border:0}
main{flex:1 1 auto;min-height:0;overflow-y:auto;-webkit-overflow-scrolling:touch}
nav{display:flex;background:var(--card);border-top:1px solid var(--line)}
nav button{flex:1;position:relative;background:none;border:0;color:var(--mut);padding:8px 0 6px;font:inherit;font-size:12px;display:flex;flex-direction:column;align-items:center;gap:2px;cursor:pointer}
nav button.on{color:var(--blue)}
nav svg{width:28px;height:28px;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.bd{background:#e53935;color:#fff;border-radius:99px;font-style:normal;font-size:11px;font-weight:700;padding:1px 6px;min-width:18px;text-align:center}
nav .bd{position:absolute;top:2px;right:calc(50% - 26px)}
.srch{padding:10px 12px}
input,textarea{box-sizing:border-box;border:1px solid var(--line);background:var(--card);color:var(--tx);border-radius:12px;padding:10px 14px;font:inherit;width:100%}
.row{display:flex;align-items:center;gap:12px;padding:10px 14px;border-bottom:1px solid var(--line);cursor:pointer}
.rt{flex:1;display:flex;flex-direction:column;min-width:0}
.rt span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:13px}
.vf{color:#1e88e5}.mut{color:var(--mut)}.small{font-size:12px}.c{text-align:center}
.av{display:flex;align-items:center;justify-content:center;color:#fff;font-weight:700;flex:none}
.sh-circle{border-radius:50%;box-shadow:0 0 0 2px var(--bg),0 0 0 4px var(--ac)}
.sh-rounded{border-radius:28%}
.sh-hex{clip-path:polygon(25% 5%,75% 5%,100% 50%,75% 95%,25% 95%,0 50%)}
.sh-diamond{clip-path:polygon(50% 0,100% 50%,50% 100%,0 50%)}
.sh-heart{clip-path:url(#heart)}
.btn{background:var(--ac);color:#fff;border:0;border-radius:99px;padding:11px 20px;font:inherit;font-weight:700;cursor:pointer;margin:6px 2px}
.b2{background:var(--blue)}.b3{background:var(--mut)}.sm{padding:8px 16px;font-size:13px;display:inline-block}
.login{box-sizing:border-box;width:100%;height:100%;overflow-y:auto;-webkit-overflow-scrolling:touch;display:flex;flex-direction:column;align-items:center;gap:10px;padding:28px 24px;text-align:center}
.login>:first-child{margin-top:auto}.login>:last-child{margin-bottom:auto}
.login .btn{width:100%;max-width:300px}
.logo{color:var(--tx);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;margin-bottom:12px}.logo svg{width:132px;height:132px;display:block}.logo div{font-size:16px;line-height:1.4}
.cred{font-size:11px;font-weight:700;opacity:.75}
.warn{background:#ffebee;color:#c62828;border:1px solid #ef9a9a;border-radius:10px;padding:6px 8px;font-size:11px;font-weight:700;line-height:1.7;margin-bottom:8px}
.pad{padding:12px 14px}
h3{margin:16px 0 8px;font-size:15px}
.grid{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px;margin-bottom:12px;text-align:center}
.grid .card{margin:0}
.card .pv{min-height:50px;display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:2px;margin-bottom:6px}
.card .btn{width:100%;padding:8px;margin:6px 0 0;font-size:13px}
.dot{display:inline-block;width:16px;height:16px;border-radius:50%}
.mini{display:inline-block;width:32px;height:20px;border:2px solid var(--line);border-radius:6px}
.ph{display:flex;justify-content:center;margin-top:8px}
.pill{display:inline-block;background:var(--card);border:1px solid var(--line);border-radius:99px;padding:3px 12px;font-size:13px;margin:4px 0}
.lnk{background:var(--bg);border-radius:8px;padding:8px;margin:8px 0;font-size:13px;word-break:break-all}
.chips{display:flex;flex-wrap:wrap;gap:6px;justify-content:center;margin:6px 0 10px}
.chips button{border:1px solid var(--line);background:var(--bg);color:var(--tx);border-radius:99px;padding:5px 12px;font:inherit;font-size:13px;cursor:pointer}
.chips button.on{border-color:var(--ac);color:var(--ac);font-weight:700}
.fld{text-align:right;margin:8px 0;font-size:13px}.fld input,.fld textarea{margin-top:4px}
#msgs{display:flex;flex-direction:column;gap:12px;padding:12px}
.mrow{display:flex;gap:8px;align-items:flex-start}
.side{width:60px;display:flex;flex-direction:column;align-items:center;gap:3px;font-size:11px;text-align:center;flex:none}
.mc{flex:1;min-width:0;position:relative;overflow:hidden;background:var(--card);border:2px solid var(--line);border-radius:12px;padding:8px 12px}
.mc>*{position:relative}
.nm{font-weight:700}
.cr{background:linear-gradient(90deg,#ffd54f,#b8860b);-webkit-background-clip:text;background-clip:text;color:transparent}
.mt{line-height:1.8;word-break:break-word;margin:4px 0}
.act{display:flex;align-items:center;gap:10px}.act button{background:none;border:0;font-size:18px;cursor:pointer;padding:0}
.cfn{font-size:11px;font-weight:700;color:var(--ac)}
.f-gold{border-color:#d4a017;box-shadow:0 0 8px #d4a01799}
.f-neon{border-color:#29b6f6;box-shadow:0 0 10px #29b6f6,inset 0 0 8px #29b6f655}
.f-teal{border-color:#1de9b6;box-shadow:0 0 10px #1de9b6,inset 0 0 8px #1de9b655}
.f-rose{border-color:transparent;background:linear-gradient(var(--card),var(--card)) padding-box,linear-gradient(135deg,#e91e63,#7b1fa2) border-box}
.f-crown{border:3px solid transparent;background:linear-gradient(#141414,#141414) padding-box,linear-gradient(135deg,#ffd54f,#b8860b,#ffd54f) border-box;color:#fff}
.f-custom{border-color:var(--ac)}
.f-custom::before{content:"";position:absolute;inset:0;background:var(--card);opacity:.82}
.pinbar{padding:8px 14px;background:var(--card);border-bottom:1px solid var(--line);font-size:13px;cursor:pointer}
.pollf{padding:8px 10px;background:var(--card);border-top:1px solid var(--line);display:flex;flex-direction:column;gap:6px}
.po{position:relative;display:flex;justify-content:space-between;gap:8px;padding:6px 10px;margin:4px 0;border:1px solid var(--line);border-radius:8px;overflow:hidden;cursor:pointer}
.po span{position:relative}.pb{position:absolute;top:0;bottom:0;right:0;background:var(--ac);opacity:.25}
form{display:flex;gap:8px;padding:8px 10px;background:var(--card);border-top:1px solid var(--line)}
.bk{background:none;border:0;color:inherit;font-size:22px;cursor:pointer}
#toast{position:fixed;left:50%;bottom:90px;transform:translateX(-50%);background:#222;color:#fff;padding:9px 18px;border-radius:99px;font-size:13px;opacity:0;pointer-events:none;transition:opacity .25s;z-index:9;max-width:90%;text-align:center}
#toast.on{opacity:1}

.vf{display:inline-block;width:16px;height:16px;font-size:0;vertical-align:-3px;background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Ccircle cx='12' cy='12' r='11' fill='%231d9bf0'/%3E%3Cpath d='M7 12.5l3.2 3.2L17 9' stroke='white' stroke-width='2.4' fill='none' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E") center/contain no-repeat}
.rq{border-right:3px solid var(--ac);background:var(--bg);border-radius:6px;padding:3px 8px;margin:4px 0;font-size:12px;cursor:pointer;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.rpl{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 12px;background:var(--card);border-top:1px solid var(--line);font-size:12px}
.mimg{max-width:100%;max-height:320px;border-radius:10px;display:block;margin:4px auto;cursor:pointer}
audio{width:100%;max-width:240px;height:36px}
.tc{border-radius:16px;overflow:hidden;background:linear-gradient(#1e9bff,#2aa5ff 70%,#0f6fc0);color:#12304a;text-align:center;flex:1;padding-bottom:6px}
.tc .bn{height:84px;background:radial-gradient(circle at 12% 40%,#f9c800 0 17px,transparent 18px),radial-gradient(circle at 40% 75%,#f9c800 0 17px,transparent 18px),radial-gradient(circle at 68% 30%,#f9c800 0 17px,transparent 18px),radial-gradient(circle at 92% 70%,#f9c800 0 17px,transparent 18px),#3b3a3d}
.tc .tav{width:68px;height:68px;margin:-34px auto 4px;border-radius:50%;border:3px solid #fff;overflow:hidden;cursor:pointer;position:relative}
.tc .tt{padding:4px 14px;font-size:15px;line-height:1.9}
.tc .tu{color:#1b00c8;direction:ltr;font-size:16px}
.tc .ts{text-align:left;padding:2px 14px 0;font-size:12px;opacity:.7}
</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute" aria-hidden="true"><clipPath id="heart" clipPathUnits="objectBoundingBox"><path d="M0.5,0.95 C0.1,0.6 0,0.4 0.1,0.2 C0.2,0.02 0.45,0.05 0.5,0.25 C0.55,0.05 0.8,0.02 0.9,0.2 C1,0.4 0.9,0.6 0.5,0.95Z"/></clipPath></svg>
<div id="app"></div><div id="toast"></div>
<script>
const API=location.origin; // اتصال واقعی رابط کاربری به API همین سرور
const $=s=>document.querySelector(s);
const esc=t=>String(t==null?'':t).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fa=n=>String(n).replace(/\d/g,d=>'۰۱۲۳۴۵۶۷۸۹'[d]);
const ICON={
 chat:'<svg viewBox="0 0 24 24"><path d="M4 6h16v12H4z"/><path d="M4 7l8 6 8-6"/></svg>',
 shop:'<svg viewBox="0 0 24 24"><path d="M5 8h14l-1 12H6z"/><path d="M9 8a3 3 0 0 1 6 0"/></svg>',
 me:'<svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4-6 8-6s7 2 8 6"/></svg>',
 logo:'<svg viewBox="0 0 100 100"><g fill="none" stroke="currentColor" stroke-width="5"><circle cx="50" cy="34" r="22"/><circle cx="34" cy="62" r="22"/><circle cx="66" cy="62" r="22"/></g></svg>'};
// [id, عنوان, مقدار]؛ گزینهٔ اول رایگان است
const OPT={
 shape:[['circle','دایره','circle'],['rounded','مربع گرد','rounded'],['hex','شش‌ضلعی','hex'],['diamond','لوزی','diamond'],['heart','قلب','heart']],
 color:[['def','پیش‌فرض',''],['pink','صورتی','#e91e63'],['red','قرمز','#e53935'],['orange','نارنجی','#ef6c00'],['gold','طلایی','#f9a825'],['yellow','زرد','#fdd835'],['green','سبز','#43a047'],['teal','فیروزه‌ای','#00897b'],['sky','آبی آسمانی','#039be5'],['blue','آبی','#1e88e5'],['navy','سرمه‌ای','#3949ab'],['purple','بنفش','#8e24aa'],['gray','خاکستری','#9e9e9e']],
 frame:[['none','ساده',''],['gold','طلایی','f-gold'],['neon','نئون آبی','f-neon'],['teal','نئون سبز','f-teal'],['rose','رز گرادیان','f-rose']],
 status:[['none','بدون وضعیت',''],['busy','مشغول','🔴 مشغول'],['meet','در جلسه','📅 در جلسه'],['away','بیرونم','🚶 بیرونم'],['dnd','مزاحم نشوید','⛔ مزاحم نشوید'],['ninja','نینجا','🥷 نینجا'],['fire','در آتش','🔥 در آتش'],['king','پادشاه','👑 پادشاه'],['cool','خفن','😎 خفن'],['vip','وی‌آی‌پی','💫 VIP'],['diamond','الماسی','💎 الماسی'],['rocket','پرواز','🚀 در حال پرواز'],['storm','طوفانی','⚡ طوفانی'],['lion','شیر','🦁 شیر'],['wolf','گرگ تنها','🐺 گرگ تنها'],['skull','خطرناک','💀 خطرناک'],['devil','شیطون','😈 شیطون'],['angel','فرشته','😇 فرشته'],['ghost','روح','👻 روح'],['alien','فضایی','👽 فضایی'],['game','گیمر','🎮 گیمر'],['music','موزیک','🎧 در حال موزیک'],['gym','باشگاه','💪 باشگاه'],['study','درس','📚 درس‌خوان'],['work','سرکار','💼 سرکارم'],['car','در راه','🚗 در راهم'],['trip','سفر','✈️ در سفرم'],['coffee','قهوه','☕ قهوه‌خور'],['food','گرسنه','🍕 گرسنه‌ام'],['sleep','خوابیده','😴 خوابیده'],['night','شب‌زنده‌دار','🌙 شب‌زنده‌دار'],['love','عاشق','😍 عاشق'],['sad','دلشکسته','💔 دلشکسته'],['rain','بارونی','🌧 دلم بارونیه'],['party','جشن','🎉 جشنه'],['star','ستاره','⭐ ستاره']],
 font:[['def','پیش‌فرض',''],['lalezar','لاله‌زار',"'Lalezar',cursive"],['mirza','میرزا',"'Mirza',serif"],['rakkas','رکاس',"'Rakkas',cursive"],['aref','عارف رقعه',"'Aref Ruqaa',serif"],['reem','ریم کوفی',"'Reem Kufi',sans-serif"],['katibeh','کتیبه',"'Katibeh',cursive"],['lemon','لیمونادا',"'Lemonada',cursive"],['elm','المسیری',"'El Messiri',sans-serif"],['changa','چانگا',"'Changa',sans-serif"],['harm','هارماتان',"'Harmattan',sans-serif"],['amiri','امیری',"'Amiri',serif"],['nast','نستعلیق',"'Noto Nastaliq Urdu',serif"]]};
const PRICE={shape:1500,color:1500,frame:2500,status:1500,custom:4000,admin:20000};
const TOM={shape:20000,color:20000,frame:30000,status:20000,custom:50000,admin:300000};
const LBL={font:'فونت پیام',shape:'شکل عکس پروفایل',color:'رنگ متن پیام',frame:'قاب پیام',status:'وضعیت من',custom:'قاب اختصاصی',admin:'ادمین گپ عمومی'};
const DESC={shape:'همهٔ شکل‌ها با یک بار خرید',color:'همهٔ رنگ‌ها با یک بار خرید',frame:'همهٔ قاب‌ها با یک بار خرید',status:'بیش از ۳۰ وضعیت خفن با یک بار خرید',custom:'اسم و تصویر دلخواه (با تأیید ادمین)',admin:'ادمین گپ عمومی + تیک آبی'};
const PACKS=[[500,20000,''],[1000,30000,''],[5000,120000,'🔥 ویژه مدت محدود'],[10000,200000,'😍 پیشنهاد فوق ویژه'],[20000,340000,'🛡 مناسب خرید ادمین']];
// قیمت‌ها را سرور می‌دهد (سازنده می‌تواند عوض کند) و همین‌جا روی مقدارهای پیش‌فرض اعمال می‌شود
function applyPrices(p){if(!p)return;Object.assign(PRICE,p.coin||{});Object.assign(TOM,p.toman||{});PACKS.forEach(k=>{const v=(p.packs||{})[k[0]];if(v)k[1]=v})}
applyPrices(window.__P);
const tm=n=>n%1000===0?fa(n/1000)+' هزار تومان':fa(String(n).replace(/\B(?=(\d{3})+(?!\d))/g,','))+' تومان';
const en=t=>String(t).replace(/[۰-۹]/g,d=>'۰۱۲۳۴۵۶۷۸۹'.indexOf(d)).replace(/[٠-٩]/g,d=>'٠١٢٣٤٥٦٧٨٩'.indexOf(d));
const RES=/(ادمین|سازنده|مدیر|پشتیبان|admin|creator|support)/i;
const now=Date.now();
const BOT={name:'ربات',user:'help_bot',shape:'circle',color:'',frame:'',status:'🤖 ربات',stars:5};
const dflt={logged:false,coins:0,phone:'',code:Math.random().toString(36).slice(2,8),dn:'',un:'',bio:'',bd:'',bdShow:false,photo:'',lastDaily:'',invites:0,theme:'',creator:false,own:{},
 cf:{name:'',img:'',status:'none'},sel:{shape:'circle',color:'def',frame:'none',status:'none',font:'def'},
 chats:[{id:'pub',name:'گپ عمومی',pin:1,verified:1,unread:12},{id:'saved',name:'پیام‌های ذخیره‌شده',unread:0},{id:'bot',name:'ربات راهنما',unread:3}],
 msgs:{pub:[{s:{name:'سارا',user:'sara_v',shape:'hex',color:'#ef6c00',frame:'f-neon',status:'🥷 نینجا',admin:1,stars:5},t:'به گپ عمومی خوش آمدید 👋',ts:now-3600000},{s:{name:'امیر',user:'amir_k',shape:'circle',color:'',frame:'',status:'',stars:4},t:'سلام بچه‌ها',ts:now-120000}],saved:[],bot:[{s:BOT,t:'سلام! از فروشگاه با سکه آیتم بخر.',ts:now-60000}]}};
function load(){try{return JSON.parse(localStorage.getItem('msgr2'))}catch(e){return null}}
function save(){try{localStorage.setItem('msgr2',JSON.stringify(S))}catch(e){toast('حافظه پر است؛ عکس کوچک‌تری انتخاب کنید')}}
const savedState=load()||{};
let S=Object.assign({},dflt,savedState);
S.own=Object.assign({},dflt.own,savedState.own||{});
S.cf=Object.assign({},dflt.cf,savedState.cf||{});
S.sel=Object.assign({},dflt.sel,savedState.sel||{});
S.chats=Array.isArray(savedState.chats)?savedState.chats:dflt.chats;
S.msgs=Object.assign({},dflt.msgs,savedState.msgs||{});
if(!S.un)S.un='user_'+S.code;
if(!API)S.creator=false; // سازنده فقط با تأیید سرور
if(API&&!S.tok)S.logged=false;
let V={tab:'chat',chat:null,q:'',edit:0};
function opts(t){let o=OPT[t].slice();
 if(t==='frame'){if(S.cf.status==='ok')o.push(['custom','قاب اختصاصی','f-custom']);if(S.creator)o.push(['crown','تاج سازنده','f-crown'])}
 return o}
const unl=(t,x)=>x[0]===OPT[t][0][0]||t==='font'||S.creator||S.own[t]||x[0]==='custom';
function val(t){const o=opts(t);return (o.find(x=>x[0]===S.sel[t])||o[0])[2]}
function meObj(){return {name:S.dn||'کاربر',user:S.un,shape:val('shape'),color:val('color'),frame:val('frame'),cfi:S.cf,status:val('status'),font:val('font'),admin:S.own.admin||S.creator,creator:S.creator,img:S.photo,stars:5}}
function toast(t){const e=$('#toast');e.textContent=t;e.classList.add('on');clearTimeout(toast.t);toast.t=setTimeout(()=>e.classList.remove('on'),2400)}
function av(name,shape,size,img){let h=0;for(const ch of name)h+=ch.charCodeAt(0);
 return `<div class="av sh-${shape}" style="width:${size}px;height:${size}px;font-size:${size/2.3}px;background:${img?`url(${img}) center/cover`:`hsl(${h%360} 50% 42%)`}">${img?'':esc([...name][0]||'ک')}</div>`}
function hist(){
 const deep=!!(V.view||V.edit||V.chat!=null||V.tab!=='chat');
 const st=history.state&&history.state.d;
 if(S.logged&&deep&&!st){history.pushState({d:1},'')}
 else if(!deep&&st){history.back();return true}
 return false;
}
function render(){if(hist())return;render0()}
function render0(){
 const r=document.documentElement;
 S.theme?r.setAttribute('data-theme',S.theme):r.removeAttribute('data-theme');
 r.style.setProperty('--ac',S.creator?'#d4a017':'#e91e63');
 document.body.classList.toggle('cr-th',!!S.creator);
 if(!S.logged){if(API&&pend()&&AUTH.m==='home')AUTH.m='wait';loginView();if(AUTH.m==='wait'){startPoll();checkLogin()}return}
 if(V.view)return rViews();
 if(V.edit)return editView();
 if(V.chat)return chatView();
 mainView();
}
// ---------- ورود و ثبت‌نام ----------
let AUTH={m:'home',info:null,busy:false}; // m: home | login | wait | form
const pend=()=>{try{return localStorage.getItem('pend')}catch(e){return null}};
const setPend=t=>{try{t?localStorage.setItem('pend',t):localStorage.removeItem('pend')}catch(e){}};
let pollT=null;
function amsg(t,ok){const m=$('#lmsg');if(m){m.textContent=t||'';m.style.color=t&&!ok?'#e53935':''}}
function authGo(m){clearInterval(pollT);if(m==='home'){setPend('');AUTH={m:'home',info:null,busy:false}}else AUTH.m=m;loginView()}
function loginView(){
 const m=AUTH.m,W='style="width:100%;max-width:300px"';
 let body='';
 if(m==='login')body=`<p class="mut">نام کاربری و رمز عبورت را وارد کن</p>
  <div class="fld" ${W}>نام کاربری<input id="lu" dir="ltr" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" onkeydown="if(event.key==='Enter')$('#lp').focus()"></div>
  <div class="fld" ${W}>رمز عبور<input id="lp" type="password" dir="ltr" autocomplete="current-password" onkeydown="if(event.key==='Enter')doLogin()"></div>
  <button class="btn" onclick="doLogin()">ورود</button><button class="btn b2" onclick="authGo('home')">بازگشت</button>`;
 else if(m==='wait')body=`<p class="mut">شمارهٔ خود را در ربات سروش+ تأیید کن</p>
  ${AUTH.link?`<a class="btn" style="display:inline-block;text-decoration:none" href="${esc(AUTH.link)}" target="_blank" rel="noopener">باز کردن ربات سروش+</a><p class="mut small">اگر ربات کد خواست، این کد را بفرست:</p><b dir="ltr" style="font-size:34px;letter-spacing:6px">${esc(AUTH.code)}</b>`:''}
  <p class="mut small">بعد از تأیید شماره برگرد؛ مرحلهٔ بعد خودکار باز می‌شود</p><button class="btn b2" onclick="authGo('home')">انصراف</button>`;
 else if(m==='form'){const i=AUTH.info||{};body=`<p>✅ شمارهٔ <b dir="ltr">${esc(i.phone||'')}</b> تأیید شد</p>
  <p class="mut">${i.legacy?'برای حسابت رمز عبور تعیین کن (نام کاربری را هم می‌توانی عوض کنی)':'برای تکمیل ثبت‌نام، نام کاربری و رمز عبور انتخاب کن'}</p>
  <div class="fld" ${W}>نام کاربری<input id="ru" dir="ltr" value="${esc(i.suggest||'')}" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" onkeydown="if(event.key==='Enter')$('#rp').focus()"></div>
  <div class="fld" ${W}>رمز عبور<input id="rp" type="password" dir="ltr" autocomplete="new-password" onkeydown="if(event.key==='Enter')$('#rp2').focus()"></div>
  <div class="fld" ${W}>تکرار رمز عبور<input id="rp2" type="password" dir="ltr" autocomplete="new-password" onkeydown="if(event.key==='Enter')doRegister()"></div>
  <p class="mut small">نام کاربری: ۴ تا ۳۲ حرف انگلیسی کوچک، عدد یا _ · رمز عبور: حداقل ۸ نویسه</p>
  <button class="btn" onclick="doRegister()">تکمیل ثبت‌نام</button><button class="btn b2" onclick="authGo('home')">انصراف</button>`}
 else body=`<p class="mut">وارد حسابت شو یا با سروش+ ثبت‌نام کن</p>
  <button class="btn" onclick="authGo('login')">ورود</button><button class="btn b2" onclick="loginBot('soroush')">ثبت‌نام با سروش+</button>`;
 $('#app').innerHTML=`<div class="login"><div class="logo">${ICON.logo}<div style="font-weight:700;letter-spacing:4px">CRM</div></div><h1 style="margin:6px 0">پیام‌رسان CRM</h1>${body}<p class="mut small" id="lmsg">${API?'':'حالت نمایشی: سرور وصل نیست و ورود فقط آزمایشی است'}</p></div>`;
}
async function checkLogin(){
 const tk=pend();if(!tk||S.logged||AUTH.m!=='wait')return;
 try{
  const s=await(await fetch(API+'/auth/bot/status/'+tk)).json();
  if(s.status==='verified'){clearInterval(pollT);AUTH.info=s;AUTH.m='form';loginView()}
  else if(s.status==='exists'){clearInterval(pollT);setPend('');AUTH={m:'login',info:null,busy:false};loginView();amsg('این شماره قبلاً ثبت‌نام کرده؛ با نام کاربری و رمز عبور وارد شو')}
  else if(s.status==='expired'){clearInterval(pollT);setPend('');AUTH={m:'home',info:null,busy:false};loginView();amsg('زمان ثبت‌نام تمام شد؛ دوباره تلاش کن')}
 }catch(e){amsg('اتصال به سرور برقرار نیست')}
}
function startPoll(){clearInterval(pollT);pollT=setInterval(checkLogin,2000)}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)checkLogin()});
window.addEventListener('focus',checkLogin);
async function loginBot(p){
 if(!API){S.logged=true;return done()}
 try{
  const r=await(await fetch(API+'/auth/bot/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider:p,mode:'register'})})).json();
  if(!r.token)return toast(r.error||'خطا');
  setPend(r.token);AUTH={m:'wait',info:null,busy:false,link:r.link,code:r.code};loginView();startPoll();
 }catch(e){toast('خطا در اتصال به سرور')}
}
async function authPost(path,body){
 const r=await fetch(API+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 let j={};try{j=await r.json()}catch(e){}
 return {ok:r.ok,j};
}
function authOk(j){clearInterval(pollT);setPend('');AUTH={m:'home',info:null,busy:false};S.tok=j.session;applyUser(j.user);S.logged=true;done()}
async function doLogin(){
 if(AUTH.busy)return;
 const u=$('#lu').value.trim().replace(/^@/,'').toLowerCase(),p=$('#lp').value;
 if(!u||!p)return amsg('نام کاربری و رمز عبور را وارد کن');
 AUTH.busy=true;amsg('در حال ورود…',1);
 try{
  const {ok,j}=await authPost('/auth/login',{username:u,password:p});
  if(!ok||!j.session){amsg(j.error||'ورود ناموفق بود');return}
  authOk(j);
 }catch(e){amsg('اتصال به سرور برقرار نیست')}
 finally{AUTH.busy=false}
}
async function doRegister(){
 if(AUTH.busy)return;
 const u=$('#ru').value.trim().replace(/^@/,'').toLowerCase(),p=$('#rp').value,p2=$('#rp2').value;
 if(!/^[a-z0-9_]{4,32}$/.test(u))return amsg('نام کاربری باید ۴ تا ۳۲ حرف انگلیسی کوچک، عدد یا _ باشد');
 if(p.length<8)return amsg('رمز عبور باید حداقل ۸ نویسه باشد');
 if(p!==p2)return amsg('تکرار رمز عبور یکسان نیست');
 AUTH.busy=true;amsg('در حال ساخت حساب…',1);
 try{
  const {ok,j}=await authPost('/auth/register',{token:pend(),username:u,password:p});
  if(!ok||!j.session){
   if(j.expired){setPend('');AUTH={m:'home',info:null,busy:false};loginView()}
   amsg(j.error||'ثبت‌نام ناموفق بود');return}
  authOk(j);
 }catch(e){amsg('اتصال به سرور برقرار نیست')}
 finally{AUTH.busy=false}
}
function done(){save();render();bzRestore()}
function logout(){if(API&&S.tok){fetch(API+'/api/logout',{method:'POST',headers:{'X-Token':S.tok}});S.tok=''}S.logged=false;S.creator=false;V={tab:'chat',chat:null,q:'',edit:0};save();render()}
// ---------- صفحهٔ اصلی ----------
function go(t){V.tab=t;render()}
function mainView(){
 const tot=(API?R.chats:S.chats).reduce((a,c)=>a+c.unread,0);
 const tab=(id,l,b)=>`<button class="${V.tab===id?'on':''}" onclick="go('${id}')">${ICON[id]}<span>${l}</span>${b?`<i class="bd">${b>99?'۹۹+':fa(b)}</i>`:''}</button>`;
 $('#app').innerHTML=`<header><b>${{chat:'پیام‌رسان CRM',shop:'فروشگاه',me:'پروفایل'}[V.tab]}</b><b>🪙 ${fa(S.coins)}</b></header><main id="main"></main><nav>${tab('chat','پیام‌رسان',tot)}${tab('shop','فروشگاه')}${tab('me','من')}</nav>`;
 ({chat:chatsTab,shop:shopTab,me:meTab})[V.tab]();
}
// ---------- چت‌ها ----------
function chatsTab(){if(API)return rChatsTab();
 $('#main').innerHTML=`<div class="srch"><input placeholder="جستجو در چت‌ها و پیام‌ها…" value="${esc(V.q)}" oninput="V.q=this.value;list()"></div><div id="list"></div>`;list();
}
function lastText(c){const m=(S.msgs[c.id]||[]).slice(-1)[0];return m?m.t:'پیامی نیست'}
function list(){listChats();msgResults()}
function listChats(){
 const q=V.q.trim();
 const cs=S.chats.filter(c=>!q||c.name.includes(q)).sort((a,b)=>(b.pin?1:0)-(a.pin?1:0));
 $('#list').innerHTML=cs.map(c=>`<div class="row" onclick="openChat('${c.id}')">${av(c.name,'circle',46)}<div class="rt"><b>${esc(c.name)}${c.verified?' <span class="vf">✔</span>':''}${c.pin?' 📌':''}</b><span class="mut">${esc(lastText(c))}</span></div>${c.unread?`<i class="bd">${c.unread>99?'۹۹+':fa(c.unread)}</i>`:''}</div>`).join('')||'<p class="mut c">چیزی پیدا نشد</p>';
}
function openChat(id){V.chat=id;V.poll=0;S.chats.find(c=>c.id===id).unread=0;save();render()}
const ago=ts=>Date.now()-ts<60000?'لحظاتی پیش':new Date(ts).toLocaleTimeString('fa-IR',{hour:'2-digit',minute:'2-digit'});
const pvT=m=>m.k==='img'?'📷 عکس':m.k==='voice'?'🎤 پیام صوتی':m.k==='coin'?'🪙 انتقال سکه':String(m.t||'').slice(0,60);
function msg(m,i){
 const s=m.me?meObj():m.s;
 if(m.k==='coin'){let d={};try{d=JSON.parse(m.t)}catch(e){}
  return `<div class="mrow" id="m${m.id||''}"><div class="tc"><div class="bn"></div><div class="tav" onclick="openUser(${m.uid||0})">${av(s.name,'circle',62,s.img)}</div><div class="tt">انتقال ${fa(d.n||0)} سکه به کاربر ${esc(d.to||'')} از طرف ${esc(s.name)}</div><div class="tu">@${esc(s.user)}</div><div class="ts">${ago(m.ts)}</div></div></div>`}
 const cf=s.frame==='f-custom'&&s.cfi&&s.cfi.img?s.cfi:null;
 const body=m.poll?pollHtml(m,i):m.k==='img'?`<img class="mimg" src="${m.media}" onclick="window.open(this.src)">`:m.k==='voice'?`<audio controls preload="metadata" playsinline src="${m.media}"></audio>`:esc(m.t);
 const rq=m.rp?`<div class="rq" onclick="goMsg(${m.rp.id})"><b>${esc(m.rp.name)}</b>: ${esc(m.rp.t)}</div>`:'';
 const acts=API?`<button onclick="rReply(${i})">↩️</button>${R.canPin?`<button onclick="rPin(${m.id})">📌</button>`:''}`:`<button onclick="like(${i})">${m.l?'❤️':'🤍'}</button><button onclick="keep(${i})">🔖</button><button onclick="pin(${i})">📌</button>`;
 return `<div class="mrow" id="m${m.id||''}"><div class="side" onclick="openUser(${m.uid||0})">${av(s.name,s.shape,48,s.img)}<span style="color:#fbc02d">${'★'.repeat(s.stars||5)}</span>${s.status?`<span class="mut">${esc(s.status)}</span>`:''}</div>
 <div class="mc ${s.frame}"${cf?` style="background:url(${cf.img}) center/cover"`:''}>${cf?`<div class="cfn">${esc(cf.name)}</div>`:''}
 <div class="nm ${s.creator?'cr':''}">${esc(s.name)}${s.creator?' 👑':''}${s.admin&&!s.creator?' <span class="vf">✔</span>':''}</div>
 <div class="mut small" dir="ltr" style="text-align:right">@${esc(s.user)}</div>${rq}
 <div class="mt" style="color:${s.color||'var(--tx)'};font-family:${s.font||'inherit'}">${body}</div>
 <div class="act">${acts}<span class="mut small">${ago(m.ts)}</span></div></div></div>`;
}
function chatView(){if(API)return rChatView();
 const c=S.chats.find(x=>x.id===V.chat);
 $('#app').innerHTML=`<header><button class="bk" onclick="V.chat=null;render()">→</button><b>${esc(c.name)}</b></header>${pinBar(c)}
 <main id="mw"><div id="msgs">${(S.msgs[c.id]||[]).map(msg).join('')}</div></main>
 ${V.poll?pollForm():''}<form onsubmit="send(event)"><button type="button" class="bk" onclick="V.poll=!V.poll;chatView()">📊</button><input id="mi" autocomplete="off" placeholder="پیام…"><button class="btn sm">ارسال</button></form>`;
 const w=$('#mw');w.scrollTop=w.scrollHeight;
}
function pinBar(c){const i=(S.pins||{})[c.id],m=i!=null&&(S.msgs[c.id]||[])[i];return m?`<div class="pinbar" onclick="pin(${i})">📌 ${esc(m.t.slice(0,60))} <span class="mut small">(لمس برای برداشتن)</span></div>`:''}
function pin(i){
 if(V.chat==='pub'&&!(S.own.admin||S.creator))return toast('فقط ادمین‌ها می‌توانند پیام را سنجاق کنند');
 S.pins=S.pins||{};if(S.pins[V.chat]===i)delete S.pins[V.chat];else S.pins[V.chat]=i;
 save();chatView();
}
function pollForm(){return `<div class="pollf"><input id="pq" placeholder="سؤال نظرسنجی" maxlength="100"><textarea id="po" rows="3" placeholder="هر گزینه در یک خط (۲ تا ۶ گزینه)"></textarea><button class="btn sm" onclick="mkPoll()">ارسال نظرسنجی</button></div>`}
function mkPoll(){
 const q=$('#pq').value.trim(),o=$('#po').value.split('\n').map(x=>x.trim()).filter(Boolean).slice(0,6);
 if(!q||o.length<2)return toast('سؤال و حداقل ۲ گزینه لازم است');
 V.poll=0;chatView();addMsg({me:1,t:'📊 '+q,poll:{q,o:o.map(t=>({t,v:0})),my:-1},ts:Date.now()});
}
function pollHtml(m,i){
 const p=m.poll,tot=p.o.reduce((a,x)=>a+x.v,0);
 return `<b>📊 ${esc(p.q)}</b>`+p.o.map((x,j)=>{const pc=tot?Math.round(x.v*100/tot):0;return `<div class="po" onclick="vote(${i},${j})"><div class="pb" style="width:${pc}%"></div><span>${p.my===j?'✔ ':''}${esc(x.t)}</span><span>${fa(pc)}٪</span></div>`}).join('')+`<div class="mut small">${fa(tot)} رأی</div>`;
}
function vote(i,j){const p=S.msgs[V.chat][i].poll;if(p.my>-1)return toast('قبلاً رأی داده‌اید');p.o[j].v++;p.my=j;save();const y=$('#mw').scrollTop;chatView();$('#mw').scrollTop=y}
function msgResults(){
 const q=V.q.trim();if(q.length<2)return;const r=[];
 S.chats.forEach(c=>(S.msgs[c.id]||[]).forEach(m=>{if(m.t&&m.t.includes(q))r.push([c,m])}));
 if(r.length)$('#list').insertAdjacentHTML('beforeend',`<h3 class="pad">پیام‌ها (${fa(r.length)})</h3>`+r.slice(0,30).map(([c,m])=>`<div class="row" onclick="openChat('${c.id}')"><div class="rt"><b>${esc(c.name)}</b><span>${esc(m.t)}</span></div></div>`).join(''));
}
function like(i){const w=$('#mw'),y=w.scrollTop,m=S.msgs[V.chat][i];m.l=!m.l;save();chatView();$('#mw').scrollTop=y}
function keep(i){const m=S.msgs[V.chat][i];S.msgs.saved.push({s:m.me?meObj():m.s,t:m.t,ts:Date.now()});save();toast('در پیام‌های ذخیره‌شده ثبت شد')}
function addMsg(m){
 const a=(S.msgs[V.chat]=S.msgs[V.chat]||[]);a.push(m);save();
 const box=$('#msgs');if(box){box.insertAdjacentHTML('beforeend',msg(m,a.length-1));const w=$('#mw');w.scrollTop=w.scrollHeight}
}
function send(e){
 e.preventDefault();const i=$('#mi'),t=i.value.trim();if(!t)return;
 i.value='';addMsg({me:1,t,ts:Date.now()});
 if(V.chat==='bot')setTimeout(()=>{if(V.chat==='bot')addMsg({s:BOT,t:'پیام شما دریافت شد ✅ (ربات نمایشی)',ts:Date.now()})},700);
}
// ---------- فروشگاه ----------
const toman=c=>fa(c*20/1000)+' هزار تومان';
function preview(t){
 if(t==='shape')return OPT.shape.slice(0,4).map(o=>av('ا',o[2],26)).join('');
 if(t==='color')return OPT.color.slice(1).map(o=>`<i class="dot" style="background:${o[2]}"></i>`).join('');
 if(t==='frame')return OPT.frame.slice(1).map(o=>`<i class="mini ${o[2]}"></i>`).join('');
 if(t==='status')return '<span class="pill">🔥 در آتش</span><span class="pill">👑 پادشاه</span><span class="pill">🥷 نینجا</span><span class="pill">💎 الماسی</span>';
 return `<span style="font-size:34px">${t==='admin'?'🛡':'🖼'}</span>`;
}
function pcard(t){
 const own=S.own[t]||S.creator;
 return `<div class="card"><div class="pv">${preview(t)}</div><b>${LBL[t]}</b><div class="mut small">${DESC[t]}</div>
 <div class="mut small">🪙 ${fa(PRICE[t])} سکه · یا ${tm(TOM[t])}</div>
 ${own?`<button class="btn b2" onclick="go('me')">انتخاب از پروفایل ←</button>`:`<button class="btn" onclick="buy('${t}')">خرید با سکه</button>${API?`<button class="btn b2" onclick="bzBuy('item_${t}')">خرید از بازار</button>`:''}`}</div>`;
}
function shopTab(){
 $('#main').innerHTML=`<div class="pad">${S.creator&&API?'<button class="btn b3 sm" style="margin-bottom:8px" onclick="V.view=\'prices\';render()">✏️ ویرایش قیمت‌ها</button>':''}<div class="grid">${['shape','color','frame','status','custom','admin'].map(pcard).join('')}</div>
 <h3>خرید سکه</h3><div class="grid">${PACKS.map(p=>`<div class="card">${p[2]?`<div class="pill" style="color:var(--ac);font-weight:700">${p[2]}</div>`:''}<div class="pv" style="font-size:30px">🪙</div><b>${fa(p[0])} سکه</b><div class="mut small">${tm(p[1])}</div><button class="btn b2" onclick="packClick(${p[0]})">خرید</button></div>`).join('')}</div></div>`;
}
function buy(t){if(API)return rBuy(t);
 if(S.creator||S.own[t])return;
 if(S.coins<PRICE[t])return toast('سکه کافی نیست');
 S.coins-=PRICE[t];S.own[t]=1;save();toast('خریداری شد ✅ حالا با دکمهٔ «انتخاب از پروفایل» فعالش کن');
 const y=$('#main').scrollTop;render();$('#main').scrollTop=y;
}
// ---------- پروفایل ----------
function chips(t){
 return `<div class="mut small">${LBL[t]}</div><div class="chips">${opts(t).filter(x=>unl(t,x)).map(x=>`<button class="${S.sel[t]===x[0]?'on':''}" onclick="pick('${t}','${x[0]}')">${x[1]}</button>`).join('')}</div>`;
}
function pick(t,id){S.sel[t]=id;save();if(API)api('/api/profile',{sel:S.sel});const y=$('#main').scrollTop;render();$('#main').scrollTop=y}
function cfCard(){
 if(!(S.own.custom||S.creator))return `<div class="mut small">قاب اختصاصی را از فروشگاه بخرید تا اسم و تصویر دلخواهتان دور پیام بیاید.</div>`;
 const st=S.cf.status;
 return `<div class="mut small">قاب اختصاصی</div><div class="fld"><input id="cn" maxlength="20" placeholder="اسم روی قاب" value="${esc(S.cf.name)}"></div>
 <label class="btn b2 sm">انتخاب تصویر قاب<input type="file" accept="image/*" hidden onchange="cfImg(this)"></label>
 <button class="btn sm" onclick="submitCF()">${S.creator||API?'ثبت':'ارسال برای تأیید'}</button>
 ${st==='pending'?'<p class="pill">⏳ در انتظار تأیید ادمین</p><br><button class="btn b3 sm" onclick="S.cf.status=\'ok\';save();render()">تأیید ادمین (فقط نمایشی)</button>':st==='ok'?'<p class="pill">✅ تأیید شد؛ از قاب‌ها انتخابش کنید</p>':''}`;
}
function rs(f,n,cb){const r=new FileReader();r.onload=()=>{const i=new Image();i.onload=()=>{const c=document.createElement('canvas');c.width=c.height=n;const x=c.getContext('2d'),m=Math.min(i.width,i.height);x.drawImage(i,(i.width-m)/2,(i.height-m)/2,m,m,0,0,n,n);cb(c.toDataURL('image/jpeg',.8))};i.src=r.result};r.readAsDataURL(f)}
function cfImg(inp){const f=inp.files[0];if(f)rs(f,256,d=>{S.cf.img=d;save();toast('تصویر انتخاب شد؛ حالا ثبت کنید')})}
async function submitCF(){
 const n=$('#cn').value.trim();
 if(!S.creator&&RES.test(n))return toast('این نام رزرو شده است');
 if(!n||!S.cf.img)return toast('اسم و تصویر قاب را وارد کنید');
 if(API){const j=await api('/api/profile',{cf:{name:n,img:S.cf.img}});if(j){applyUser(j);render();toast('قاب اختصاصی ثبت شد ✅ حالا از قاب‌ها انتخابش کنید')}return}
 S.cf={name:n,img:S.cf.img,status:S.creator?'ok':'pending'};save();render();
}
function meTab(){
 const s=meObj();
 $('#main').innerHTML=`<div class="pad c"><div class="ph">${av(s.name,s.shape,96,s.img)}</div>
 <h2 class="nm ${s.creator?'cr':''}" style="margin:8px 0 0">${esc(s.name)}${s.creator?' 👑':''}${s.admin&&!s.creator?' <span class="vf">✔</span>':''}</h2>
 <p class="mut" style="margin:2px 0" dir="ltr">@${esc(s.user)}</p>
 ${s.creator?'<span class="pill">سازنده</span>':s.admin?'<span class="pill">ادمین گپ عمومی</span>':''}
 ${S.bio?`<p>${esc(S.bio)}</p>`:''}${s.status?`<br><span class="pill">${esc(s.status)}</span>`:''}<br>
 <button class="btn b2" onclick="V.edit=1;render()">ویرایش پروفایل</button>${S.creator&&API?'<br><button class="btn b3" onclick="V.view=\'bad\';render()">📋 لیست بدخواهان</button>':''}${S.creator&&API?'<br><button class="btn b3" onclick="V.view=\'payadm\';render()">💳 درخواست‌های خرید سکه</button>':''}
 <div class="card" style="margin-top:10px"><b>سکه‌های من: 🪙 ${fa(S.coins)}</b><br><button class="btn" onclick="daily()">دریافت ۵ سکه ورود روزانه</button></div>
 ${inviteCard()}${S.creator&&API?giftCard():''}
 <div class="card"><b>شخصی‌سازی</b>${['shape','color','frame','status','font'].map(chips).join('')}${cfCard()}</div>
 <div class="card"><button class="btn b3 sm" onclick="theme()">حالت شب/روز</button> <button class="btn b3 sm" onclick="logout()">خروج</button></div></div>`;
}
function editView(){
 $('#app').innerHTML=`<header><button class="bk" onclick="V.edit=0;render()">→</button><b>ویرایش پروفایل</b></header>
 <main><div class="pad c"><div class="ph">${av(S.dn||'ک',val('shape'),96,S.photo)}</div>
 <label class="btn b2 sm">انتخاب عکس<input type="file" accept="image/*" hidden onchange="photo(this)"></label>
 ${S.photo?'<button class="btn b3 sm" onclick="delPhoto()">حذف عکس</button>':''}
 <div class="fld">نام دلخواه<input id="e1" maxlength="24" value="${esc(S.dn)}"></div>
 <div class="fld">نام‌کاربری (انگلیسی)<input id="e2" dir="ltr" maxlength="20" value="${esc(S.un)}"></div>
 <div class="fld">بیوگرافی (حداکثر ۷۰ حرف)<textarea id="e3" rows="2" maxlength="70">${esc(S.bio)}</textarea></div>
 <div class="fld">تاریخ تولد<input id="e4" type="date" value="${esc(S.bd)}"></div>
 <div class="fld"><label><input id="e5" type="checkbox" style="width:auto" ${S.bdShow?'checked':''}> نمایش تاریخ تولد برای دیگران</label></div>
 <button class="btn" onclick="saveProfile()">ذخیره</button></div></main>`;
}
function photo(inp){const f=inp.files[0];if(!f)return;rs(f,192,async d=>{if(API){const j=await api('/api/profile',{photo:d});if(j){applyUser(j);render()}}else{S.photo=d;save();render()}})}
function saveProfile(){if(API)return rSaveProfile();
 const n=$('#e1').value.trim(),u=$('#e2').value.trim().toLowerCase();
 if(!S.creator&&(RES.test(n)||RES.test(u)))return toast('این نام رزرو شده است');
 if(!/^[a-z0-9_]{4,20}$/.test(u))return toast('نام‌کاربری: ۴ تا ۲۰ حرف انگلیسی، عدد یا _');
 S.dn=n;S.un=u;S.bio=$('#e3').value.trim();S.bd=$('#e4').value;S.bdShow=$('#e5').checked;
 save();V.edit=0;render();toast('ذخیره شد ✅');
}
function daily(){if(API)return rDaily();
 const d=new Date().toDateString();
 if(S.lastDaily===d)return toast('امروز سکه‌ات را گرفته‌ای');
 S.lastDaily=d;S.coins+=5;save();toast('۵ سکه گرفتی 🪙');render();
}
function copyLink(){
 const l='https://YOUR-DOMAIN/i/'+S.code;
 try{navigator.clipboard.writeText(l).then(()=>toast('کپی شد'),()=>toast(l))}catch(e){toast(l)}
}
function theme(){
 const dark=S.theme?S.theme==='dark':matchMedia('(prefers-color-scheme: dark)').matches;
 S.theme=dark?'light':'dark';save();render();
}
// ---------- حالت واقعی (متصل به سرور) ----------
const R={chats:[],msgs:[],last:0,cur:null,timer:null,busy:0,u:null};
async function api(path,body){
 const o={headers:{'X-Token':S.tok||''}};
 if(body!==undefined){o.method='POST';o.headers['Content-Type']='application/json';o.body=JSON.stringify(body)}
 try{
  const r=await fetch(API+path,o);const j=await r.json();
  if(r.status===401){S.logged=false;S.tok='';save();render();return null}
  if(!r.ok){toast(j.error||'خطا');return null}
  return j;
 }catch(e){toast('اتصال به سرور برقرار نیست');return null}
}
function applyUser(u){if(u.prices)applyPrices(u.prices);if(u.coins!==undefined){S.coins=u.coins;S.own=u.owned||{};S.icode=u.icode;S.invited=u.invited||0;S.pending=u.pending||0;S.usedCode=!!u.used_code}S.uid=u.id;S.dn=u.name;S.un=u.username;S.bio=u.bio||'';S.photo=u.img||'';S.phone=u.phone||S.phone;S.creator=!!u.creator;
 if(API)S.cf=u.cf?{name:u.cf.name,img:u.cf.img,status:'ok'}:{name:'',img:'',status:'none'};
 save()}
function selVals(sl){
 sl=sl||{};const g=t=>{const o=OPT[t].find(x=>x[0]===sl[t]);return o?o[2]:OPT[t][0][2]};
 return {shape:g('shape'),color:g('color'),frame:sl.frame==='crown'?'f-crown':sl.frame==='custom'?'f-custom':g('frame'),status:g('status'),font:g('font')};
}
function mapMsg(m){
 const s=m.s,v=selVals(s.sel);
 return {id:m.id,uid:m.uid,me:m.uid===S.uid?1:0,t:m.t,k:m.k||'',ts:m.ts,rp:m.rp,media:(m.k==='img'||m.k==='voice')?`${API}/api/media/${m.id}?t=${S.tok}`:'',s:{name:s.name,user:s.user,img:s.img,shape:v.shape,color:v.color,frame:v.frame,font:v.font,status:v.status,admin:s.admin,creator:s.creator,cfi:s.cf,stars:5}};
}
async function rFetch(){const j=await api('/api/chats');if(j)R.chats=j}
async function rLoad(){await rFetch();rList()}
function rChatsTab(){
 $('#main').innerHTML=`<div class="srch"><input placeholder="جستجوی کاربر، گروه و کانال…" value="${esc(V.q)}" oninput="V.q=this.value;rSearch()"></div>
 <div class="pad" style="display:flex;gap:6px;flex-wrap:wrap"><button class="btn sm b2" onclick="V.view='newg';render()">＋ گروه</button><button class="btn sm b2" onclick="V.view='newc';render()">＋ کانال</button><button class="btn sm b3" onclick="V.view='contacts';render()">👥 مخاطبین</button><button class="btn sm b3" onclick="V.view='bad';render()">📋 بدخواهان</button></div><div id="list"></div>`;
 rList();rLoad();
 clearInterval(R.lt);R.lt=setInterval(()=>{if(V.tab==='chat'&&!V.chat&&!V.view&&S.logged)rLoad();else if(!S.logged)clearInterval(R.lt)},5000);
 if(V.q.trim().length>=2)rSearch();
}
function rList(){
 const el=$('#list');if(!el||V.q.trim().length>=2)return;
 el.innerHTML=R.chats.map(c=>`<div class="row" onclick="rOpen(${c.id})">${av(c.title||'؟','circle',46,c.img)}<div class="rt"><b>${esc(c.title)}${c.adm?' <span class="vf">✔</span>':''}${c.id===1?' 📌':''}${c.type==='channel'?' 📢':''}</b><span class="mut">${esc(c.last||'پیامی نیست')}</span></div>${c.unread?`<i class="bd">${c.unread>99?'۹۹+':fa(c.unread)}</i>`:''}</div>`).join('')||'<p class="mut c">چتی نیست؛ دنبال کسی بگردید</p>';
}
let rst=null;
function rSearch(){
 clearTimeout(rst);const s=V.q.trim();if(s.length<2){rList();return}
 rst=setTimeout(async()=>{
  const j=await api('/api/search?q='+encodeURIComponent(s));if(!j||V.q.trim()!==s)return;
  $('#list').innerHTML=(j.users.length?'<h3 class="pad">کاربران</h3>':'')+j.users.map(u=>`<div class="row" onclick="openUser(${u.id})">${av(u.name,'circle',46,u.img)}<div class="rt"><b>${esc(u.name)}</b><span class="mut" dir="ltr">@${esc(u.username)}</span></div></div>`).join('')
  +(j.chats.length?'<h3 class="pad">گروه‌ها و کانال‌ها</h3>':'')+j.chats.map(c=>`<div class="row" onclick="rJoin(${c.id},${c.member?1:0})">${av(c.title,'circle',46)}<div class="rt"><b>${esc(c.title)}${c.type==='channel'?' 📢':''}</b><span class="mut" dir="ltr">@${esc(c.username)}</span></div></div>`).join('')
  ||'<p class="mut c">چیزی پیدا نشد</p>';
 },350);
}
async function rJoin(id,member){if(!member){if(!await api('/api/chat/join',{id}))return}await rFetch();rOpen(id)}
function rOpen(id){V.chat=id;V.view=null;render()}
function rBack(){clearInterval(R.timer);V.chat=null;V.reply=null;render()}
function rChatView(){
 const c=R.chats.find(x=>x.id===V.chat)||{title:'چت',type:'',role:'',peer:null};
 R.cur=c;const canPost=c.type!=='channel'||['owner','admin'].includes(c.role);
 const grp=['group','channel','public'].includes(c.type);
 $('#app').innerHTML=`<header><button class="bk" onclick="rBack()">→</button><b ${c.peer?`onclick="openUser(${c.peer})"`:grp?`onclick="openInfo(${c.id})"`:''} style="cursor:pointer">${esc(c.title)}${c.type==='channel'?' 📢':''}${grp?' ⓘ':''}</b></header><div id="pb"></div>
 <main id="mw"><div id="msgs"></div></main><div id="rpb"></div>
 ${canPost?`<form onsubmit="rSend(event)"><button type="button" class="bk" onclick="$('#fi').click()">📷</button><input id="fi" type="file" accept="image/*" hidden onchange="rImg(this)"><button type="button" class="bk" id="vb" onclick="rVoice()">🎤</button><input id="mi" autocomplete="off" placeholder="پیام…"><button class="btn sm">ارسال</button></form>`:'<div class="pad c mut small">فقط ادمین‌ها می‌توانند پست بگذارند</div>'}`;
 V.reply=null;R.msgs=[];R.last=0;R.pin=null;R.canPin=false;clearInterval(R.timer);rPoll(true);R.timer=setInterval(()=>rPoll(false),2500);
}
function pinBar2(){const e=$('#pb');if(e)e.innerHTML=R.pin?`<div class="pinbar" onclick="goMsg(${R.pin.id})">📌 ${esc(R.pin.t)} ${R.canPin?`<span class="mut small" onclick="event.stopPropagation();rPin(0)">(برداشتن)</span>`:''}</div>`:''}
function goMsg(id){const e=$('#m'+id);if(e){e.scrollIntoView({block:'center'});e.style.outline='2px solid var(--ac)';setTimeout(()=>{e.style.outline=''},1300)}else toast('پیام در لیست فعلی نیست')}
async function rPin(id){if(R.pin&&R.pin.id===id)id=0;const j=await api('/api/pin',{chat:V.chat,id});if(j){R.pin=j.pin;pinBar2();toast(id?'سنجاق شد 📌':'سنجاق برداشته شد')}}
function rReply(i){const m=R.msgs[i];if(!m)return;V.reply={id:m.id,name:(m.me?meObj():m.s).name,t:pvT(m)};rpBar();const x=$('#mi');if(x)x.focus()}
function rpBar(){const e=$('#rpb');if(e)e.innerHTML=V.reply?`<div class="rpl"><span>↩️ ${esc(V.reply.name)}: ${esc(V.reply.t)}</span><button class="bk" style="font-size:16px" onclick="V.reply=null;rpBar()">✕</button></div>`:''}
async function rPoll(first){
 const cid=V.chat;if(cid==null||R.busy)return;R.busy=1;
 try{
  const j=await api(`/api/messages?chat=${cid}&after=${R.last}`);
  if(!j||V.chat!==cid)return;
  R.canPin=!!j.can_pin;R.pin=j.pin;pinBar2();
  if(!j.msgs.length)return;
  const box=$('#msgs'),w=$('#mw');if(!box)return;
  const atEnd=first||w.scrollHeight-w.scrollTop-w.clientHeight<90;
  j.msgs.forEach(m=>{const mm=mapMsg(m);R.msgs.push(mm);box.insertAdjacentHTML('beforeend',msg(mm,R.msgs.length-1));R.last=Math.max(R.last,m.id)});
  if(atEnd)w.scrollTop=w.scrollHeight;
 }finally{R.busy=0}
}
async function rSend(e){
 e.preventDefault();const i=$('#mi'),t=i.value.trim();if(!t)return;i.value='';
 const j=await api('/api/send',{chat:V.chat,text:t,reply:V.reply?V.reply.id:0});
 if(j){V.reply=null;rpBar();rPoll(false)}else i.value=t;
}
function rz(f,mx,cb){const r=new FileReader();r.onload=()=>{const i=new Image();i.onload=()=>{const k=Math.min(1,mx/Math.max(i.width,i.height)),c=document.createElement('canvas');c.width=Math.round(i.width*k);c.height=Math.round(i.height*k);c.getContext('2d').drawImage(i,0,0,c.width,c.height);cb(c.toDataURL('image/jpeg',.7))};i.onerror=()=>toast('تصویر نامعتبر است');i.src=r.result};r.readAsDataURL(f)}
async function sendMedia(d){const j=await api('/api/send',{chat:V.chat,media:d,reply:V.reply?V.reply.id:0});if(j){V.reply=null;rpBar();rPoll(false)}}
function rImg(inp){const f=inp.files[0];inp.value='';if(!f)return;rz(f,960,d=>{if(d.length>420000)return toast('عکس خیلی بزرگ است');sendMedia(d)})}
let REC=null,REC_T=0;
function micAsk(){return new Promise(res=>{
 const d=document.createElement('div');
 d.style.cssText='position:fixed;inset:0;background:rgba(0,0,0,.55);z-index:9999;display:flex;align-items:center;justify-content:center;padding:20px';
 d.innerHTML='<div class="card" style="max-width:320px;width:100%;text-align:center"><div style="font-size:38px">🎤</div><b>دسترسی به میکروفون</b><p class="mut small">برای ارسال پیام صوتی، به میکروفون گوشی‌ات نیاز داریم.</p><button class="btn" id="mkY">مجاز</button> <button class="btn b3" id="mkN">غیر مجاز</button></div>';
 document.body.appendChild(d);
 d.querySelector('#mkY').onclick=()=>{d.remove();res(true)};
 d.querySelector('#mkN').onclick=()=>{d.remove();res(false)};
})}
async function micStream(){
 if(!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia||!window.MediaRecorder){const e=new Error('x');e.name='Unsupported';throw e}
 return navigator.mediaDevices.getUserMedia({audio:true});
}
async function rVoice(){
 if(REC){REC.stop();return}
 if(!S.mic){
  if(!await micAsk())return toast('دسترسی میکروفون داده نشد');
 }
 let st;
 try{st=await micStream()}
 catch(e){
  S.mic=0;save();
  if(e.name==='Unsupported')return toast('این مرورگر یا اتصال از ضبط صدا پشتیبانی نمی‌کند (باید HTTPS باشد)');
  if(e.name==='NotFoundError')return toast('میکروفونی پیدا نشد');
  return toast('میکروفون در تنظیمات گوشی/مرورگر بسته است؛ آن را «مجاز» کن و دوباره بزن');
 }
 S.mic=1;save();
 let mt='';try{mt=['audio/webm;codecs=opus','audio/webm','audio/mp4','audio/ogg'].find(x=>MediaRecorder.isTypeSupported(x))||''}catch(e){}
 try{
  const ch=[],cid=V.chat;let mr;
  try{mr=new MediaRecorder(st,mt?{mimeType:mt}:undefined)}catch(e){mr=new MediaRecorder(st)}
  mr.ondataavailable=e=>{if(e.data&&e.data.size)ch.push(e.data)};
  mr.onstop=()=>{clearTimeout(REC_T);st.getTracks().forEach(t=>t.stop());REC=null;const b=$('#vb');if(b){b.textContent='🎤';b.style.color=''}
   const type=(mr.mimeType||mt||'audio/webm');
   const blob=new Blob(ch,{type});if(blob.size<800){return toast('صدایی ضبط نشد؛ دوباره امتحان کن')}if(V.chat!==cid)return;
   const fr=new FileReader();fr.onload=()=>{if(fr.result.length>600000)return toast('پیام صوتی خیلی بلند است');sendMedia(fr.result)};fr.readAsDataURL(blob)};
  mr.start(250);REC=mr;const b=$('#vb');if(b){b.textContent='⏹';b.style.color='#e53935'}
  toast('در حال ضبط… برای ارسال دوباره ⏹ بزن');REC_T=setTimeout(()=>{if(REC)REC.stop()},45000);
 }catch(e){st.getTracks().forEach(t=>t.stop());REC=null;toast('شروع ضبط ممکن نشد')}
}
async function openUser(id){
 if(!API||!id)return;
 if(id===S.uid){clearInterval(R.timer);V.chat=null;V.view=null;V.tab='me';return render()}
 const u=await api('/api/user?id='+id);if(!u)return;
 R.u=u;V.view='user';clearInterval(R.timer);render();
}
function rViews(){
 if(V.view==='user')return userView();
 if(V.view==='info')return infoView();
 if(V.view==='contacts')return contactsView();
  if(V.view==='payadm')return payAdmView();
  if(V.view==='prices')return pricesView();
 if(V.view==='bad')return badView();
 return newView();
}
async function openInfo(id){const j=await api('/api/chat/info?id='+id);if(!j)return;R.info=j;V.view='info';clearInterval(R.timer);render()}
function infoView(){
 const c=R.info;
 $('#app').innerHTML=`<header><button class="bk" onclick="V.view=null;render()">→</button><b>${c.type==='channel'?'کانال':'گروه'}</b></header>
 <main><div class="pad c"><div class="ph">${av(c.title,'circle',96,c.img)}</div><h2 style="margin:8px 0 0">${esc(c.title)}</h2>${c.username?`<p class="mut" dir="ltr" style="margin:2px 0">@${esc(c.username)}</p>`:''}<p class="mut small">${fa(c.total)} عضو</p>
 ${c.can_edit?`<div class="card"><b>ویرایش</b><br><label class="btn b2 sm">تغییر عکس<input type="file" accept="image/*" hidden onchange="chPhoto(this)"></label>${c.img?'<button class="btn b3 sm" onclick="chDelPhoto()">حذف عکس</button>':''}
 <div class="fld">عنوان<input id="ct" maxlength="50" value="${esc(c.title)}"></div>${c.type==='public'?'':`<div class="fld">نام‌کاربری<input id="cu" dir="ltr" maxlength="32" value="${esc(c.username||'')}"></div>`}<button class="btn sm" onclick="chSave()">ذخیره</button></div>`:''}
 ${c.id!==1&&c.role!=='owner'?'<button class="btn b3 sm" onclick="chLeave()">خروج از '+(c.type==='channel'?'کانال':'گروه')+'</button>':''}</div>
 <h3 class="pad">اعضا</h3>${c.members.map(m=>`<div class="row" onclick="openUser(${m.id})">${av(m.name,'circle',40,m.img)}<div class="rt"><b>${esc(m.name)}${m.creator?' 👑':m.admin?' <span class="vf">✔</span>':''}</b><span class="mut" dir="ltr">@${esc(m.username)}${m.role!=='member'?' · '+(m.role==='owner'?'owner':'admin'):''}</span></div>${c.role==='owner'&&c.id!==1&&m.role!=='owner'?`<button class="btn sm b2" onclick="event.stopPropagation();chRole(${m.id},${m.role==='admin'?0:1})">${m.role==='admin'?'عزل':'ادمین'}</button>`:''}${c.can_edit&&c.id!==1&&m.role!=='owner'&&m.id!==S.uid?`<button class="btn sm b3" onclick="event.stopPropagation();chKick(${m.id})">حذف</button>`:''}</div>`).join('')}</main>`;
}
async function chEdit(o){const j=await api('/api/chat/edit',Object.assign({id:R.info.id},o));if(j){await rFetch();await openInfo(R.info.id);toast('ذخیره شد ✅')}}
function chPhoto(inp){const f=inp.files[0];if(f)rs(f,192,d=>chEdit({photo:d}))}
function chDelPhoto(){chEdit({photo:''})}
function chSave(){const u=$('#cu');chEdit({title:$('#ct').value.trim(),username:u?u.value.trim().toLowerCase():undefined})}
async function chKick(id){if(await api('/api/chat/kick',{id:R.info.id,uid:id}))openInfo(R.info.id)}
async function chRole(id,on){if(await api('/api/chat/role',{id:R.info.id,uid:id,admin:on}))openInfo(R.info.id)}
async function chLeave(){if(await api('/api/chat/leave',{id:R.info.id})){V.view=null;V.chat=null;await rFetch();render()}}
function userView(){
 const u=R.u,v=selVals(u.sel);
 $('#app').innerHTML=`<header><button class="bk" onclick="V.view=null;render()">→</button><b>پروفایل</b></header>
 <main><div class="pad c"><div class="ph">${av(u.name,v.shape,96,u.img)}</div>
 <h2 class="nm ${u.creator?'cr':''}" style="margin:8px 0 0">${esc(u.name)}${u.creator?' 👑':u.admin?' <span class="vf">✔</span>':''}</h2>
 <p class="mut" style="margin:2px 0" dir="ltr">@${esc(u.username)}</p>${u.bio?`<p>${esc(u.bio)}</p>`:''}
 <button class="btn" onclick="rPrivate(${u.id})">پیام</button><br>
 <button class="btn b2 sm" onclick="rContact(${u.id},${u.contact?0:1})">${u.contact?'حذف از مخاطبین':'افزودن به مخاطبین'}</button>
 <button class="btn b3 sm" onclick="rBlock(${u.id},${u.blocked?0:1})">${u.blocked?'آنبلاک':'بلاک'}</button>
 <div class="card" style="margin-top:12px"><b>🪙 انتقال سکه به ${esc(u.name)}</b><div class="fld"><input id="ta" inputmode="numeric" placeholder="تعداد سکه"></div><button class="btn sm" onclick="rTransfer(${u.id})">انتقال</button><p class="mut small">انتقال در گپ عمومی اعلام می‌شود.</p></div>
 ${S.creator?`<br><button class="btn b3 sm" onclick="${u.bad?`badDelP(${u.id})`:`badAddP(${u.id})`}">${u.bad?'حذف از لیست بدخواهان':'افزودن به لیست بدخواهان'}</button> <button class="btn sm" style="background:#c62828" onclick="banP(${u.id},${u.banned?0:1})">${u.banned?'رفع بن':'🚫 بن از برنامه'}</button>${unlockBox(u)}`:''}</div></main>`;
}
async function rTransfer(id){
 const a=parseInt($('#ta').value.replace(/[۰-۹]/g,d=>'۰۱۲۳۴۵۶۷۸۹'.indexOf(d)),10);
 if(!a||a<1)return toast('تعداد سکه را وارد کنید');
 const j=await api('/api/transfer',{id,amount:a});
 if(j){applyUser(j);$('#ta').value='';toast('انتقال انجام شد ✅ در گپ عمومی اعلام شد')}
}
async function rPrivate(id){const j=await api('/api/chat/private',{id});if(!j)return;await rFetch();rOpen(j.id)}
async function rContact(id,add){if(await api('/api/contact',{id,add})){R.u.contact=!!add;toast(add?'به مخاطبین اضافه شد':'از مخاطبین حذف شد');userView()}}
async function rBlock(id,block){if(await api('/api/block',{id,block})){R.u.blocked=!!block;toast(block?'بلاک شد':'آنبلاک شد');userView()}}
async function contactsView(){
 $('#app').innerHTML=`<header><button class="bk" onclick="V.view=null;render()">→</button><b>مخاطبین</b></header><main id="cl"><p class="mut c pad">…</p></main>`;
 const j=await api('/api/contacts'),el=$('#cl');if(!j||!el)return;
 el.innerHTML=j.map(u=>`<div class="row" onclick="openUser(${u.id})">${av(u.name,'circle',46,u.img)}<div class="rt"><b>${esc(u.name)}</b><span class="mut" dir="ltr">@${esc(u.username)}</span></div></div>`).join('')||'<p class="mut c pad">مخاطبی ندارید؛ از جستجو کاربر پیدا کنید</p>';
}
function newView(){
 const ch=V.view==='newc';
 $('#app').innerHTML=`<header><button class="bk" onclick="V.view=null;render()">→</button><b>${ch?'کانال':'گروه'} جدید</b></header>
 <main><div class="pad"><div class="fld">عنوان<input id="gt" maxlength="50"></div>
 <div class="fld">نام‌کاربری (برای جستجو و پیوستن دیگران؛ بدون آن خصوصی می‌ماند)<input id="gu" dir="ltr" maxlength="32"></div>
 <button class="btn" onclick="rCreate('${ch?'channel':'group'}')">ساخت</button></div></main>`;
}
async function rCreate(type){
 const j=await api('/api/chat/create',{type,title:$('#gt').value.trim(),username:$('#gu').value.trim().toLowerCase()});
 if(!j)return;await rFetch();rOpen(j.id);
}
async function rSaveProfile(){
 const j=await api('/api/profile',{name:$('#e1').value.trim(),username:$('#e2').value.trim().toLowerCase(),bio:$('#e3').value.trim()});
 if(!j)return;applyUser(j);S.bd=$('#e4').value;S.bdShow=$('#e5').checked;save();V.edit=0;render();toast('ذخیره شد ✅');
}
function delPhoto(){
 if(API){api('/api/profile',{photo:''}).then(j=>{if(j){applyUser(j);render()}})}else{S.photo='';save();render()}
}
// ---------- لیست بدخواهان (فقط سازنده) ----------
function badView(){
 $('#app').innerHTML=`<header><button class="bk" onclick="V.view=null;render()">→</button><b>لیست بدخواهان</b></header>
 <main>${S.creator?`<div class="pad"><div class="fld">نام‌کاربری<input id="bu" dir="ltr" placeholder="@username"></div>
 <div class="fld">یادداشت<input id="bn" maxlength="200"></div>
 <label class="small"><input id="bb" type="checkbox" style="width:auto"> 🚫 بن (مسدود از برنامه)</label><br>
 <button class="btn sm" onclick="badAdd()">افزودن</button></div>`:''}<div id="bl2"></div></main>`;
 badLoad();
}
async function badLoad(){
 const j=await api('/api/bad'),el=$('#bl2');if(!j||!el)return;
 el.innerHTML=j.map(b=>S.creator?`<div class="card" style="margin:8px 14px;text-align:right"><b>${esc(b.name)}</b> <span class="mut small" dir="ltr">@${esc(b.username)} · ${esc(b.phone)}</span>
 <div class="small">${esc(b.note||'—')}</div><label class="small"><input type="checkbox" style="width:auto" ${b.ban?'checked':''} onchange="badSet(${b.uid},this.checked)"> 🚫 بن (مسدود از برنامه)</label>
 <button class="btn b3 sm" onclick="badDel(${b.uid})">حذف از لیست</button></div>`:`<div class="card" style="margin:8px 14px;text-align:right">${esc(b.note||'—')}</div>`).join('')||'<p class="mut c pad">لیست خالی است</p>';
}
async function badAdd(){
 const j=await api('/api/bad/set',{username:$('#bu').value.trim(),note:$('#bn').value.trim(),ban:$('#bb').checked});
 if(j){toast('اضافه شد');$('#bu').value='';$('#bn').value='';badLoad()}
}
async function badSet(id,ban){if(await api('/api/bad/set',{id,ban}))toast(ban?'مسدود شد':'رفع مسدودی شد')}
async function badDel(id){if(await api('/api/bad/del',{id}))badLoad()}
async function badAddP(id){if(await api('/api/bad/set',{id})){R.u.bad=true;toast('به لیست اضافه شد');userView()}}
async function badDelP(id){if(await api('/api/bad/del',{id})){R.u.bad=false;toast('از لیست حذف شد');userView()}}
// ---------- سکه، خرید و دعوت (همه‌چیز را سرور تصمیم می‌گیرد) ----------
async function rBuy(t){const j=await api('/api/buy',{item:t});if(j){applyUser(j);toast('خریداری شد ✅ حالا از «انتخاب از پروفایل» فعالش کن');const y=$('#main').scrollTop;render();$('#main').scrollTop=y}}
async function rDaily(){const j=await api('/api/daily',{});if(j){applyUser(j);toast('۵ سکه گرفتی 🪙');render()}}
async function useCode(){const j=await api('/api/invite/use',{code:$('#ic').value.trim()});if(j){applyUser(j);toast(j.msg||'ثبت شد');render()}}
function copyCode(){try{navigator.clipboard.writeText(S.icode||'').then(()=>toast('کپی شد'),()=>toast(S.icode))}catch(e){toast(S.icode)}}
function inviteCard(){
 if(!API)return '<div class="card"><b>دعوت دوستان</b><p class="mut small">در حالت نمایشی فعال نیست.</p></div>';
 return `<div class="card"><b>کد دعوت من</b><div class="lnk" dir="ltr" style="font-size:26px;letter-spacing:4px">${esc(S.icode||'…')}</div>
 <button class="btn b2 sm" onclick="copyCode()">کپی کد</button>
 <p class="mut small">هر دوستی که این کد را وارد کند و فعال شود، ۵۰ سکه به شما می‌رسد.<br>دعوت موفق: ${fa(S.invited||0)} نفر · در انتظار فعال‌شدن: ${fa(S.pending||0)}</p>
 ${S.usedCode?'<p class="pill">✅ کد دعوت وارد شده است</p>':'<div class="fld">کد دعوت دوستت (۸ رقم)<input id="ic" inputmode="numeric" maxlength="8" dir="ltr"></div><button class="btn sm" onclick="useCode()">ثبت کد</button><p class="mut small">فقط در ۳ روز اول ساخت حساب قابل ثبت است.</p>'}</div>`;
}
function giftCard(){return `<div class="card"><b>هدیه‌ی سکه (فقط سازنده)</b><div class="fld"><input id="gu2" dir="ltr" placeholder="@username"></div><div class="fld"><input id="ga" inputmode="numeric" placeholder="تعداد سکه"></div><button class="btn sm" onclick="giftCoins()">ارسال</button></div>`}
async function giftCoins(){const j=await api('/api/coins/grant',{username:$('#gu2').value.trim(),amount:parseInt($('#ga').value,10)});if(j)toast('انجام شد ✅')}
// ---------- خرید درون‌برنامه‌ای کافه‌بازار ----------
const BZ=window.Bazaar||null; // فقط داخل برنامهٔ اندروید وجود دارد
if(BZ)document.documentElement.classList.add('app');
const stFa={pending:'⏳ در انتظار بررسی',ok:'✅ تأیید شد',rej:'❌ رد شد'};
function packClick(c){bzBuy('coins_'+c)}
function bzBuy(sku){
 if(!API||!S.tok)return toast('اول وارد شوید');
 if(!BZ)return toast('خرید فقط داخل برنامهٔ اندروید (کافه‌بازار) فعال است');
 toast('در حال اتصال به بازار…');
 BZ.buy(sku,'u'+S.uid);
}
async function bzResult(r){
 if(!r)return;
 if(r.type==='cancel')return toast('خرید لغو شد');
 if(r.type==='error')return toast(r.msg||'خرید انجام نشد');
 if(r.type!=='purchase')return;
 const j=await api('/api/bazaar/verify',{originalJson:r.originalJson,signature:r.signature});
 if(j){applyUser(j);render();toast(j.dup?'این خرید قبلاً ثبت شده بود ✅':'خرید با موفقیت انجام شد ✅');if(BZ)BZ.consume(r.token)}
}
window.bzResult=bzResult;
function bzRestore(){if(BZ&&API&&S.tok&&S.logged)BZ.restore()}
const PKEYS=['shape','color','frame','status','custom','admin'];
function pricesView(){
 const row=(l,id,v)=>`<div class="fld">${l}<input id="${id}" inputmode="numeric" dir="ltr" value="${v}"></div>`;
 $('#app').innerHTML=`<header><button class="bk" onclick="V.view=null;render()">→</button><b>ویرایش قیمت‌ها</b></header><main><div class="pad">
 <p class="mut small">تغییر قیمت بلافاصله برای همه اعمال می‌شود. قیمت سکه‌ای واقعاً از موجودی کم می‌شود؛ اما قیمت تومانی فقط نمایشی است و مبلغ واقعی پرداخت از پنل کافه‌بازار می‌آید، پس آن‌جا هم باید همان قیمت را بگذاری.</p>
 <h3>قابلیت‌ها</h3>${PKEYS.map(t=>`<div class="card" style="text-align:right;margin:8px 0"><b>${LBL[t]}</b>${row('قیمت با سکه 🪙','pc_'+t,PRICE[t])}${row('قیمت تومانی','pt_'+t,TOM[t])}</div>`).join('')}
 <h3>بسته‌های سکه</h3>${PACKS.map(p=>`<div class="card" style="text-align:right;margin:8px 0"><b>${fa(p[0])} سکه</b>${row('قیمت تومانی','pk_'+p[0],p[1])}</div>`).join('')}
 <button class="btn" onclick="savePrices()">ذخیره قیمت‌ها</button></div></main>`;
}
async function savePrices(){
 const n=id=>parseInt(en($('#'+id).value).replace(/[,٬\s]/g,''),10);
 const coin={},toman={},packs={};
 PKEYS.forEach(t=>{coin[t]=n('pc_'+t);toman[t]=n('pt_'+t)});
 PACKS.forEach(p=>{packs[p[0]]=n('pk_'+p[0])});
 if([...Object.values(coin),...Object.values(toman),...Object.values(packs)].some(x=>!(x>0)))return toast('همهٔ قیمت‌ها باید عدد مثبت باشند');
 const j=await api('/api/prices/set',{coin,toman,packs});
 if(j){applyPrices(j);toast('قیمت‌ها ذخیره شد ✅');V.view=null;render()}
}
async function payAdmView(){
 $('#app').innerHTML=`<header><button class="bk" onclick="V.view=null;render()">→</button><b>درخواست‌های خرید سکه</b></header><main id="pa"><p class="mut c pad">…</p></main>`;
 const j=await api('/api/pay/list'),el=$('#pa');if(!j||!el)return;
 el.innerHTML=j.map(r=>`<div class="card" style="margin:8px 14px;text-align:right"><b>${esc(r.name)}</b> <span class="mut small" dir="ltr">@${esc(r.username)} · ${esc(r.phone)}</span>
 <div>${r.item?esc(LBL[r.item]||r.item):fa(r.coins)+' سکه'} · ${fa(r.toman)} تومان</div><div class="small" dir="ltr">کد پیگیری: <b>${esc(r.ref)}</b> · مبلغ: ${esc(r.paid)}</div>
 <button class="btn sm" onclick="payDecide(${r.id},1)">تأیید و افزودن سکه</button> <button class="btn b3 sm" onclick="payDecide(${r.id},0)">رد</button></div>`).join('')||'<p class="mut c pad">درخواستی در انتظار نیست</p>';
}
async function payDecide(id,ok){if(await api('/api/pay/decide',{id,ok})){toast(ok?'سکه اضافه شد ✅':'رد شد');payAdmView()}}
function unlockBox(u){
 const ks=['shape','color','frame','status','custom','admin'];
 return `<div class="card" style="margin-top:12px"><b>🎁 آزادسازی قابلیت برای این کاربر</b><div class="chips">${ks.map(k=>`<button class="${u.owned&&u.owned[k]?'on':''}" onclick="unlockP(${u.id},'${k}',${u.owned&&u.owned[k]?0:1})">${k==='admin'?'👮 ادمین':LBL[k]}</button>`).join('')}</div><p class="mut small">سبز = آزاد است. لمس برای آزاد/بستن</p></div>`;
}
async function unlockP(id,item,on){const j=await api('/api/unlock',{id,item,on});if(j){R.u.owned=j.owned;if(item==='admin')R.u.admin=!!on;toast(on?'آزاد شد ✅':'گرفته شد');userView()}}
async function banP(id,ban){if(await api('/api/bad/set',{id,ban})){R.u.banned=!!ban;R.u.bad=true;toast(ban?'بن شد 🚫':'رفع بن شد');userView()}}
if(API&&'serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});
history.replaceState({d:0},'');
window.addEventListener('popstate',()=>{
 if(V.view){V.view=null}
 else if(V.edit){V.edit=0}
 else if(V.chat!=null){clearInterval(R.timer);V.chat=null;V.reply=null}
 else if(V.tab!=='chat'){V.tab='chat'}
 render();
});
render();
if(API&&S.tok&&S.logged)api('/api/me').then(j=>{if(j){applyUser(j);render();bzRestore()}});
</script>
</body>
</html>
"""


# ======================= server + database + login bot =======================
import base64, hashlib, hmac, secrets, sqlite3, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.getenv("PORT") or os.getenv("SERVER_PORT") or 8000)
TTL = 300                                   # login lifetime (seconds)
REG_TTL = 900                               # time allowed to finish registration after Soroush verification
LOGINS, WAIT, HITS, BAD, LAST_SEND, LAST_SEEN = {}, {}, {}, {}, {}, {}
LOCK = threading.Lock()
RES = re.compile(r"(ادمین|سازنده|مدیر|پشتیبان|admin|creator|support)", re.I)
UNAME = re.compile(r"[a-z0-9_]{4,32}")
DB, DBL = None, threading.Lock()
# ---- economy rules (the server decides; the browser can never change a balance) ----
PRICE = {"shape": 1500, "color": 1500, "frame": 2500, "status": 1500, "custom": 4000, "admin": 20000}
ITEM_TOMAN = {"shape": 20000, "color": 20000, "frame": 30000, "status": 20000, "custom": 50000, "admin": 300000}
CREATOR_COINS = 999999          # the creator always has this balance
DAILY_COINS = 5
INVITE_REWARD = 50
INVITE_WINDOW = 3 * 86400        # a new user may enter an invite code only in the first 3 days
INVITE_MIN_AGE = 24 * 3600       # reward is paid only after the friend has been here 24h ...
INVITE_MIN_MSGS = 5              # ... and sent at least 5 messages (not to themselves)
INVITER_DAILY_CAP = 5            # max rewarded invites per inviter per 24h
INVITER_TOTAL_CAP = 200          # max rewarded invites per inviter, ever
SEL_IDS = {
    "shape": ["circle", "rounded", "hex", "diamond", "heart"],
    "color": ["def", "pink", "red", "orange", "gold", "yellow", "green", "teal", "sky", "blue", "navy", "purple", "gray"],
    "frame": ["none", "gold", "neon", "teal", "rose"],
    "status": ["none", "busy", "meet", "away", "dnd", "ninja", "fire", "king", "cool", "vip", "diamond", "rocket", "storm",
               "lion", "wolf", "skull", "devil", "angel", "ghost", "alien", "game", "music", "gym", "study", "work", "car",
               "trip", "coffee", "food", "sleep", "night", "love", "sad", "rain", "party", "star"]}
SEL_IDS["font"] = ["def", "lalezar", "mirza", "rakkas", "aref", "reem", "katibeh", "lemon", "elm", "changa", "harm", "amiri", "nast"]
CODE_TRIES = {}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, phone TEXT UNIQUE, username TEXT UNIQUE, name TEXT,
  bio TEXT DEFAULT '', photo TEXT DEFAULT '', pv INTEGER DEFAULT 0, sel TEXT DEFAULT '{}',
  creator INTEGER DEFAULT 0, admin INTEGER DEFAULT 0, coins INTEGER DEFAULT 0, created REAL, seen REAL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, uid INTEGER, created REAL);
CREATE TABLE IF NOT EXISTS contacts(uid INTEGER, cid INTEGER, PRIMARY KEY(uid,cid));
CREATE TABLE IF NOT EXISTS blocks(uid INTEGER, bid INTEGER, PRIMARY KEY(uid,bid));
CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY, type TEXT, title TEXT, username TEXT UNIQUE, owner INTEGER, created REAL);
CREATE TABLE IF NOT EXISTS members(chat INTEGER, uid INTEGER, role TEXT, PRIMARY KEY(chat,uid));
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, chat INTEGER, uid INTEGER, text TEXT, ts REAL);
CREATE INDEX IF NOT EXISTS msg_chat ON messages(chat,id);
CREATE TABLE IF NOT EXISTS owned(uid INTEGER, item TEXT, PRIMARY KEY(uid,item));
CREATE TABLE IF NOT EXISTS coin_log(id INTEGER PRIMARY KEY, uid INTEGER, delta INTEGER, reason TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS daily(uid INTEGER PRIMARY KEY, day TEXT);
CREATE TABLE IF NOT EXISTS icodes(code TEXT PRIMARY KEY, uid INTEGER UNIQUE);
CREATE TABLE IF NOT EXISTS invites(invitee INTEGER PRIMARY KEY, inviter INTEGER, ts REAL, paid INTEGER DEFAULT 0, paid_ts REAL);
CREATE TABLE IF NOT EXISTS payreq(id INTEGER PRIMARY KEY, uid INTEGER, coins INTEGER, toman INTEGER, paid INTEGER, ref TEXT UNIQUE, status TEXT, ts REAL, decided REAL);
CREATE TABLE IF NOT EXISTS bazaar(token TEXT PRIMARY KEY, order_id TEXT, uid INTEGER, sku TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS badlist(uid INTEGER PRIMARY KEY, note TEXT DEFAULT '', ban INTEGER DEFAULT 0, ts REAL);
CREATE TABLE IF NOT EXISTS reads(chat INTEGER, uid INTEGER, last INTEGER, PRIMARY KEY(chat,uid));
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
"""


def init_db(path=None):
    global DB
    cands = [path] if path else [os.path.join(b, "crm.db") for b in (HERE, os.path.expanduser("~"), os.getcwd())]
    for p in cands:
        try:
            DB = sqlite3.connect(p, check_same_thread=False)
            DB.executescript(SCHEMA)
            DB.execute("INSERT OR IGNORE INTO chats(id,type,title,owner,created) VALUES(1,'public','گپ عمومی',0,?)", (time.time(),))
            DB.commit()
            try:
                DB.execute("ALTER TABLE payreq ADD COLUMN paid INTEGER")   # databases made by older versions
                DB.commit()
            except sqlite3.OperationalError:
                pass
            for t_, col_ in (("messages", "reply INTEGER DEFAULT 0"), ("messages", "kind TEXT DEFAULT ''"), ("messages", "media TEXT DEFAULT ''"),
                             ("chats", "pin INTEGER DEFAULT 0"), ("chats", "photo TEXT DEFAULT ''"), ("chats", "pv INTEGER DEFAULT 0"),
                             ("users", "cf_name TEXT DEFAULT ''"), ("users", "cf_img TEXT DEFAULT ''"), ("users", "cfv INTEGER DEFAULT 0"),
                             ("users", "cf_ok INTEGER DEFAULT 0"), ("payreq", "item TEXT DEFAULT ''"),
                             ("users", "pw TEXT DEFAULT ''")):
                try:
                    DB.execute("ALTER TABLE %s ADD COLUMN %s" % (t_, col_))
                    DB.commit()
                except sqlite3.OperationalError:
                    pass
            load_prices()
            log("database:", p)
            return p
        except Exception as e:
            log("db failed at", p, e)
    raise SystemExit("پایگاه‌داده ساخته نشد")


def q(sql, a=(), one=False):
    with DBL:
        cur = DB.execute(sql, a)
        rows = cur.fetchall()
        DB.commit()
        cols = [d[0] for d in cur.description] if cur.description else []
    rows = [dict(zip(cols, r)) for r in rows]
    return (rows[0] if rows else None) if one else rows


def ex(sql, a=()):
    with DBL:
        try:
            cur = DB.execute(sql, a)
            DB.commit()
            return cur.lastrowid
        except Exception:
            DB.rollback()
            raise


def to_int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def get_user(uid):
    return q("SELECT * FROM users WHERE id=?", (uid,), one=True)


def pub(u):
    cf = None
    if u.get("cf_ok") and u.get("cf_img"):
        cf = {"name": u["cf_name"], "img": "/api/cf/%d?v=%d" % (u["id"], u["cfv"])}
    return {"id": u["id"], "name": u["name"], "username": u["username"], "bio": u["bio"],
            "img": "/api/photo/%d?v=%d" % (u["id"], u["pv"]) if u["photo"] else "",
            "sel": json.loads(u["sel"] or "{}"), "creator": bool(u["creator"]),
            "admin": bool(u["admin"] or u["creator"]), "seen": u["seen"], "cf": cf}


def mine(u):
    if u["creator"] and u["coins"] != CREATOR_COINS:
        ex("UPDATE users SET coins=? WHERE id=?", (CREATOR_COINS, u["id"]))
        u = get_user(u["id"])
    d = pub(u)
    i = u["id"]
    d.update(phone=u["phone"], coins=u["coins"], icode=get_icode(i),
             owned={r["item"]: True for r in q("SELECT item FROM owned WHERE uid=?", (i,))},
             used_code=bool(q("SELECT 1 FROM invites WHERE invitee=?", (i,), one=True)),
             invited=q("SELECT COUNT(*) n FROM invites WHERE inviter=? AND paid=1", (i,), one=True)["n"],
             pending=q("SELECT COUNT(*) n FROM invites WHERE inviter=? AND paid=0", (i,), one=True)["n"])
    d["prices"] = prices_obj()
    return d


def blocked(a, b):
    return bool(q("SELECT 1 FROM blocks WHERE uid=? AND bid=?", (a, b), one=True))


def make_user(phone, name, uname, exact=False):
    creator = 1 if phone == norm_phone(os.getenv("CREATOR_PHONE")) else 0
    if exact:       # username already validated by the caller (chosen by the user at registration)
        un = uname
    else:
        base = re.sub(r"[^a-z0-9_]", "", (uname or "").lstrip("@").lower())
        if not UNAME.fullmatch(base) or (RES.search(base) and not creator):
            base = "user"
        un = base
        while q("SELECT 1 FROM users WHERE username=?", (un,), one=True) or q("SELECT 1 FROM chats WHERE username=?", (un,), one=True):
            un = "%s%d" % (base[:24], secrets.randbelow(100000))
    nm = (name or "").strip()
    nm = nm[:24] if nm and nm != "—" and (creator or not RES.search(nm)) else "کاربر"
    now = time.time()
    uid = ex("INSERT INTO users(phone,username,name,created,seen,creator) VALUES(?,?,?,?,?,?)", (phone, un, nm, now, now, creator))
    ex("INSERT OR IGNORE INTO members(chat,uid,role) VALUES(1,?,'member')", (uid,))
    cid = ex("INSERT INTO chats(type,title,owner,created) VALUES('saved','پیام‌های ذخیره‌شده',?,?)", (uid, now))
    ex("INSERT INTO members(chat,uid,role) VALUES(?,?,'owner')", (cid, uid))
    return uid


def new_session(uid):
    t = secrets.token_hex(24)
    ex("INSERT INTO sessions VALUES(?,?,?)", (t, uid, time.time()))
    return t


# ---- passwords (PBKDF2-SHA256 from the standard library; the plain password is never stored) ----
PW_ITER = 200000
FAILS = {}      # "u:<username>" / "i:<ip>" -> timestamps of failed logins


def pw_hash(pw):
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, PW_ITER)
    return "pbkdf2$%d$%s$%s" % (PW_ITER, salt.hex(), h.hex())


def pw_check(pw, stored):
    try:
        kind, it, salt, h = stored.split("$")
        if kind != "pbkdf2":
            return False
        d = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(d.hex(), h)
    except Exception:
        return False


DUMMY_PW = pw_hash("dummy-password-for-constant-time")


def fail_count(key):
    now = time.time()
    FAILS[key] = [x for x in FAILS.get(key, []) if now - x < 600]
    return len(FAILS[key])


def fail_add(key):
    if len(FAILS) > 20000:
        now = time.time()
        for k in [k for k, v in FAILS.items() if not v or now - v[-1] > 600]:
            FAILS.pop(k, None)
    FAILS.setdefault(key, []).append(time.time())


def check_username(un, creator=False, own=None):
    if not UNAME.fullmatch(un):
        return "نام کاربری باید ۴ تا ۳۲ حرف انگلیسی کوچک، عدد یا _ باشد"
    if RES.search(un) and not creator:
        return "این نام کاربری مجاز نیست"
    r = q("SELECT id FROM users WHERE username=?", (un,), one=True)
    if (r and r["id"] != own) or q("SELECT 1 FROM chats WHERE username=?", (un,), one=True):
        return "این نام کاربری قبلاً گرفته شده است"
    return None


def check_password(pw, un):
    if not isinstance(pw, str) or len(pw) < 8:
        return "رمز عبور باید حداقل ۸ نویسه باشد"
    if len(pw) > 128:
        return "رمز عبور خیلی طولانی است"
    if pw.lower() == un:
        return "رمز عبور نباید با نام کاربری یکی باشد"
    return None


def auth(h):
    t = h.headers.get("X-Token", "")
    if not re.fullmatch(r"[0-9a-f]{48}", t):
        return None
    r = q("SELECT uid FROM sessions WHERE token=?", (t,), one=True)
    if not r or q("SELECT 1 FROM badlist WHERE uid=? AND ban=1", (r["uid"],), one=True):
        return None
    if time.time() - LAST_SEEN.get(r["uid"], 0) > 60:
        LAST_SEEN[r["uid"]] = time.time()
        ex("UPDATE users SET seen=? WHERE id=?", (time.time(), r["uid"]))
    return r["uid"]


# ---------------- API ----------------
def tehran_day():
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 3.5 * 3600))


def get_icode(uid):
    for _ in range(30):
        r = q("SELECT code FROM icodes WHERE uid=?", (uid,), one=True)
        if r:
            return r["code"]
        try:
            code = str(secrets.randbelow(90000000) + 10000000)
            ex("INSERT INTO icodes VALUES(?,?)", (code, uid))
        except sqlite3.IntegrityError:
            continue
    return ""


def coin_tx(uid, delta, reason):
    """Atomic balance change; refuses to go below zero."""
    with DBL:
        cur = DB.execute("UPDATE users SET coins=coins+? WHERE id=? AND coins+?>=0", (delta, uid, delta))
        if cur.rowcount != 1:
            DB.rollback()
            return False
        DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (uid, delta, reason, time.time()))
        DB.commit()
        return True


def settle_all():
    """Pay invite rewards whose conditions are now met."""
    now = time.time()
    for r in q("SELECT * FROM invites WHERE paid=0"):
        inv = get_user(r["invitee"])
        if not inv or now - inv["created"] < INVITE_MIN_AGE:
            continue
        if q("SELECT 1 FROM badlist WHERE ban=1 AND uid IN (?,?)", (r["invitee"], r["inviter"]), one=True):
            continue
        n = q("SELECT COUNT(*) n FROM messages m JOIN chats c ON c.id=m.chat WHERE m.uid=? AND c.type<>'saved'",
              (r["invitee"],), one=True)["n"]
        if n < INVITE_MIN_MSGS:
            continue
        with DBL:
            tot = DB.execute("SELECT COUNT(*) FROM invites WHERE inviter=? AND paid=1", (r["inviter"],)).fetchone()[0]
            day = DB.execute("SELECT COUNT(*) FROM invites WHERE inviter=? AND paid=1 AND paid_ts>?", (r["inviter"], now - 86400)).fetchone()[0]
            if tot >= INVITER_TOTAL_CAP or day >= INVITER_DAILY_CAP:
                continue
            if DB.execute("UPDATE invites SET paid=1, paid_ts=? WHERE invitee=? AND paid=0", (now, r["invitee"])).rowcount == 1:
                DB.execute("UPDATE users SET coins=coins+? WHERE id=?", (INVITE_REWARD, r["inviter"]))
                DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)",
                           (r["inviter"], INVITE_REWARD, "invite:%d" % r["invitee"], now))
            DB.commit()


def settle_loop():
    while True:
        time.sleep(300)
        try:
            settle_all()
        except Exception as e:
            log("settle error:", repr(e))


def a_buy(uid, a):
    item = str(a.get("item"))
    if item not in PRICE:
        return 400, {"error": "آیتم نامعتبر"}
    u = get_user(uid)
    if u["creator"]:
        return 200, mine(u)
    with DBL:
        if DB.execute("SELECT 1 FROM owned WHERE uid=? AND item=?", (uid, item)).fetchone():
            return 400, {"error": "قبلاً خریداری شده است"}
        if DB.execute("UPDATE users SET coins=coins-? WHERE id=? AND coins>=?", (PRICE[item], uid, PRICE[item])).rowcount != 1:
            DB.rollback()
            return 400, {"error": "سکه کافی نیست"}
        DB.execute("INSERT INTO owned VALUES(?,?)", (uid, item))
        DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (uid, -PRICE[item], "buy:" + item, time.time()))
        if item == "admin":
            DB.execute("UPDATE users SET admin=1 WHERE id=?", (uid,))
        DB.commit()
    return 200, mine(get_user(uid))


def a_daily(uid, a):
    if get_user(uid)["creator"]:
        return 200, mine(get_user(uid))
    day = tehran_day()
    with DBL:
        r = DB.execute("SELECT day FROM daily WHERE uid=?", (uid,)).fetchone()
        if r and r[0] == day:
            return 400, {"error": "امروز سکه‌ات را گرفته‌ای؛ فردا دوباره بیا"}
        DB.execute("INSERT OR REPLACE INTO daily VALUES(?,?)", (uid, day))
        DB.execute("UPDATE users SET coins=coins+? WHERE id=?", (DAILY_COINS, uid))
        DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (uid, DAILY_COINS, "daily:" + day, time.time()))
        DB.commit()
    return 200, mine(get_user(uid))


def a_invite_use(uid, a):
    now = time.time()
    tries = [x for x in CODE_TRIES.get(uid, []) if now - x < 3600]
    CODE_TRIES[uid] = tries
    if len(tries) >= 5:
        return 429, {"error": "تلاش اشتباه زیاد بود؛ یک ساعت بعد دوباره امتحان کن"}
    code = str(a.get("code", "")).strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    u = get_user(uid)
    if q("SELECT 1 FROM invites WHERE invitee=?", (uid,), one=True):
        return 400, {"error": "قبلاً کد دعوت وارد کرده‌اید"}
    if now - u["created"] > INVITE_WINDOW:
        return 400, {"error": "مهلت وارد کردن کد دعوت (۳ روز اول) تمام شده است"}
    r = q("SELECT uid FROM icodes WHERE code=?", (code,), one=True) if re.fullmatch(r"\d{8}", code) else None
    if not r:
        tries.append(now)
        return 404, {"error": "کد دعوت نامعتبر است"}
    inviter = r["uid"]
    if inviter == uid:
        return 400, {"error": "کد خودتان را نمی‌توانید وارد کنید"}
    if q("SELECT 1 FROM invites WHERE invitee=? AND inviter=?", (inviter, uid), one=True):
        return 400, {"error": "این کد قابل استفاده نیست"}
    ex("INSERT INTO invites(invitee,inviter,ts) VALUES(?,?,?)", (uid, inviter, now))
    d = mine(get_user(uid))
    d["msg"] = "ثبت شد. بعد از فعال‌شدن شما، پاداش به دعوت‌کننده می‌رسد."
    return 200, d


def a_grant(uid, a):
    if not is_owner(uid):
        return 403, {"error": "دسترسی ندارید"}
    u = q("SELECT id FROM users WHERE username=?", (str(a.get("username", "")).strip().lstrip("@").lower(),), one=True)
    amt = to_int(a.get("amount"))
    if not u or not amt or not -100000 <= amt <= 100000:
        return 400, {"error": "کاربر یا مقدار نامعتبر"}
    if not coin_tx(u["id"], amt, "gift"):
        return 400, {"error": "موجودی کاربر کافی نیست"}
    return 200, {"ok": True}


def a_me(uid, a):
    settle_all()
    return 200, mine(get_user(uid))


def a_profile(uid, a):
    u = get_user(uid)
    sets, vals = [], []
    if "name" in a:
        n = str(a["name"]).strip()
        if not 1 <= len(n) <= 24:
            return 400, {"error": "نام باید ۱ تا ۲۴ حرف باشد"}
        if RES.search(n) and not u["creator"]:
            return 400, {"error": "این نام رزرو شده است"}
        sets.append("name=?"); vals.append(n)
    if "username" in a:
        un = str(a["username"]).strip().lower()
        if not UNAME.fullmatch(un):
            return 400, {"error": "نام‌کاربری: ۴ تا ۳۲ حرف انگلیسی، عدد یا _"}
        if RES.search(un) and not u["creator"]:
            return 400, {"error": "این نام رزرو شده است"}
        if q("SELECT 1 FROM users WHERE username=? AND id<>?", (un, uid), one=True) or q("SELECT 1 FROM chats WHERE username=?", (un,), one=True):
            return 400, {"error": "این نام‌کاربری گرفته شده است"}
        sets.append("username=?"); vals.append(un)
    if "bio" in a:
        b = str(a["bio"]).strip()
        if len(b) > 70:
            return 400, {"error": "بیو حداکثر ۷۰ حرف"}
        sets.append("bio=?"); vals.append(b)
    if "photo" in a:
        p = a["photo"]
        if p == "":
            sets.append("photo=''"); sets.append("pv=pv+1")
        elif isinstance(p, str) and p.startswith("data:image/jpeg;base64,") and len(p) <= 90000:
            sets.append("photo=?"); vals.append(p); sets.append("pv=pv+1")
        else:
            return 400, {"error": "عکس نامعتبر یا بزرگ است"}
    if "sel" in a:
        s = a["sel"]
        if not isinstance(s, dict):
            return 400, {"error": "نامعتبر"}
        clean = {}
        for k in ("shape", "color", "frame", "status", "font"):
            v = s.get(k)
            if not isinstance(v, str) or v not in SEL_IDS[k] + (["custom", "crown"] if k == "frame" else []):
                continue
            if v != SEL_IDS[k][0] and not u["creator"] and k != "font":
                if v == "crown":
                    return 403, {"error": "این آیتم مخصوص سازنده است"}
                if not q("SELECT 1 FROM owned WHERE uid=? AND item=?", (uid, "custom" if v == "custom" else k), one=True):
                    return 403, {"error": "این آیتم را نخریده‌اید"}
            clean[k] = v
        sets.append("sel=?"); vals.append(json.dumps(clean))
    if "cf" in a:
        cf = a["cf"]
        if not isinstance(cf, dict):
            return 400, {"error": "نامعتبر"}
        if not (u["creator"] or q("SELECT 1 FROM owned WHERE uid=? AND item='custom'", (uid,), one=True)):
            return 403, {"error": "قاب اختصاصی را نخریده‌اید"}
        n = str(cf.get("name", "")).strip()[:20]
        if not n or (RES.search(n) and not u["creator"]):
            return 400, {"error": "نام قاب نامعتبر یا رزرو شده است"}
        im = cf.get("img")
        if isinstance(im, str) and im.startswith("data:image/jpeg;base64,") and len(im) <= 90000:
            sets.append("cf_img=?"); vals.append(im); sets.append("cfv=cfv+1")
        elif not (isinstance(im, str) and im.startswith("/api/cf/") and u["cf_img"]):
            return 400, {"error": "تصویر قاب لازم است"}
        sets.append("cf_name=?"); vals.append(n); sets.append("cf_ok=1")
    if sets:
        ex("UPDATE users SET " + ",".join(sets) + " WHERE id=?", vals + [uid])
    return 200, mine(get_user(uid))


def like_pat(s):
    return "%" + s.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def a_search(uid, a):
    s = str(a.get("q", "")).strip().lstrip("@")
    if len(s) < 2:
        return 200, {"users": [], "chats": []}
    p = like_pat(s)
    us = q("SELECT * FROM users WHERE id<>? AND (lower(username) LIKE ? ESCAPE '\\' OR lower(name) LIKE ? ESCAPE '\\') "
           "AND id NOT IN (SELECT uid FROM blocks WHERE bid=?) LIMIT 20", (uid, p, p, uid))
    cs = q("SELECT id,type,title,username FROM chats WHERE type IN ('group','channel') AND username IS NOT NULL "
           "AND (lower(username) LIKE ? ESCAPE '\\' OR lower(title) LIKE ? ESCAPE '\\') LIMIT 20", (p, p))
    mem = {r["chat"] for r in q("SELECT chat FROM members WHERE uid=?", (uid,))}
    for c in cs:
        c["member"] = c["id"] in mem
    return 200, {"users": [pub(u) for u in us], "chats": cs}


def a_user(uid, a):
    t = to_int(a.get("id"))
    u = get_user(t) if t else None
    if not u or blocked(t, uid):
        return 404, {"error": "کاربر پیدا نشد"}
    d = pub(u)
    d["contact"] = bool(q("SELECT 1 FROM contacts WHERE uid=? AND cid=?", (uid, t), one=True))
    d["blocked"] = blocked(uid, t)
    if is_owner(uid):
        d["bad"] = bool(q("SELECT 1 FROM badlist WHERE uid=?", (t,), one=True))
        d["banned"] = bool(q("SELECT 1 FROM badlist WHERE uid=? AND ban=1", (t,), one=True))
        d["owned"] = {r["item"]: True for r in q("SELECT item FROM owned WHERE uid=?", (t,))}
    return 200, d


def a_contact(uid, a):
    t = to_int(a.get("id"))
    if not t or t == uid or not get_user(t):
        return 404, {"error": "کاربر پیدا نشد"}
    if a.get("add"):
        ex("INSERT OR IGNORE INTO contacts VALUES(?,?)", (uid, t))
    else:
        ex("DELETE FROM contacts WHERE uid=? AND cid=?", (uid, t))
    return 200, {"ok": True}


def a_contacts(uid, a):
    return 200, [pub(u) for u in q("SELECT u.* FROM users u JOIN contacts c ON c.cid=u.id WHERE c.uid=? ORDER BY u.name", (uid,))]


def a_block(uid, a):
    t = to_int(a.get("id"))
    if not t or t == uid or not get_user(t):
        return 404, {"error": "کاربر پیدا نشد"}
    if a.get("block"):
        ex("INSERT OR IGNORE INTO blocks VALUES(?,?)", (uid, t))
    else:
        ex("DELETE FROM blocks WHERE uid=? AND bid=?", (uid, t))
    return 200, {"ok": True}


def msg_preview(r):
    k = r.get("kind") or ""
    return "📷 عکس" if k == "img" else "🎤 پیام صوتی" if k == "voice" else "🪙 انتقال سکه" if k == "coin" else (r["text"] or "")[:60]


def can_pin(uid, c, role):
    if c["type"] in ("private", "saved"):
        return True
    if c["id"] == 1:
        u = get_user(uid)
        return bool(u["creator"] or u["admin"])
    return role in ("owner", "admin")


def a_chats(uid, a):
    out = []
    for c in q("SELECT c.id,c.type,c.title,c.username,c.owner,c.created,c.pv,(c.photo<>'') AS hasph, m.role FROM chats c JOIN members m ON m.chat=c.id WHERE m.uid=?", (uid,)):
        last = q("SELECT text,ts,kind FROM messages WHERE chat=? ORDER BY id DESC LIMIT 1", (c["id"],), one=True)
        rd = q("SELECT last FROM reads WHERE chat=? AND uid=?", (c["id"], uid), one=True)
        unread = q("SELECT COUNT(*) n FROM messages WHERE chat=? AND id>? AND uid<>?", (c["id"], rd["last"] if rd else 0, uid), one=True)["n"]
        title, img, peer, adm = c["title"], "", None, False
        if c["type"] == "private":
            o = q("SELECT u.* FROM users u JOIN members m ON m.uid=u.id WHERE m.chat=? AND u.id<>?", (c["id"], uid), one=True)
            if o:
                title, peer, img = o["name"], o["id"], pub(o)["img"]
                adm = pub(o)["admin"] and not o["creator"]
        elif c["hasph"]:
            img = "/api/chatphoto/%d?v=%d" % (c["id"], c["pv"])
        out.append({"id": c["id"], "type": c["type"], "title": title, "img": img, "peer": peer, "role": c["role"], "adm": adm,
                    "username": c["username"], "last": msg_preview(last) if last else "",
                    "ts": last["ts"] if last else c["created"], "unread": unread})
    out.sort(key=lambda x: (x["id"] != 1, -x["ts"]))
    return 200, out


def a_private(uid, a):
    t = to_int(a.get("id"))
    if not t or t == uid or not get_user(t):
        return 404, {"error": "کاربر پیدا نشد"}
    if blocked(t, uid) or blocked(uid, t):
        return 403, {"error": "امکان گفتگو نیست (بلاک)"}
    r = q("SELECT c.id FROM chats c JOIN members a ON a.chat=c.id AND a.uid=? JOIN members b ON b.chat=c.id AND b.uid=? "
          "WHERE c.type='private'", (uid, t), one=True)
    if r:
        return 200, {"id": r["id"]}
    cid = ex("INSERT INTO chats(type,title,owner,created) VALUES('private','',?,?)", (uid, time.time()))
    ex("INSERT INTO members VALUES(?,?,'member')", (cid, uid))
    ex("INSERT INTO members VALUES(?,?,'member')", (cid, t))
    return 200, {"id": cid}


def a_create(uid, a):
    typ, title = a.get("type"), str(a.get("title", "")).strip()
    if typ not in ("group", "channel") or not 1 <= len(title) <= 50:
        return 400, {"error": "عنوان ۱ تا ۵۰ حرف لازم است"}
    un = str(a.get("username") or "").strip().lower() or None
    if un:
        if not UNAME.fullmatch(un):
            return 400, {"error": "نام‌کاربری: ۴ تا ۳۲ حرف انگلیسی، عدد یا _"}
        if RES.search(un) and not get_user(uid)["creator"]:
            return 400, {"error": "این نام رزرو شده است"}
        if q("SELECT 1 FROM chats WHERE username=?", (un,), one=True) or q("SELECT 1 FROM users WHERE username=?", (un,), one=True):
            return 400, {"error": "این نام‌کاربری گرفته شده است"}
    if q("SELECT COUNT(*) n FROM chats WHERE owner=? AND type IN ('group','channel')", (uid,), one=True)["n"] >= 20:
        return 400, {"error": "حداکثر ۲۰ گروه/کانال"}
    cid = ex("INSERT INTO chats(type,title,username,owner,created) VALUES(?,?,?,?,?)", (typ, title, un, uid, time.time()))
    ex("INSERT INTO members VALUES(?,?,'owner')", (cid, uid))
    return 200, {"id": cid}


def a_join(uid, a):
    c = q("SELECT * FROM chats WHERE id=?", (to_int(a.get("id")),), one=True)
    if not c or c["type"] not in ("group", "channel") or not c["username"]:
        return 404, {"error": "پیدا نشد"}
    ex("INSERT OR IGNORE INTO members VALUES(?,?,'member')", (c["id"], uid))
    return 200, {"ok": True}


def a_leave(uid, a):
    cid = to_int(a.get("id"))
    m = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, uid), one=True)
    if not m or cid == 1:
        return 400, {"error": "ممکن نیست"}
    if m["role"] == "owner":
        return 400, {"error": "مالک نمی‌تواند خارج شود"}
    ex("DELETE FROM members WHERE chat=? AND uid=?", (cid, uid))
    return 200, {"ok": True}


def a_add(uid, a):
    cid, t = to_int(a.get("id")), to_int(a.get("uid"))
    c = q("SELECT * FROM chats WHERE id=?", (cid,), one=True)
    m = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, uid), one=True)
    if not c or c["type"] not in ("group", "channel") or not m or m["role"] not in ("owner", "admin"):
        return 403, {"error": "فقط ادمین‌ها می‌توانند عضو اضافه کنند"}
    if not t or not get_user(t) or blocked(t, uid):
        return 404, {"error": "کاربر پیدا نشد"}
    ex("INSERT OR IGNORE INTO members VALUES(?,?,'member')", (cid, t))
    return 200, {"ok": True}


def a_messages(uid, a):
    cid, after = to_int(a.get("chat")), to_int(a.get("after")) or 0
    m = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, uid), one=True)
    if not m:
        return 403, {"error": "عضو این چت نیستید"}
    c = q("SELECT id,type,pin FROM chats WHERE id=?", (cid,), one=True)
    cols = "id,chat,uid,text,ts,reply,kind"
    if after:
        rows = q("SELECT %s FROM messages WHERE chat=? AND id>? ORDER BY id LIMIT 100" % cols, (cid, after))
    else:
        rows = q("SELECT %s FROM messages WHERE chat=? ORDER BY id DESC LIMIT 50" % cols, (cid,))[::-1]
    cache, rcache, out = {}, {}, []
    for r in rows:
        if r["uid"] not in cache:
            cache[r["uid"]] = pub(get_user(r["uid"]))
        p = cache[r["uid"]]
        rp = None
        if r["reply"]:
            if r["reply"] not in rcache:
                x = q("SELECT id,uid,text,kind FROM messages WHERE id=? AND chat=?", (r["reply"], cid), one=True)
                if x:
                    if x["uid"] not in cache:
                        cache[x["uid"]] = pub(get_user(x["uid"]))
                    rcache[r["reply"]] = {"id": x["id"], "name": cache[x["uid"]]["name"], "t": msg_preview(x)}
                else:
                    rcache[r["reply"]] = None
            rp = rcache[r["reply"]]
        out.append({"id": r["id"], "uid": r["uid"], "t": r["text"], "k": r["kind"] or "", "rp": rp, "ts": r["ts"] * 1000,
                    "s": {"name": p["name"], "user": p["username"], "img": p["img"], "sel": p["sel"], "cf": p["cf"],
                          "creator": p["creator"], "admin": p["admin"]}})
    if rows:
        ex("INSERT OR REPLACE INTO reads VALUES(?,?,?)", (cid, uid, rows[-1]["id"]))
    pin = None
    if c and c["pin"]:
        x = q("SELECT id,text,kind FROM messages WHERE id=? AND chat=?", (c["pin"], cid), one=True)
        if x:
            pin = {"id": x["id"], "t": msg_preview(x)}
    return 200, {"msgs": out, "role": m["role"], "pin": pin, "can_pin": can_pin(uid, c, m["role"])}


def a_pin(uid, a):
    cid, mid = to_int(a.get("chat")), to_int(a.get("id")) or 0
    c = q("SELECT id,type FROM chats WHERE id=?", (cid,), one=True)
    m = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, uid), one=True)
    if not c or not m:
        return 403, {"error": "عضو این چت نیستید"}
    if not can_pin(uid, c, m["role"]):
        return 403, {"error": "فقط ادمین‌ها می‌توانند پیام را سنجاق کنند"}
    r = None
    if mid:
        r = q("SELECT id,text,kind FROM messages WHERE id=? AND chat=?", (mid, cid), one=True)
        if not r:
            return 404, {"error": "پیام پیدا نشد"}
    ex("UPDATE chats SET pin=? WHERE id=?", (mid if r else 0, cid))
    return 200, {"pin": {"id": r["id"], "t": msg_preview(r)} if r else None}


def a_send(uid, a):
    cid, text = to_int(a.get("chat")), str(a.get("text", "")).strip()
    media, kind = a.get("media") or "", ""
    if media:
        if isinstance(media, str) and media.startswith("data:image/jpeg;base64,") and len(media) <= 450000:
            kind = "img"
        elif isinstance(media, str) and re.match(r"data:audio/(webm|ogg|mp4|mpeg|aac|x-m4a|wav)[;\w=.,/\-]*;base64,", media) and len(media) <= 650000:
            kind = "voice"
        else:
            return 400, {"error": "فایل نامعتبر یا بزرگ است"}
        text = ""
    elif not text or len(text) > 4000:
        return 400, {"error": "پیام خالی یا بیش از ۴۰۰۰ حرف"}
    c = q("SELECT id,type FROM chats WHERE id=?", (cid,), one=True)
    m = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, uid), one=True)
    if not c or not m:
        return 403, {"error": "عضو این چت نیستید"}
    if c["type"] == "channel" and m["role"] not in ("owner", "admin"):
        return 403, {"error": "فقط ادمین‌ها در کانال پست می‌گذارند"}
    if c["type"] == "private":
        o = q("SELECT uid FROM members WHERE chat=? AND uid<>?", (cid, uid), one=True)
        if o and (blocked(o["uid"], uid) or blocked(uid, o["uid"])):
            return 403, {"error": "ارسال ممکن نیست (بلاک)"}
    if time.time() - LAST_SEND.get(uid, 0) < 0.7:
        return 429, {"error": "آهسته‌تر"}
    LAST_SEND[uid] = time.time()
    rp = to_int(a.get("reply")) or 0
    if rp and not q("SELECT 1 FROM messages WHERE id=? AND chat=?", (rp, cid), one=True):
        rp = 0
    mid = ex("INSERT INTO messages(chat,uid,text,ts,reply,kind,media) VALUES(?,?,?,?,?,?,?)", (cid, uid, text, time.time(), rp, kind, media))
    ex("INSERT OR REPLACE INTO reads VALUES(?,?,?)", (cid, uid, mid))
    return 200, {"id": mid}


def a_transfer(uid, a):
    t, amt = to_int(a.get("id")), to_int(a.get("amount"))
    to = get_user(t) if t else None
    if not to or t == uid:
        return 404, {"error": "کاربر پیدا نشد"}
    if not amt or not 1 <= amt <= 100000:
        return 400, {"error": "تعداد سکه نامعتبر است"}
    if blocked(t, uid) or blocked(uid, t):
        return 403, {"error": "انتقال ممکن نیست (بلاک)"}
    if q("SELECT 1 FROM badlist WHERE uid=? AND ban=1", (t,), one=True):
        return 400, {"error": "این کاربر مسدود است"}
    if time.time() - LAST_SEND.get(uid, 0) < 0.7:
        return 429, {"error": "آهسته‌تر"}
    LAST_SEND[uid] = time.time()
    now = time.time()
    with DBL:
        if DB.execute("UPDATE users SET coins=coins-? WHERE id=? AND coins>=?", (amt, uid, amt)).rowcount != 1:
            DB.rollback()
            return 400, {"error": "سکه کافی نیست"}
        DB.execute("UPDATE users SET coins=coins+? WHERE id=?", (amt, t))
        DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (uid, -amt, "send:%d" % t, now))
        DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (t, amt, "recv:%d" % uid, now))
        DB.execute("INSERT INTO messages(chat,uid,text,ts,kind) VALUES(1,?,?,?,'coin')",
                   (uid, json.dumps({"n": amt, "to": to["name"], "tu": to["username"]}, ensure_ascii=False), now))
        DB.commit()
    return 200, mine(get_user(uid))


def a_info(uid, a):
    cid = to_int(a.get("id"))
    c = q("SELECT id,type,title,username,pv,(photo<>'') AS hasph FROM chats WHERE id=?", (cid,), one=True)
    m = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, uid), one=True)
    if not c or not m or c["type"] not in ("group", "channel", "public"):
        return 403, {"error": "دسترسی ندارید"}
    mem = q("SELECT u.id,u.name,u.username,u.bio,(u.photo<>'') AS photo,u.pv,u.sel,u.creator,u.admin,u.seen,(u.cf_img<>'') AS cf_img,u.cf_name,u.cfv,u.cf_ok,m.role "
            "FROM users u JOIN members m ON m.uid=u.id WHERE m.chat=? "
            "ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, u.name LIMIT 300", (cid,))
    total = q("SELECT COUNT(*) n FROM members WHERE chat=?", (cid,), one=True)["n"]
    can_edit = bool(get_user(uid)["creator"]) if cid == 1 else m["role"] in ("owner", "admin")
    return 200, {"id": cid, "type": c["type"], "title": c["title"], "username": c["username"], "role": m["role"], "can_edit": can_edit,
                 "img": "/api/chatphoto/%d?v=%d" % (cid, c["pv"]) if c["hasph"] else "", "total": total,
                 "members": [dict(pub(x), role=x["role"]) for x in mem]}


def a_chat_edit(uid, a):
    cid = to_int(a.get("id"))
    c = q("SELECT id,type FROM chats WHERE id=?", (cid,), one=True)
    m = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, uid), one=True)
    if not c or not m or c["type"] not in ("group", "channel", "public"):
        return 403, {"error": "دسترسی ندارید"}
    ok = bool(get_user(uid)["creator"]) if cid == 1 else m["role"] in ("owner", "admin")
    if not ok:
        return 403, {"error": "فقط ادمین‌ها می‌توانند ویرایش کنند"}
    sets, vals = [], []
    if "title" in a:
        t = str(a["title"]).strip()
        if not 1 <= len(t) <= 50:
            return 400, {"error": "عنوان ۱ تا ۵۰ حرف لازم است"}
        sets.append("title=?"); vals.append(t)
    if "username" in a and c["type"] != "public":
        un = str(a["username"] or "").strip().lstrip("@").lower() or None
        if un:
            if not UNAME.fullmatch(un):
                return 400, {"error": "نام‌کاربری: ۴ تا ۳۲ حرف انگلیسی، عدد یا _"}
            if RES.search(un) and not get_user(uid)["creator"]:
                return 400, {"error": "این نام رزرو شده است"}
            if q("SELECT 1 FROM chats WHERE username=? AND id<>?", (un, cid), one=True) or q("SELECT 1 FROM users WHERE username=?", (un,), one=True):
                return 400, {"error": "این نام‌کاربری گرفته شده است"}
        sets.append("username=?"); vals.append(un)
    if "photo" in a:
        p = a["photo"]
        if p == "":
            sets.append("photo=''"); sets.append("pv=pv+1")
        elif isinstance(p, str) and p.startswith("data:image/jpeg;base64,") and len(p) <= 90000:
            sets.append("photo=?"); vals.append(p); sets.append("pv=pv+1")
        else:
            return 400, {"error": "عکس نامعتبر یا بزرگ است"}
    if sets:
        ex("UPDATE chats SET " + ",".join(sets) + " WHERE id=?", vals + [cid])
    return 200, {"ok": True}


def a_kick(uid, a):
    cid, t = to_int(a.get("id")), to_int(a.get("uid"))
    c = q("SELECT id,type FROM chats WHERE id=?", (cid,), one=True)
    m = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, uid), one=True)
    tm = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, t), one=True)
    if not c or cid == 1 or c["type"] not in ("group", "channel") or not m or not tm or t == uid:
        return 400, {"error": "ممکن نیست"}
    if m["role"] not in ("owner", "admin") or tm["role"] == "owner" or (tm["role"] == "admin" and m["role"] != "owner"):
        return 403, {"error": "دسترسی ندارید"}
    ex("DELETE FROM members WHERE chat=? AND uid=?", (cid, t))
    return 200, {"ok": True}


def a_role(uid, a):
    cid, t = to_int(a.get("id")), to_int(a.get("uid"))
    c = q("SELECT id,type FROM chats WHERE id=?", (cid,), one=True)
    m = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, uid), one=True)
    tm = q("SELECT role FROM members WHERE chat=? AND uid=?", (cid, t), one=True)
    if not c or cid == 1 or c["type"] not in ("group", "channel") or not m or m["role"] != "owner" or not tm or tm["role"] == "owner":
        return 403, {"error": "فقط مالک می‌تواند ادمین تعیین کند"}
    ex("UPDATE members SET role=? WHERE chat=? AND uid=?", ("admin" if a.get("admin") else "member", cid, t))
    return 200, {"ok": True}


# a_send is defined below


def is_owner(uid):
    return bool(get_user(uid)["creator"])


def banned_phone(phone):
    return bool(q("SELECT 1 FROM badlist b JOIN users u ON u.id=b.uid WHERE u.phone=? AND b.ban=1", (phone,), one=True))


def a_bad(uid, a):
    if is_owner(uid):
        return 200, q("SELECT b.uid,b.note,b.ban,b.ts,u.name,u.username,u.phone FROM badlist b JOIN users u ON u.id=b.uid ORDER BY b.ts DESC")
    # everyone else: the note only - no name, no username, no phone
    return 200, q("SELECT note, ts FROM badlist ORDER BY ts DESC")


def a_bad_set(uid, a):
    if not is_owner(uid):
        return 403, {"error": "دسترسی ندارید"}
    t = to_int(a.get("id"))
    if not t:
        u = q("SELECT id FROM users WHERE username=?", (str(a.get("username", "")).strip().lstrip("@").lower(),), one=True)
        t = u["id"] if u else None
    if not t or t == uid or not get_user(t):
        return 404, {"error": "کاربر پیدا نشد"}
    old = q("SELECT * FROM badlist WHERE uid=?", (t,), one=True) or {"note": "", "ban": 0}
    note = str(a["note"])[:200] if "note" in a else old["note"]
    ban = (1 if a["ban"] else 0) if "ban" in a else old["ban"]
    ex("INSERT OR REPLACE INTO badlist(uid,note,ban,ts) VALUES(?,?,?,?)", (t, note, ban, time.time()))
    if ban:
        ex("DELETE FROM sessions WHERE uid=?", (t,))
    return 200, {"ok": True}


def a_bad_del(uid, a):
    if not is_owner(uid):
        return 403, {"error": "دسترسی ندارید"}
    ex("DELETE FROM badlist WHERE uid=?", (to_int(a.get("id")),))
    return 200, {"ok": True}


PACKS = [(500, 20000), (1000, 30000), (5000, 120000), (10000, 200000), (20000, 340000)]   # (coins, toman)


# ---- prices: the owner can change them; the server keeps the values (the browser never decides a price) ----
def prices_obj():
    return {"coin": dict(PRICE), "toman": dict(ITEM_TOMAN), "packs": {str(c): t for c, t in PACKS}}


def clean_prices(a):
    """Validate a (partial) price update -> (clean dict, None) or (None, error)."""
    out = {"coin": {}, "toman": {}, "packs": {}}
    spec = (("coin", PRICE, 1, 10_000_000), ("toman", ITEM_TOMAN, 1000, 1_000_000_000),
            ("packs", {str(c): t for c, t in PACKS}, 1000, 1_000_000_000))
    for name, known, lo, hi in spec:
        src = a.get(name) or {}
        if not isinstance(src, dict):
            return None, "اطلاعات قیمت نامعتبر است"
        for k, v in src.items():
            n = v if isinstance(v, int) and not isinstance(v, bool) else None
            if k not in known or n is None or not lo <= n <= hi:
                return None, "قیمت نامعتبر است (%s)" % k
            out[name][k] = n
    return out, None


def apply_prices(p):
    PRICE.update(p["coin"])
    ITEM_TOMAN.update(p["toman"])
    PACKS[:] = [(c, p["packs"].get(str(c), t)) for c, t in PACKS]


def load_prices():
    try:
        r = DB.execute("SELECT v FROM settings WHERE k='prices'").fetchone()
        if r:
            p, err = clean_prices(json.loads(r[0]))
            if not err:
                apply_prices(p)
    except Exception as e:
        log("could not load prices:", repr(e))


def a_prices_set(uid, a):
    if not is_owner(uid):
        return 403, {"error": "فقط سازنده می‌تواند قیمت‌ها را تغییر دهد"}
    p, err = clean_prices(a)
    if err:
        return 400, {"error": err}
    with DBL:
        apply_prices(p)
        DB.execute("INSERT OR REPLACE INTO settings(k,v) VALUES('prices',?)", (json.dumps(prices_obj()),))
        DB.commit()
    log("prices changed by user", uid)
    return 200, prices_obj()


# ---------------- Cafe Bazaar in-app purchase (replaces manual donation receipts) ----------------
def _der(b, i):
    l = b[i + 1]
    i += 2
    if l & 0x80:
        n = l & 0x7F
        l = int.from_bytes(b[i:i + n], "big")
        i += n
    return i, l


def rsa_pub(b64):
    """(n, e) from a base64 X.509 SubjectPublicKeyInfo (the key shown in the Bazaar developer panel)."""
    b = base64.b64decode(b64)
    i, _ = _der(b, 0)            # SEQUENCE SubjectPublicKeyInfo
    i, l = _der(b, i)            # SEQUENCE AlgorithmIdentifier
    i += l
    i, _ = _der(b, i)            # BIT STRING
    i += 1                       # unused-bits byte
    i, _ = _der(b, i)            # SEQUENCE RSAPublicKey
    i, l = _der(b, i)
    n = int.from_bytes(b[i:i + l], "big")
    i += l
    i, l = _der(b, i)
    return n, int.from_bytes(b[i:i + l], "big")


_SHA1_PREFIX = bytes.fromhex("3021300906052b0e03021a05000414")


def rsa_sha1_verify(key_b64, data, sig_b64):
    """RSASSA-PKCS1-v1_5 / SHA-1 check (what Bazaar signs with). Standard library only."""
    try:
        n, e = rsa_pub(key_b64)
        k = (n.bit_length() + 7) // 8
        sig = base64.b64decode(sig_b64)
        if len(sig) != k:
            return False
        em = pow(int.from_bytes(sig, "big"), e, n).to_bytes(k, "big")
        d = hashlib.sha1(data).digest()
        pad = k - len(_SHA1_PREFIX) - len(d) - 3
        if pad < 8:
            return False
        return hmac.compare_digest(em, b"\x00\x01" + b"\xff" * pad + b"\x00" + _SHA1_PREFIX + d)
    except Exception:
        return False


def bazaar_sku(sku):
    """coins_<n> for a coin pack, item_<name> for a one-time feature; None if unknown."""
    if sku.startswith("coins_") and sku[6:].isdigit() and int(sku[6:]) in dict(PACKS):
        return "coins", int(sku[6:])
    if sku.startswith("item_") and sku[5:] in ITEM_TOMAN:
        return "item", sku[5:]
    return None


def a_bazaar_verify(uid, a):
    key = os.getenv("BAZAAR_RSA_KEY") or ""
    if not key:
        return 503, {"error": "پرداخت بازار روی سرور تنظیم نشده است"}
    raw, sig = str(a.get("originalJson") or ""), str(a.get("signature") or "")
    if not raw or not sig or len(raw) > 4000 or len(sig) > 2000:
        return 400, {"error": "اطلاعات خرید ناقص است"}
    if not rsa_sha1_verify(key, raw.encode("utf-8"), sig):
        return 400, {"error": "امضای خرید معتبر نیست"}
    try:
        d = json.loads(raw)
    except ValueError:
        return 400, {"error": "اطلاعات خرید نامعتبر است"}
    if not isinstance(d, dict):
        return 400, {"error": "اطلاعات خرید نامعتبر است"}
    token, order, sku = str(d.get("purchaseToken") or ""), str(d.get("orderId") or ""), str(d.get("productId") or "")
    if not token or not order or d.get("purchaseState", 0) != 0 or d.get("packageName") != (os.getenv("BAZAAR_PACKAGE") or "com.crm.messenger"):
        return 400, {"error": "خرید معتبر نیست"}
    if str(d.get("developerPayload") or "") != "u%d" % uid:
        return 403, {"error": "این خرید متعلق به حساب دیگری است"}
    what = bazaar_sku(sku)
    if not what:
        return 400, {"error": "محصول نامعتبر است"}
    dup = False
    with DBL:
        try:
            r = DB.execute("SELECT uid FROM bazaar WHERE token=?", (token,)).fetchone()
            if r:
                if r[0] != uid:
                    return 409, {"error": "این خرید قبلاً برای حساب دیگری ثبت شده است"}
                dup = True
            else:
                now = time.time()
                DB.execute("INSERT INTO bazaar VALUES(?,?,?,?,?)", (token, order, uid, sku, now))
                if what[0] == "coins":
                    DB.execute("UPDATE users SET coins=coins+? WHERE id=?", (what[1], uid))
                    DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (uid, what[1], "bazaar:" + order, now))
                else:
                    DB.execute("INSERT OR IGNORE INTO owned VALUES(?,?)", (uid, what[1]))
                    if what[1] == "admin":
                        DB.execute("UPDATE users SET admin=1 WHERE id=?", (uid,))
                    DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (uid, 0, "bazaaritem:%s:%s" % (what[1], order), now))
                DB.commit()
        except Exception as e:
            DB.rollback()
            log("bazaar verify failed:", repr(e))
            return 500, {"error": "ثبت خرید ناموفق بود؛ دوباره تلاش کنید"}
    out = mine(get_user(uid))
    out["dup"] = dup
    return 200, out


def a_pay_list(uid, a):
    if not is_owner(uid):
        return 403, {"error": "دسترسی ندارید"}
    st = "pending" if a.get("status") != "all" else None
    sql = "SELECT p.id,p.coins,p.toman,p.paid,p.ref,p.status,p.ts,p.item,u.name,u.username,u.phone FROM payreq p JOIN users u ON u.id=p.uid"
    rows = q(sql + (" WHERE p.status='pending'" if st else "") + " ORDER BY p.id DESC LIMIT 100")
    return 200, rows


def a_pay_decide(uid, a):
    if not is_owner(uid):
        return 403, {"error": "دسترسی ندارید"}
    rid, ok = to_int(a.get("id")), bool(a.get("ok"))
    with DBL:
        r = DB.execute("SELECT uid,coins,item FROM payreq WHERE id=? AND status='pending'", (rid,)).fetchone()
        if not r:
            DB.rollback()
            return 404, {"error": "درخواست پیدا نشد یا قبلاً بررسی شده است"}
        DB.execute("UPDATE payreq SET status=?, decided=? WHERE id=?", ("ok" if ok else "rej", time.time(), rid))
        if ok and r[2]:
            DB.execute("INSERT OR IGNORE INTO owned VALUES(?,?)", (r[0], r[2]))
            if r[2] == "admin":
                DB.execute("UPDATE users SET admin=1 WHERE id=?", (r[0],))
            DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (r[0], 0, "payitem:%s:%d" % (r[2], rid), time.time()))
        elif ok:
            DB.execute("UPDATE users SET coins=coins+? WHERE id=?", (r[1], r[0]))
            DB.execute("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (r[0], r[1], "pay:%d" % rid, time.time()))
        DB.commit()
    return 200, {"ok": True}


def a_unlock(uid, a):
    if not is_owner(uid):
        return 403, {"error": "دسترسی ندارید"}
    t = to_int(a.get("id"))
    if not t:
        u = q("SELECT id FROM users WHERE username=?", (str(a.get("username", "")).strip().lstrip("@").lower(),), one=True)
        t = u["id"] if u else None
    item, on = str(a.get("item")), bool(a.get("on", True))
    if item not in PRICE:
        return 400, {"error": "آیتم نامعتبر"}
    if not t or not get_user(t):
        return 404, {"error": "کاربر پیدا نشد"}
    if on:
        ex("INSERT OR IGNORE INTO owned VALUES(?,?)", (t, item))
    else:
        ex("DELETE FROM owned WHERE uid=? AND item=?", (t, item))
    if item == "admin":
        ex("UPDATE users SET admin=? WHERE id=?", (1 if on else 0, t))
    ex("INSERT INTO coin_log(uid,delta,reason,ts) VALUES(?,?,?,?)", (t, 0, ("unlock:" if on else "lock:") + item, time.time()))
    return 200, {"ok": True, "owned": {r["item"]: True for r in q("SELECT item FROM owned WHERE uid=?", (t,))}}


def a_logout(uid, a):
    ex("DELETE FROM sessions WHERE uid=?", (uid,))
    return 200, {"ok": True}


ROUTES = {("GET", "/api/me"): a_me, ("POST", "/api/profile"): a_profile, ("GET", "/api/search"): a_search,
          ("GET", "/api/user"): a_user, ("POST", "/api/contact"): a_contact, ("GET", "/api/contacts"): a_contacts,
          ("POST", "/api/block"): a_block, ("GET", "/api/chats"): a_chats, ("POST", "/api/chat/private"): a_private,
          ("POST", "/api/chat/create"): a_create, ("POST", "/api/chat/join"): a_join, ("POST", "/api/chat/leave"): a_leave,
          ("POST", "/api/chat/add"): a_add, ("GET", "/api/messages"): a_messages, ("POST", "/api/send"): a_send,
          ("POST", "/api/logout"): a_logout, ("GET", "/api/bad"): a_bad,
          ("POST", "/api/bazaar/verify"): a_bazaar_verify, ("POST", "/api/prices/set"): a_prices_set,
          ("GET", "/api/pay/list"): a_pay_list, ("POST", "/api/pay/decide"): a_pay_decide, ("POST", "/api/buy"): a_buy, ("POST", "/api/daily"): a_daily, ("POST", "/api/invite/use"): a_invite_use,
          ("POST", "/api/coins/grant"): a_grant, ("POST", "/api/unlock"): a_unlock, ("POST", "/api/bad/set"): a_bad_set, ("POST", "/api/bad/del"): a_bad_del,
          ("POST", "/api/pin"): a_pin, ("POST", "/api/transfer"): a_transfer, ("GET", "/api/chat/info"): a_info,
          ("POST", "/api/chat/edit"): a_chat_edit, ("POST", "/api/chat/kick"): a_kick, ("POST", "/api/chat/role"): a_role}


# ---------------- login (bot -> session) ----------------
def get_login(t):
    x = LOGINS.get(t)
    if x and time.time() - x["ts"] > TTL:
        LOGINS.pop(t, None)
        return None
    return x


def by_code(code):
    for t in list(LOGINS):
        x = get_login(t)
        if x and x["status"] == "pending" and x["code"] == code:
            return t


def complete(t, phone, name="", uname=""):
    """Called by the bot after the user shared their OWN number. It never logs anyone in:
    the account is only created (and a session only issued) by register_account(),
    after the user has chosen a username and password."""
    with LOCK:
        x = get_login(t)
        if not x or x["status"] != "pending":
            return "expired"
        u = q("SELECT id, pw FROM users WHERE phone=?", (phone,), one=True)
        if u and u["pw"]:
            x["status"] = "exists"
            x["ts"] = time.time() - TTL + 60
            return "exists"
        x.update(status="verified", phone=phone, name=name, tg_user=uname, uid=(u["id"] if u else None))
        x["ts"] = time.time() - TTL + REG_TTL
        return "ok"


def suggest_username(x):
    if x.get("uid"):
        u = get_user(x["uid"])
        return u["username"] if u else ""
    base = re.sub(r"[^a-z0-9_]", "", (x.get("tg_user") or "").lstrip("@").lower())
    creator = x.get("phone") == norm_phone(os.getenv("CREATOR_PHONE"))
    return base if base and not check_username(base, creator) else ""


def register_account(a):
    t = str(a.get("token") or "")
    un = str(a.get("username") or "").strip().lstrip("@").lower()
    pw = a.get("password")
    expired = (400, {"error": "زمان ثبت‌نام تمام شد؛ دوباره با سروش+ شروع کن", "expired": True})
    x = get_login(t)
    if not x or x["status"] != "verified":
        return expired
    creator = x["phone"] == norm_phone(os.getenv("CREATOR_PHONE"))
    err = check_username(un, creator, x.get("uid")) or check_password(pw, un)
    if err:
        return 400, {"error": err}
    ph = pw_hash(pw)
    with LOCK:
        x = get_login(t)
        if not x or x["status"] != "verified":
            return expired
        phone, own = x["phone"], x.get("uid")
        if banned_phone(phone):
            return 403, {"error": "دسترسی شما به این برنامه محدود شده است"}
        if check_username(un, creator, own):
            return 409, {"error": "این نام کاربری قبلاً گرفته شده است"}
        try:
            if own:     # account made by an older version (no password yet): finish it
                ex("UPDATE users SET username=?, pw=? WHERE id=?", (un, ph, own))
                if creator:
                    ex("UPDATE users SET creator=1 WHERE id=?", (own,))
                uid = own
            else:
                uid = make_user(phone, x.get("name"), un, exact=True)
                ex("UPDATE users SET pw=? WHERE id=?", (ph, uid))
        except sqlite3.IntegrityError:
            return 409, {"error": "این نام کاربری یا شماره قبلاً ثبت شده است"}
        LOGINS.pop(t, None)
        sess = new_session(uid)
    if not creator:
        try:
            tg = x.get("tg_user") or ""
            on_verified("soroush", None, phone, x.get("name") or "—", "@" + tg if tg else "—")
        except Exception as e:
            log("notify failed:", e)
    return 200, {"session": sess, "user": mine(get_user(uid))}


def login_account(a, ip):
    un = str(a.get("username") or "").strip().lstrip("@").lower()[:64]
    pw = a.get("password")
    if not un or not isinstance(pw, str) or not pw or len(pw) > 128:
        return 400, {"error": "نام کاربری و رمز عبور را وارد کن"}
    ku, ki = "u:" + un, "i:" + ip
    if fail_count(ku) >= 8 or fail_count(ki) >= 30:
        return 429, {"error": "تلاش ناموفق زیاد بود؛ ۱۰ دقیقه بعد دوباره امتحان کن"}
    u = q("SELECT id, pw FROM users WHERE username=?", (un,), one=True)
    ok = pw_check(pw, u["pw"] if u and u["pw"] else DUMMY_PW)     # same work whether or not the user exists
    if not (u and u["pw"] and ok):
        fail_add(ku)
        fail_add(ki)
        return 401, {"error": "نام کاربری یا رمز عبور اشتباه است"}
    if q("SELECT 1 FROM badlist WHERE uid=? AND ban=1", (u["id"],), one=True):
        return 403, {"error": "دسترسی شما به این برنامه محدود شده است"}
    FAILS.pop(ku, None)
    return 200, {"session": new_session(u["id"]), "user": mine(get_user(u["id"]))}


def bot_loop():
    base = os.getenv("SOROUSH_API_BASE") or "https://api.splus.ir"
    tok = os.getenv("SOROUSH_BOT_TOKEN", "")
    if not tok:
        return log("no SOROUSH_BOT_TOKEN")
    api = lambda m, **p: post(f"{base}/bot{tok}/{m}", p)
    send = lambda chat, text, **x: api("sendMessage", chat_id=chat, text=text, **x)
    SENDERS["soroush"] = lambda chat, text: send(chat, text)
    ASK = {"keyboard": [[{"text": "اشتراک شماره", "request_contact": True}]],
           "resize_keyboard": True, "one_time_keyboard": True}

    def ask(chat):
        r = send(chat, "برای ثبت‌نام، شمارهٔ خودت را با دکمهٔ زیر به‌اشتراک بگذار", reply_markup=ASK)
        if not r.get("ok"):
            send(chat, "دکمه نیامد؛ مخاطب خودت را از منوی پیوست بفرست.")

    log("bot:", api("getMe").get("result", {}).get("username"))
    off = 0
    while True:
        try:
            r = api("getUpdates", offset=off, timeout=25)
            if not r.get("ok"):
                log("bot ERROR:", r)
                time.sleep(5)
                continue
            for u in r["result"]:
                off = u["update_id"] + 1
                m = u.get("message") or {}
                chat = (m.get("chat") or {}).get("id")
                if not chat:
                    continue
                f, text, c = m.get("from") or {}, (m.get("text") or "").strip(), m.get("contact")
                if text.startswith("/start"):
                    parts = text.split(maxsplit=1)
                    tk = parts[1].strip() if len(parts) > 1 else ""
                    if tk and get_login(tk):
                        WAIT[chat] = tk
                        ask(chat)
                    else:
                        send(chat, "کد ۶ رقمی‌ای که برنامه نشان داد را بفرست.")
                elif re.fullmatch(r"\d{6}", text):
                    now = time.time()
                    BAD[chat] = [x for x in BAD.get(chat, []) if now - x < 600]
                    if len(BAD[chat]) >= 5:
                        send(chat, "تلاش اشتباه زیاد بود؛ ۱۰ دقیقه بعد دوباره امتحان کن.")
                        continue
                    t = by_code(text)
                    if t:
                        WAIT[chat] = t
                        ask(chat)
                    else:
                        BAD[chat].append(now)
                        send(chat, "کد نامعتبر یا منقضی شده است.")
                elif c:
                    own = str(f.get("id")) == str(c.get("user_id"))
                    ph = norm_phone(c.get("phone_number"))
                    log("CONTACT own=%s phone=%s" % (own, mask(ph)))
                    if not (own and ph):
                        send(chat, "❌ فقط شمارهٔ خودت قابل قبول است.", reply_markup={"remove_keyboard": True})
                        continue
                    if banned_phone(ph):
                        send(chat, "دسترسی شما به این برنامه محدود شده است.", reply_markup={"remove_keyboard": True})
                        continue
                    nm = " ".join(x for x in (f.get("first_name"), f.get("last_name")) if x) or "—"
                    un = f.get("username") or ""
                    t = WAIT.pop(chat, None)
                    res = complete(t, ph, nm, un) if t else "expired"
                    if res == "expired":
                        send(chat, "ثبت‌نام منقضی شد؛ دوباره از برنامه شروع کن.", reply_markup={"remove_keyboard": True})
                        continue
                    if res == "exists":
                        send(chat, "این شماره قبلاً ثبت‌نام کرده است؛ در برنامه با نام کاربری و رمز عبور وارد شو.", reply_markup={"remove_keyboard": True})
                        continue
                    send(chat, "✅ شمارهٔ تو تأیید شد. به برنامه برگرد و نام کاربری و رمز عبور را وارد کن تا ثبت‌نام کامل شود.", reply_markup={"remove_keyboard": True})
                    if ph == norm_phone(os.getenv("CREATOR_PHONE")):
                        on_verified("soroush", chat, ph, nm, "@" + un if un else "—")
        except Exception as e:
            log("bot exception:", e)
            time.sleep(5)


# ---------------- installable app (PWA): manifest, service worker, icons ----------------
ICON192 = base64.b64decode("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")
ICON512 = base64.b64decode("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")
MANIFEST = json.dumps({
    "name": "پیام‌رسان CRM", "short_name": "CRM", "lang": "fa", "dir": "rtl",
    "start_url": "/", "scope": "/", "id": "/", "display": "standalone", "orientation": "portrait",
    "background_color": "#f2f3f7", "theme_color": "#e91e63",
    "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
              {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
              {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]},
    ensure_ascii=False)
SW_JS = ("self.addEventListener('install',e=>self.skipWaiting());"
         "self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));"
         "self.addEventListener('fetch',e=>{e.respondWith(fetch(e.request).catch(()=>new Response("
         "'اتصال به اینترنت برقرار نیست',{status:503,headers:{'Content-Type':'text/plain; charset=utf-8'}})))});")


# ---------------- web server ----------------
class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json", cache=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype if ctype.startswith(("image", "audio")) else ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if cache:
            self.send_header("Cache-Control", cache)
        self.send_header("Permissions-Policy", "microphone=(self)")
        self.end_headers()
        self.wfile.write(data)

    def _ip(self):
        ip = self.client_address[0]
        if os.getenv("TRUST_PROXY", "0") == "1" and self.headers.get("X-Forwarded-For"):
            ip = self.headers["X-Forwarded-For"].split(",")[0].strip()[:64]
        return ip

    def _limited(self):
        ip, now = self._ip(), time.time()
        h = [x for x in HITS.get(ip, []) if now - x < 60] + [now]
        HITS[ip] = h
        return len(h) > 600

    def _args(self, method):
        if method == "GET":
            return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
        n = int(self.headers.get("Content-Length") or 0)
        if n > (900000 if self.path.split("?")[0] == "/api/send" else 200000):
            return None
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    def _handle(self, method):
        path = urllib.parse.urlparse(self.path).path
        if self._limited():
            return self._send(429, {"error": "درخواست زیاد"})
        if method == "GET":
            if path in ("/", "/index.html"):
                page = HTML.replace("const API='';", "const API=location.origin;").replace('<div id="app"></div>', '<script>window.__P=%s</script><div id="app"></div>' % json.dumps(prices_obj()), 1)
                return self._send(200, page.encode(), "text/html")
            if path == "/manifest.json":
                return self._send(200, MANIFEST.encode(), "application/manifest+json", "no-cache")
            if path == "/sw.js":
                return self._send(200, SW_JS.encode(), "application/javascript", "no-cache")
            if path in ("/icon-192.png", "/favicon.ico"):
                return self._send(200, ICON192, "image/png", "public, max-age=86400")
            if path == "/icon-512.png":
                return self._send(200, ICON512, "image/png", "public, max-age=86400")
            if path.startswith("/api/photo/"):
                u = get_user(to_int(path.rsplit("/", 1)[1]) or 0)
                if not u or not u["photo"]:
                    return self._send(404, {"error": "not_found"})
                return self._send(200, base64.b64decode(u["photo"].split(",", 1)[1]), "image/jpeg", "public, max-age=86400")
            if path.startswith("/api/cf/") or path.startswith("/api/chatphoto/"):
                tb, col = ("users", "cf_img") if path.startswith("/api/cf/") else ("chats", "photo")
                r = q("SELECT %s AS p FROM %s WHERE id=?" % (col, tb), (to_int(path.rsplit("/", 1)[1]) or 0,), one=True)
                if not r or not r["p"]:
                    return self._send(404, {"error": "not_found"})
                return self._send(200, base64.b64decode(r["p"].split(",", 1)[1]), "image/jpeg", "public, max-age=86400")
            if path.startswith("/api/media/"):
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                tk = (qs.get("t") or [""])[0]
                s = q("SELECT uid FROM sessions WHERE token=?", (tk,), one=True) if re.fullmatch(r"[0-9a-f]{48}", tk) else None
                m = q("SELECT chat,media FROM messages WHERE id=?", (to_int(path.rsplit("/", 1)[1]) or 0,), one=True)
                if not s or not m or not m["media"] or not q("SELECT 1 FROM members WHERE chat=? AND uid=?", (m["chat"], s["uid"]), one=True):
                    return self._send(404, {"error": "not_found"})
                head, b64 = m["media"].split(",", 1)
                blob, ct = base64.b64decode(b64), head[5:].split(";")[0] or "application/octet-stream"
                rg = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
                if rg and (rg.group(1) or rg.group(2)):
                    size = len(blob)
                    if rg.group(1):
                        st_, en_ = int(rg.group(1)), int(rg.group(2) or size - 1)
                    else:
                        st_, en_ = max(0, size - int(rg.group(2))), size - 1
                    en_ = min(en_, size - 1)
                    if st_ > en_:
                        self.send_response(416)
                        self.send_header("Content-Range", "bytes */%d" % size)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    part = blob[st_:en_ + 1]
                    self.send_response(206)
                    self.send_header("Content-Type", ct)
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (st_, en_, size))
                    self.send_header("Content-Length", str(len(part)))
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Cache-Control", "private, max-age=86400")
                    self.end_headers()
                    self.wfile.write(part)
                    return
                self.send_response(200)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(blob)))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "private, max-age=86400")
                self.end_headers()
                self.wfile.write(blob)
                return
            if path.startswith("/auth/bot/status/"):
                t = path.rsplit("/", 1)[1]
                x = get_login(t)
                if not x:
                    return self._send(200, {"status": "expired"})
                if x["status"] == "verified":     # number confirmed; NO session until a username + password are set
                    return self._send(200, {"status": "verified", "phone": mask(x["phone"]), "legacy": bool(x.get("uid")),
                                            "suggest": suggest_username(x)})
                if x["status"] == "exists":
                    return self._send(200, {"status": "exists"})
                return self._send(200, {"status": "pending"})
        if method == "POST" and path == "/auth/bot/start":
            a = self._args("POST") or {}
            if a.get("provider") != "soroush":
                return self._send(400, {"error": "provider_unavailable"})
            t, code = secrets.token_hex(16), "%06d" % secrets.randbelow(10 ** 6)
            with LOCK:
                LOGINS[t] = {"status": "pending", "ts": time.time(), "code": code}
            link = (os.getenv("SOROUSH_BOT_LINK") or "https://splus.ir/Crmappbot") + "?start=" + t
            return self._send(200, {"token": t, "code": code, "link": link})
        if method == "POST" and path == "/auth/register":
            code, obj = register_account(self._args("POST") or {})
            return self._send(code, obj)
        if method == "POST" and path == "/auth/login":
            code, obj = login_account(self._args("POST") or {}, self._ip())
            return self._send(code, obj)
        route = ROUTES.get((method, path))
        if route:
            uid = auth(self)
            if not uid:
                return self._send(401, {"error": "وارد شوید"})
            a = self._args(method)
            if a is None:
                return self._send(413, {"error": "حجم زیاد"})
            try:
                code, obj = route(uid, a)
            except Exception as e:
                log("api error", path, repr(e))
                code, obj = 500, {"error": "خطای سرور"}
            return self._send(code, obj)
        self._send(404, {"error": "not_found"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def log_message(self, *a):
        pass


# ======================= second bot (CLAN CRM) - separate from the messenger =======================
import socket, types

CLAN_BOT_CODE = r'''# -*- coding: utf-8 -*-
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

# requests توسط برنامهٔ اصلی تزریق می‌شود

# ========== تنظیمات ==========
BOT_TOKEN = os.environ.get("CLAN_BOT_TOKEN", "")   # توکن در CONFIG بالای فایل است
ADMIN_ID = int(os.environ.get("CLAN_ADMIN_ID", "0") or 0)  # تنظیم در محیط امن سرور
DEFAULT_LINK = os.environ.get("CLAN_DEFAULT_LINK", "")

BASE_URL = f"https://api.splus.ir/bot{BOT_TOKEN}"
DB_FILE = os.path.join(DATA_DIR, "users.json")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")

START_MSG = (
    "درود 🤝\n"
    "دوست عزیز، برای عضویت در ᴄʟᴀɴ ᴄʀᴍ\n\n"
    "لطفاً هر دو بخش زیر را از دکمه‌ها تکمیل کنید."
)

# پیام خوشامد و قوانین پیش‌فرض (از داخل پنل قابل تغییر است)
DEFAULT_WELCOME = (
    "درود 🤝\n"
    "دوست عزیز، به ᴄʟᴀɴ ᴄʀᴍ خوش آمدید 🌟"
)

DEFAULT_RULES = (
    "📜 قوانین:\n\n"
    "1️⃣ احترام به همه اعضا الزامی است.\n"
    "2️⃣ ارسال تبلیغات و لینک بدون هماهنگی ممنوع است.\n"
    "3️⃣ از ارسال محتوای نامناسب خودداری کنید.\n"
    "4️⃣ اطلاعات واردشده باید صحیح باشد."
)

# ----- هوش مصنوعی (فقط برای کاربران تأییدشده و مدیران) -----
# کلید را از متغیر محیطی GAPGPT_API_KEY بدهید (یا بین گیومه‌ها بنویسید).
# اگر خالی باشد، قابلیت هوش مصنوعی غیرفعال است و بقیه ربات مثل قبل کار می‌کند.
AI_API_KEY = os.environ.get("GAPGPT_API_KEY", "")
AI_BASE_URL = os.environ.get("AI_BASE_URL", "https://api.gapgpt.app/v1")
AI_MODEL = os.environ.get("AI_MODEL", "gpt-4o-mini")   # نام مدل را از پنل سرویس چک کنید
AI_ENABLED = bool(AI_API_KEY)

AI_DAILY_LIMIT = 30        # حداکثر پیام در روز برای هر کاربر (0 = نامحدود؛ مدیران همیشه نامحدودند)
AI_MAX_HISTORY = 12        # تعداد پیام‌های آخر که در حافظه گفتگو می‌ماند
AI_MAX_TOKENS = 1000       # حداکثر طول پاسخ
AI_TIMEOUT = 90            # ثانیه
AI_DB_FILE = os.path.join(DATA_DIR, "ai_users.json")

AI_SYSTEM_PROMPT = (
    "تو یک دستیار هوش مصنوعی مفید و مودب هستی. "
    "به زبانی که کاربر می‌نویسد پاسخ بده (پیش‌فرض فارسی). "
    "پاسخ‌ها را روشن و مختصر نگه دار."
)

AI_HINT = "\n\n💬 ضمناً می‌توانید همین‌جا با هوش مصنوعی چت کنید؛ کافیست پیام بفرستید."

AI_HELP_MSG = (
    "📖 راهنمای هوش مصنوعی\n\n"
    "• سؤال یا درخواستتان را بنویسید تا جواب بدهم.\n"
    "• حرف‌های قبلی همین گفتگو را یادم می‌ماند.\n"
    "• «🆕 گفتگوی جدید» حافظه را پاک می‌کند.\n"
    "• «🔄 پاسخ دوباره» جواب آخر را دوباره می‌سازد.\n"
    "• «📊 سهمیه من» تعداد پیام باقی‌مانده امروز را نشان می‌دهد."
)

AI_DENIED_MSG = "این بخش فقط برای اعضای تأییدشده است ✅"

# اختیارات قابل تنظیم برای مدیران (مدیر اصلی همه را دارد)
PERMS = {
    "requests": "📩 بررسی درخواست‌ها",
    "link": "🔗 تغییر لینک گپ",
    "texts": "✏️ ویرایش خوشامد و قوانین",
}
DEFAULT_PERMS = {"requests": True, "link": False, "texts": False}

# دکمه‌های پنل و اختیار لازم برای هرکدام
PANEL_PERM = {
    "admin_setlink": "link",
    "admin_showlink": "link",
    "admin_setwelcome": "texts",
    "admin_setrules": "texts",
}

# وضعیت هر مدیر (در حافظه): {شناسه مدیر: {...}}
# مقدارهای ممکن: {"link": True} | {"reason": "id"} | {"text": "welcome"/"rules"} | {"add_admin": True}
admin_state = {}


# ========== ذخیره‌سازی کاربران ==========
def load_db():
    if not os.path.exists(DB_FILE):
        return {}
    try:
        with open(DB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        print("خطا در خواندن دیتابیس:", e)
        return {}


db_lock = threading.Lock()


def save_db():
    with db_lock:
        for _ in range(3):
            try:
                data = json.dumps(db, ensure_ascii=False, indent=2)
                break
            except RuntimeError:       # هم‌زمان یک نخ دیگر دیکشنری را تغییر داده؛ دوباره
                time.sleep(0.05)
        else:
            print("خطا در ذخیره: دیتابیس هم‌زمان تغییر کرد")
            return
        try:
            tmp = DB_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(data)
            os.replace(tmp, DB_FILE)
        except Exception as e:
            print("خطا در ذخیره:", e)


db = load_db()


def get_user(chat_id):
    return db.setdefault(str(chat_id), {})


# ========== ذخیره‌سازی تنظیمات (لینک، پیام‌ها، مدیران) ==========
def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_config():
    try:
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(CONFIG, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_FILE)
        return True
    except Exception as e:
        print("خطا در ذخیره تنظیمات:", e)
        return False


CONFIG = load_config()
JOIN_LINK = CONFIG.get("link") or DEFAULT_LINK


def save_link(link):
    CONFIG["link"] = link
    return save_config()


def get_welcome():
    return CONFIG.get("welcome") or DEFAULT_WELCOME


def get_rules():
    return CONFIG.get("rules") or DEFAULT_RULES


# ========== مدیران و اختیارات ==========
def get_admins():
    admins = CONFIG.get("admins")
    if not isinstance(admins, dict):
        admins = {}
        CONFIG["admins"] = admins
    return admins


def is_admin_user(uid):
    return uid == ADMIN_ID or str(uid) in get_admins()


def has_perm(uid, perm):
    if uid == ADMIN_ID:
        return True
    info = get_admins().get(str(uid))
    return bool(info and info.get(perm))


def all_admin_ids():
    ids = [ADMIN_ID]
    for k in get_admins():
        try:
            ids.append(int(k))
        except ValueError:
            pass
    return ids


def admin_label(aid):
    """نام نمایشی مدیر برای لیست‌ها"""
    aid = str(aid)
    if aid == str(ADMIN_ID):
        return f"مدیر اصلی ({aid})"
    name = (get_admins().get(aid) or {}).get("name") or "بدون نام"
    return f"{name} ({aid})"


def touch_admin(uid, frm):
    """ذخیره نام مدیر (اگر عوض شده باشد) تا در لیست نمایش داده شود"""
    info = get_admins().get(str(uid))
    if not info or not frm:
        return
    name = ((frm.get("first_name") or "") + " " + (frm.get("last_name") or "")).strip()
    if name and info.get("name") != name:
        info["name"] = name
        save_config()


def notify_others(actor, perm, text):
    """اطلاع‌رسانی به بقیه مدیرانی که اختیار perm را دارند"""
    for aid in all_admin_ids():
        if aid != actor and has_perm(aid, perm):
            send(aid, text)


# ========== ارتباط با API ==========
def api(method, **payload):
    try:
        r = requests.post(f"{BASE_URL}/{method}", json=payload, timeout=15)
        result = r.json()
        if not result.get("ok"):
            print(f"خطا در {method}:", result)
        return result
    except Exception as e:
        print(f"خطا در {method}:", e)
        return {"ok": False}


def send(chat_id, text, markup=None):
    data = {"chat_id": chat_id, "text": text}
    if markup:
        data["reply_markup"] = json.dumps(markup)
    return api("sendMessage", **data)


def show(cb, uid, text, markup):
    """ویرایش همان پیام؛ اگر نشد، پیام جدید می‌فرستد"""
    msg = cb.get("message") or {}
    mid = msg.get("message_id")
    if mid:
        r = api(
            "editMessageText",
            chat_id=(msg.get("chat") or {}).get("id") or uid,
            message_id=mid,
            text=text,
            reply_markup=json.dumps(markup),
        )
        if r.get("ok"):
            return
    send(uid, text, markup)


def answer_callback(callback_id, text=None):
    data = {"callback_query_id": callback_id}
    if text:
        data["text"] = text
    api("answerCallbackQuery", **data)


def get_updates(offset=None):
    params = {"timeout": 30}
    if offset is not None:
        params["offset"] = offset
    try:
        r = requests.get(f"{BASE_URL}/getUpdates", params=params, timeout=45)
        return r.json()
    except Exception as e:
        print("خطا در دریافت:", e)
        return {"ok": False}


# ========== دکمه‌ها ==========
def user_keyboard(user):
    name_mark = "✅" if user.get("name") else "❌"
    phone_mark = "✅" if user.get("phone") else "❌"
    return {
        "inline_keyboard": [
            [{"text": f"ثبت نام {name_mark}", "callback_data": "name"}],
            [{"text": f"ثبت شماره موبایل {phone_mark}", "callback_data": "phone"}],
        ]
    }


def rules_keyboard():
    return {
        "inline_keyboard": [
            [{"text": "✅ قوانین را خواندم و می‌پذیرم", "callback_data": "accept_rules"}],
        ]
    }


def admin_panel_keyboard(uid):
    """دکمه‌های پنل بر اساس اختیارات همان مدیر"""
    rows = []
    if has_perm(uid, "link"):
        rows.append([{"text": "🔗 تغییر لینک گپ", "callback_data": "admin_setlink"}])
        rows.append([{"text": "👁 دیدن لینک فعلی", "callback_data": "admin_showlink"}])
    if has_perm(uid, "texts"):
        rows.append([
            {"text": "✏️ پیام خوشامد", "callback_data": "admin_setwelcome"},
            {"text": "📜 قوانین", "callback_data": "admin_setrules"},
        ])
    if uid == ADMIN_ID:
        rows.append([{"text": "👮 مدیریت مدیران", "callback_data": "adm_list"}])
    return {"inline_keyboard": rows} if rows else None


def panel_text(uid):
    if uid == ADMIN_ID:
        text = f"👑 پنل مدیر اصلی\n🆔 شناسه شما: {uid}"
    else:
        have = [label for key, label in PERMS.items() if has_perm(uid, key)]
        text = f"🛠 پنل مدیر\n🆔 شناسه شما: {uid}\n\n"
        text += "اختیارات شما:\n" + ("\n".join(have) if have else "هنوز اختیاری ندارید.")
    if has_perm(uid, "link"):
        text += f"\n\n🔗 لینک فعلی:\n{JOIN_LINK}"
    if AI_ENABLED:
        text += "\n\n💬 برای چت با هوش مصنوعی، فقط پیام بفرستید."
    return text


def send_panel(uid):
    send(uid, panel_text(uid), admin_panel_keyboard(uid))


def admin_list_text():
    n = len(get_admins())
    return (
        "👮 مدیریت مدیران\n\n"
        f"مدیر اصلی: {ADMIN_ID}\n"
        f"تعداد مدیران اضافه‌شده: {n}\n\n"
        "برای تنظیم اختیارات هر مدیر، روی نامش بزنید."
    )


def admin_list_keyboard():
    rows = []
    for aid in get_admins():
        rows.append([{"text": f"👤 {admin_label(aid)}", "callback_data": f"adm_view:{aid}"}])
    rows.append([{"text": "➕ افزودن مدیر", "callback_data": "adm_add"}])
    rows.append([{"text": "↩️ پنل مدیر", "callback_data": "adm_panel"}])
    return {"inline_keyboard": rows}


def admin_view_text(aid):
    return (
        f"👮 مدیر: {admin_label(aid)}\n\n"
        "اختیارات (برای روشن/خاموش کردن، دکمه را بزنید):"
    )


def admin_view_keyboard(aid):
    perms = get_admins().get(str(aid)) or {}
    rows = []
    for key, label in PERMS.items():
        mark = "✅" if perms.get(key) else "❌"
        rows.append([{"text": f"{mark} {label}", "callback_data": f"adm_tog:{aid}:{key}"}])
    rows.append([{"text": "🗑 حذف مدیر", "callback_data": f"adm_del:{aid}"}])
    rows.append([{"text": "↩️ بازگشت", "callback_data": "adm_list"}])
    return {"inline_keyboard": rows}


def request_keyboard(user_id):
    return {
        "inline_keyboard": [
            [{"text": "👤 پروفایل", "callback_data": f"profile:{user_id}"}],
            [
                {"text": "✅ تأیید", "callback_data": f"approve:{user_id}"},
                {"text": "❌ رد", "callback_data": f"reject:{user_id}"},
            ],
        ]
    }


def reject_keyboard(user_id):
    return {
        "inline_keyboard": [
            [{"text": "بدون دلیل رد کن", "callback_data": f"rejectnr:{user_id}"}],
            [{"text": "↩️ انصراف", "callback_data": f"rejectcancel:{user_id}"}],
        ]
    }


# ========== اعتبارسنجی ==========
def normalize_digits(text):
    fa = "۰۱۲۳۴۵۶۷۸۹"
    ar = "٠١٢٣٤٥٦٧٨٩"
    for i in range(10):
        text = text.replace(fa[i], str(i)).replace(ar[i], str(i))
    return text


def clean_phone(text):
    t = normalize_digits(text)
    return t.replace(" ", "").replace("-", "").replace("+", "")


def valid_phone(text):
    t = clean_phone(text)
    return t.isdigit() and 10 <= len(t) <= 14


# ========== اطلاعات تلگرام/سروش کاربر ==========
def save_profile_info(user, frm):
    """ذخیره نام و یوزرنیم کاربر در پلتفرم برای نمایش به مدیر"""
    if not frm:
        return
    first = frm.get("first_name") or ""
    last = frm.get("last_name") or ""
    user["tg_name"] = (first + " " + last).strip()
    user["tg_username"] = frm.get("username") or ""


# ========== پیام خوشامد و قوانین ==========
def send_welcome(chat_id, prefix=""):
    send(chat_id, f"{prefix}{get_welcome()}\n\n{get_rules()}", rules_keyboard())


# ========== هوش مصنوعی (فقط کاربران تأییدشده و مدیران) ==========
# داده‌های هوش مصنوعی جدا از دیتابیس اصلی ذخیره می‌شود
ai_lock = threading.Lock()
ai_pool = ThreadPoolExecutor(max_workers=8)
_ai_user_locks = {}
_ai_user_locks_guard = threading.Lock()


def load_ai_db():
    if not os.path.exists(AI_DB_FILE):
        return {}
    try:
        with open(AI_DB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        print("خطا در خواندن دیتابیس هوش مصنوعی:", e)
        return {}


ai_db = load_ai_db()


def save_ai_db():
    """باید داخل ai_lock صدا زده شود"""
    try:
        tmp = AI_DB_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ai_db, f, ensure_ascii=False)
        os.replace(tmp, AI_DB_FILE)
    except Exception as e:
        print("خطا در ذخیره دیتابیس هوش مصنوعی:", e)


def ai_user_lock(uid):
    with _ai_user_locks_guard:
        return _ai_user_locks.setdefault(uid, threading.Lock())


def ai_record(key):
    """رکورد هوش مصنوعی کاربر؛ اگر روز عوض شده شمارنده صفر می‌شود (داخل ai_lock صدا بزنید)"""
    rec = ai_db.setdefault(key, {})
    today = time.strftime("%Y-%m-%d")
    if rec.get("day") != today:
        rec["day"] = today
        rec["count"] = 0
    return rec


def can_use_ai(uid):
    """فقط مدیران و کاربرانی که احراز هویت شده و تأیید شده‌اند"""
    if not AI_ENABLED:
        return False
    if is_admin_user(uid):
        return True
    return (db.get(str(uid)) or {}).get("status") == "approved"


def ai_main_menu():
    return {
        "inline_keyboard": [
            [
                {"text": "🆕 گفتگوی جدید", "callback_data": "ai_new"},
                {"text": "📊 سهمیه من", "callback_data": "ai_quota"},
            ],
            [
                {"text": "📖 راهنما", "callback_data": "ai_help"},
                {"text": "🔗 لینک عضویت", "callback_data": "ai_link"},
            ],
        ]
    }


def ai_answer_keyboard():
    return {
        "inline_keyboard": [
            [
                {"text": "🔄 پاسخ دوباره", "callback_data": "ai_regen"},
                {"text": "🆕 گفتگوی جدید", "callback_data": "ai_new"},
            ],
        ]
    }


def send_chunks(chat_id, text, markup=None):
    """متن‌های طولانی را تکه‌تکه می‌فرستد؛ دکمه‌ها زیر آخرین تکه می‌آیند"""
    text = text or "..."
    chunks = [text[i:i + 3800] for i in range(0, len(text), 3800)]
    for i, chunk in enumerate(chunks):
        send(chat_id, chunk, markup if i == len(chunks) - 1 else None)


def ask_ai(history):
    """برمی‌گرداند: (متن پاسخ, پیام خطا). یکی از این دو None است."""
    messages = [{"role": "system", "content": AI_SYSTEM_PROMPT}] + history
    try:
        r = requests.post(
            f"{AI_BASE_URL.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {AI_API_KEY}",
                "Content-Type": "application/json",
            },
            json={"model": AI_MODEL, "messages": messages, "max_tokens": AI_MAX_TOKENS},
            timeout=AI_TIMEOUT,
        )
    except requests.Timeout:
        return None, "پاسخ دیر شد ⏳ لطفاً دوباره امتحان کنید."
    except Exception as e:
        print("خطا در ارتباط با هوش مصنوعی:", e)
        return None, "ارتباط با هوش مصنوعی برقرار نشد. کمی بعد دوباره امتحان کنید."

    if r.status_code != 200:
        print("پاسخ خطا از هوش مصنوعی:", r.status_code, r.text[:300])
        if r.status_code in (401, 403):
            return None, "⚠️ مشکلی در کلید API وجود دارد. به مدیر خبر بدهید."
        if r.status_code == 429:
            return None, "الان درخواست‌ها زیاد است. کمی بعد دوباره امتحان کنید."
        return None, "خطایی از سمت هوش مصنوعی رخ داد. دوباره امتحان کنید."

    try:
        text = (r.json()["choices"][0]["message"]["content"] or "").strip()
    except Exception as e:
        print("پاسخ نامعتبر از هوش مصنوعی:", e, r.text[:300])
        return None, "پاسخ نامعتبر از هوش مصنوعی دریافت شد."

    if not text:
        return None, "پاسخ خالی دریافت شد. دوباره امتحان کنید."
    return text, None


def do_ai_new(chat_id):
    with ai_lock:
        ai_record(str(chat_id))["history"] = []
        save_ai_db()
    send(chat_id, "گفتگوی تازه شروع شد ✨\nهر سؤالی دارید بنویسید.", ai_main_menu())


def do_ai_quota(chat_id):
    if is_admin_user(chat_id) or not AI_DAILY_LIMIT:
        send(chat_id, "📊 سهمیه شما: نامحدود ♾", ai_main_menu())
        return
    with ai_lock:
        used = ai_record(str(chat_id)).get("count", 0)
    left = max(0, AI_DAILY_LIMIT - used)
    send(
        chat_id,
        f"📊 سهمیه امروز\n\nاستفاده‌شده: {used}\nباقی‌مانده: {left} از {AI_DAILY_LIMIT}",
        ai_main_menu(),
    )


def do_ai_stats(chat_id):
    today = time.strftime("%Y-%m-%d")
    with ai_lock:
        users = len(ai_db)
        active = sum(1 for r in ai_db.values() if r.get("day") == today)
        msgs = sum(r.get("count", 0) for r in ai_db.values() if r.get("day") == today)
    send(
        chat_id,
        f"📊 آمار هوش مصنوعی\n\n👥 کل کاربران: {users}\n"
        f"🟢 فعال امروز: {active}\n💬 پیام‌های امروز: {msgs}",
    )


def chat_with_ai(chat_id, text=None):
    """گفتگو با هوش مصنوعی. اگر text نباشد یعنی «پاسخ دوباره»."""
    unlimited = is_admin_user(chat_id)
    key = str(chat_id)
    regen = text is None

    with ai_user_lock(chat_id):
        status = "ok"
        with ai_lock:
            rec = ai_record(key)
            history = list(rec.get("history", []))

            if regen:
                if history and history[-1].get("role") == "assistant":
                    history.pop()
                if not history or history[-1].get("role") != "user":
                    status = "nohistory"

            if status == "ok":
                if AI_DAILY_LIMIT and not unlimited and rec.get("count", 0) >= AI_DAILY_LIMIT:
                    status = "over"
                else:
                    rec["count"] = rec.get("count", 0) + 1
                    save_ai_db()

        if status == "nohistory":
            send(chat_id, "پیامی برای پاسخ دوباره وجود ندارد. یک سؤال بنویسید 🙂", ai_main_menu())
            return

        if status == "over":
            send(chat_id, f"سقف پیام امروز ({AI_DAILY_LIMIT} پیام) تمام شد. فردا دوباره بیایید 🌙", ai_main_menu())
            return

        if not regen:
            history.append({"role": "user", "content": text})
        history = history[-AI_MAX_HISTORY:]

        api("sendChatAction", chat_id=chat_id, action="typing")
        answer, err = ask_ai(history)

        if err:
            # پیام ناموفق از سهمیه کم نشود
            with ai_lock:
                rec = ai_record(key)
                rec["count"] = max(0, rec.get("count", 1) - 1)
                save_ai_db()
            send(chat_id, err, ai_answer_keyboard() if history else ai_main_menu())
            return

        history.append({"role": "assistant", "content": answer})
        history = history[-AI_MAX_HISTORY:]
        with ai_lock:
            ai_record(key)["history"] = history
            save_ai_db()

        send_chunks(chat_id, answer, ai_answer_keyboard())


def run_ai(chat_id, text=None):
    """اجرای گفتگو در یک نخ جدا تا ربات برای بقیه منتظر نماند"""
    try:
        chat_with_ai(chat_id, text)
    except Exception as e:
        print("خطا در هوش مصنوعی:", e)


def handle_ai_callback(data, chat_id):
    if data == "ai_new":
        do_ai_new(chat_id)
    elif data == "ai_quota":
        do_ai_quota(chat_id)
    elif data == "ai_help":
        send(chat_id, AI_HELP_MSG, ai_main_menu())
    elif data == "ai_link":
        send(chat_id, f"🔗 لینک عضویت:\n{JOIN_LINK}", ai_main_menu())
    elif data == "ai_regen":
        ai_pool.submit(run_ai, chat_id, None)


# ========== ارسال درخواست به مدیران ==========
def submit_to_admin(chat_id, user):
    if user.get("submitted"):
        return

    username = f"@{user['tg_username']}" if user.get("tg_username") else "ندارد"
    tg_name = user.get("tg_name") or "نامشخص"

    msg = (
        "📩 درخواست عضویت جدید\n\n"
        f"👤 نام واردشده: {user['name']}\n"
        f"📱 شماره: {user['phone']}\n"
        f"🏷 نام در سروش: {tg_name}\n"
        f"🔖 یوزرنیم: {username}\n"
        f"🆔 شناسه: {chat_id}"
    )

    delivered = False
    for aid in all_admin_ids():
        if has_perm(aid, "requests"):
            if send(aid, msg, request_keyboard(chat_id)).get("ok"):
                delivered = True

    if delivered:
        user["submitted"] = True
        save_db()
        send(chat_id, "اطلاعات شما برای مدیر ارسال شد ✅\nمنتظر تأیید باشید.")
    else:
        send(chat_id, "ارسال اطلاعات با خطا مواجه شد. لطفاً کمی بعد دوباره /start بزنید.")


# ========== رد درخواست ==========
def do_reject(target, reason, actor):
    try:
        target_id = int(target)
    except ValueError:
        return

    who = admin_label(actor)

    if reason:
        send(target_id, f"متأسفیم، درخواست شما رد شد.\n\n📝 دلیل: {reason}")
        send(actor, f"❌ کاربر {target} رد شد.\n📝 دلیل: {reason}")
        notify_others(actor, "requests", f"❌ کاربر {target} توسط {who} رد شد.\n📝 دلیل: {reason}")
    else:
        send(target_id, "متأسفیم، درخواست شما رد شد.")
        send(actor, f"❌ کاربر {target} رد شد (بدون دلیل).")
        notify_others(actor, "requests", f"❌ کاربر {target} توسط {who} رد شد (بدون دلیل).")

    db.pop(target, None)
    save_db()


# ========== مدیریت مدیران (فقط مدیر اصلی) ==========
def handle_admin_mgmt(cb, data, uid):
    admins = get_admins()

    if data == "adm_panel":
        admin_state.pop(uid, None)
        show(cb, uid, panel_text(uid), admin_panel_keyboard(uid) or {"inline_keyboard": []})
        return

    if data == "adm_list":
        admin_state.pop(uid, None)
        show(cb, uid, admin_list_text(), admin_list_keyboard())
        return

    if data == "adm_add":
        admin_state[uid] = {"add_admin": True}
        send(
            uid,
            "➕ شناسه عددی مدیر جدید را بفرستید.\n\n"
            "او می‌تواند شناسه‌اش را با فرستادن /id به ربات بگیرد.\n"
            "برای انصراف: /cancel",
        )
        return

    parts = data.split(":")
    action = parts[0]
    aid = parts[1] if len(parts) > 1 else ""

    if aid not in admins:
        show(cb, uid, admin_list_text(), admin_list_keyboard())
        return

    if action == "adm_view":
        show(cb, uid, admin_view_text(aid), admin_view_keyboard(aid))

    elif action == "adm_tog" and len(parts) == 3 and parts[2] in PERMS:
        key = parts[2]
        admins[aid][key] = not admins[aid].get(key)
        save_config()
        show(cb, uid, admin_view_text(aid), admin_view_keyboard(aid))

    elif action == "adm_del":
        show(
            cb,
            uid,
            f"⚠️ مطمئنید می‌خواهید {admin_label(aid)} را از مدیریت حذف کنید؟",
            {
                "inline_keyboard": [
                    [{"text": "🗑 بله، حذف شود", "callback_data": f"adm_delyes:{aid}"}],
                    [{"text": "↩️ انصراف", "callback_data": f"adm_view:{aid}"}],
                ]
            },
        )

    elif action == "adm_delyes":
        label = admin_label(aid)
        admins.pop(aid, None)
        save_config()
        try:
            admin_state.pop(int(aid), None)
            send(int(aid), "اختیارات مدیریت شما در ربات برداشته شد.")
        except ValueError:
            pass
        show(cb, uid, f"✅ {label} حذف شد.\n\n" + admin_list_text(), admin_list_keyboard())


# ========== پردازش دکمه‌ها ==========
def handle_callback(cb):
    cb_id = cb.get("id")
    data = cb.get("data") or ""
    frm = cb.get("from") or {}
    from_id = frm.get("id")
    chat_id = ((cb.get("message") or {}).get("chat") or {}).get("id") or from_id

    touch_admin(from_id, frm)

    # ----- مدیریت مدیران (فقط مدیر اصلی) -----
    if data.startswith("adm_"):
        if from_id != ADMIN_ID:
            answer_callback(cb_id, "شما دسترسی ندارید.")
            return
        answer_callback(cb_id)
        handle_admin_mgmt(cb, data, from_id)
        return

    # ----- دکمه‌های پنل مدیر -----
    if data in PANEL_PERM:
        if not is_admin_user(from_id) or not has_perm(from_id, PANEL_PERM[data]):
            answer_callback(cb_id, "شما دسترسی ندارید.")
            return

        answer_callback(cb_id)

        if data == "admin_setlink":
            admin_state[from_id] = {"link": True}
            send(
                from_id,
                "🔗 لینک جدید گپ را بفرستید (فقط خود لینک).\n\n"
                "برای انصراف: /cancel",
            )
        elif data == "admin_showlink":
            send(from_id, f"🔗 لینک فعلی:\n{JOIN_LINK}", admin_panel_keyboard(from_id))
        elif data == "admin_setwelcome":
            admin_state[from_id] = {"text": "welcome"}
            send(
                from_id,
                f"✏️ پیام خوشامد فعلی:\n\n{get_welcome()}\n\n"
                "متن جدید را بفرستید.\nبرای انصراف: /cancel",
            )
        elif data == "admin_setrules":
            admin_state[from_id] = {"text": "rules"}
            send(
                from_id,
                f"📜 قوانین فعلی:\n\n{get_rules()}\n\n"
                "متن جدید قوانین را بفرستید.\nبرای انصراف: /cancel",
            )
        return

    # ----- دکمه‌های مربوط به درخواست‌ها (مدیران با اختیار بررسی) -----
    if data.startswith(("profile:", "approve:", "reject:", "rejectnr:", "rejectcancel:")):
        if not is_admin_user(from_id) or not has_perm(from_id, "requests"):
            answer_callback(cb_id, "شما دسترسی ندارید.")
            return

        action, target = data.split(":", 1)
        record = db.get(target)

        if not record or not record.get("submitted"):
            answer_callback(cb_id, "این درخواست قبلاً بررسی شده است.")
            return

        answer_callback(cb_id)

        # --- دیدن پروفایل ---
        if action == "profile":
            username = f"@{record['tg_username']}" if record.get("tg_username") else "ندارد"
            send(
                from_id,
                "👤 پروفایل کاربر\n\n"
                f"نام واردشده: {record.get('name')}\n"
                f"شماره: {record.get('phone')}\n"
                f"نام در سروش: {record.get('tg_name') or 'نامشخص'}\n"
                f"یوزرنیم: {username}\n"
                f"شناسه: {target}\n\n"
                f"🔗 لینک پروفایل:\ntg://user?id={target}",
            )
            return

        # --- تأیید ---
        if action == "approve":
            admin_state.pop(from_id, None)
            try:
                target_id = int(target)
            except ValueError:
                return
            if AI_ENABLED:
                send(target_id, f"🎉 درخواست شما تأیید شد!\n\nلینک عضویت:\n{JOIN_LINK}{AI_HINT}", ai_main_menu())
            else:
                send(target_id, f"🎉 درخواست شما تأیید شد!\n\nلینک عضویت:\n{JOIN_LINK}")
            send(from_id, f"✅ کاربر {target} تأیید شد و لینک ارسال شد.")
            notify_others(from_id, "requests", f"✅ کاربر {target} توسط {admin_label(from_id)} تأیید شد.")
            record["status"] = "approved"
            record.pop("submitted", None)
            record.pop("waiting", None)
            save_db()
            return

        # --- شروع رد: پرسیدن دلیل ---
        if action == "reject":
            admin_state[from_id] = {"reason": target}
            send(
                from_id,
                f"📝 دلیل رد کاربر {target} را بنویسید و بفرستید.\n"
                "یا یکی از دکمه‌های زیر را بزنید:",
                reject_keyboard(target),
            )
            return

        # --- رد بدون دلیل ---
        if action == "rejectnr":
            admin_state.pop(from_id, None)
            do_reject(target, None, from_id)
            return

        # --- انصراف از رد ---
        if action == "rejectcancel":
            admin_state.pop(from_id, None)
            send(from_id, "رد کردن لغو شد. درخواست هنوز در انتظار است ⏳", request_keyboard(target))
            return

        return

    # ----- دکمه‌های کاربر -----
    answer_callback(cb_id)

    if not chat_id:
        return

    # ----- دکمه‌های هوش مصنوعی (فقط تأییدشده‌ها و مدیران) -----
    if data.startswith("ai_"):
        if not can_use_ai(chat_id):
            send(chat_id, AI_DENIED_MSG)
            return
        handle_ai_callback(data, chat_id)
        return

    user = get_user(chat_id)

    if user.get("status") == "approved":
        send(chat_id, f"شما قبلاً تأیید شده‌اید ✅\n\nلینک عضویت:\n{JOIN_LINK}")
        return

    if user.get("submitted"):
        send(chat_id, "درخواست شما در حال بررسی است ⏳")
        return

    # --- پذیرفتن قوانین ---
    if data == "accept_rules":
        user["rules"] = True
        save_db()
        send(chat_id, START_MSG, user_keyboard(user))
        return

    # تا قوانین پذیرفته نشده، ثبت‌نام ممکن نیست
    if not user.get("rules"):
        send_welcome(chat_id)
        return

    if data == "name":
        user["waiting"] = "name"
        save_db()
        send(chat_id, "لطفاً نام خود را بفرستید:")
    elif data == "phone":
        user["waiting"] = "phone"
        save_db()
        send(chat_id, "لطفاً شماره موبایلی که می‌خواهید با آن وارد شوید را بفرستید:")
    else:
        send(chat_id, "❌ دکمه فعال نیست.")


# ========== پردازش پیام‌های متنی ==========
def handle_text(message):
    global JOIN_LINK

    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    text = (message.get("text") or "").strip()
    frm = message.get("from") or {}

    if not chat_id:
        return

    # به پیام‌های گروه‌ها جواب داده نمی‌شود
    if chat.get("type") in ("group", "supergroup"):
        return

    is_admin = is_admin_user(chat_id)
    if is_admin:
        touch_admin(chat_id, frm)
    state = admin_state.get(chat_id, {}) if is_admin else {}

    # ----- مدیر: منتظر دلیل رد -----
    if state.get("reason"):
        target = state["reason"]

        if text == "/cancel":
            admin_state.pop(chat_id, None)
            send(chat_id, "رد کردن لغو شد. درخواست هنوز در انتظار است ⏳", request_keyboard(target))
            return

        if not text or text.startswith("/"):
            send(chat_id, "لطفاً دلیل را به صورت متن بنویسید، یا /cancel بزنید.")
            return

        if target not in db or not db[target].get("submitted"):
            admin_state.pop(chat_id, None)
            send(chat_id, "این درخواست قبلاً بررسی شده است.")
            return

        admin_state.pop(chat_id, None)
        do_reject(target, text, chat_id)
        return

    # ----- مدیر: منتظر دریافت لینک جدید -----
    if state.get("link"):
        if text == "/cancel":
            admin_state.pop(chat_id, None)
            send(chat_id, "لغو شد ✅", admin_panel_keyboard(chat_id))
            return

        if text.startswith("/"):
            send(chat_id, "لطفاً فقط لینک را بفرستید، یا برای انصراف /cancel بزنید.")
            return

        if not text.startswith("http"):
            send(
                chat_id,
                "❌ این لینک نیست. لینک باید با http شروع شود.\n"
                "دوباره بفرستید یا /cancel بزنید.",
            )
            return

        if save_link(text):
            JOIN_LINK = text
            admin_state.pop(chat_id, None)
            send(chat_id, f"✅ لینک جدید ذخیره شد:\n{text}", admin_panel_keyboard(chat_id))
            notify_others(chat_id, "link", f"🔗 لینک گپ توسط {admin_label(chat_id)} تغییر کرد:\n{text}")
        else:
            send(chat_id, "ذخیره لینک با خطا مواجه شد. دوباره بفرستید.")
        return

    # ----- مدیر: منتظر متن جدید خوشامد/قوانین -----
    if state.get("text"):
        key = state["text"]

        if text == "/cancel":
            admin_state.pop(chat_id, None)
            send(chat_id, "لغو شد ✅", admin_panel_keyboard(chat_id))
            return

        if not text or text.startswith("/"):
            send(chat_id, "لطفاً متن را بفرستید، یا برای انصراف /cancel بزنید.")
            return

        CONFIG[key] = text
        if save_config():
            admin_state.pop(chat_id, None)
            title = "پیام خوشامد" if key == "welcome" else "قوانین"
            send(chat_id, f"✅ {title} ذخیره شد.", admin_panel_keyboard(chat_id))
            send(chat_id, "👀 پیش‌نمایش آنچه کاربر می‌بیند:")
            send(chat_id, f"{get_welcome()}\n\n{get_rules()}", rules_keyboard())
        else:
            send(chat_id, "ذخیره با خطا مواجه شد. دوباره بفرستید.")
        return

    # ----- مدیر اصلی: منتظر شناسه مدیر جدید -----
    if state.get("add_admin") and chat_id == ADMIN_ID:
        if text == "/cancel":
            admin_state.pop(chat_id, None)
            send(chat_id, "لغو شد ✅", admin_panel_keyboard(chat_id))
            return

        t = normalize_digits(text).strip()
        if not t.isdigit():
            send(chat_id, "فقط شناسه عددی را بفرستید، یا /cancel بزنید.")
            return

        new_id = int(t)
        key = str(new_id)

        if new_id == ADMIN_ID or key in get_admins():
            admin_state.pop(chat_id, None)
            send(chat_id, "این شخص از قبل مدیر است.", admin_panel_keyboard(chat_id))
            return

        get_admins()[key] = dict(DEFAULT_PERMS)
        if not save_config():
            get_admins().pop(key, None)
            send(chat_id, "ذخیره با خطا مواجه شد. دوباره بفرستید.")
            return

        admin_state.pop(chat_id, None)
        send(
            chat_id,
            f"✅ مدیر جدید اضافه شد: {key}\nاختیاراتش را تنظیم کنید:",
            admin_view_keyboard(key),
        )

        r = send(new_id, "👮 شما به‌عنوان مدیر ربات اضافه شدید.\nبرای دیدن پنل /panel را بفرستید.")
        if not r.get("ok"):
            send(chat_id, "⚠️ پیام به او نرسید. باید یک بار ربات را /start کند و بعد /panel بزند.")
        return

    # ----- /start -----
    if text == "/start":
        if is_admin:
            send_panel(chat_id)
            return

        user = get_user(chat_id)
        user.pop("waiting", None)
        save_profile_info(user, frm)
        save_db()

        id_line = f"🆔 شناسه عددی شما: {chat_id}\n\n"

        if user.get("status") == "approved":
            if AI_ENABLED:
                send(chat_id, f"{id_line}شما تأیید شده‌اید ✅\n\nلینک عضویت:\n{JOIN_LINK}{AI_HINT}", ai_main_menu())
            else:
                send(chat_id, f"{id_line}شما قبلاً تأیید شده‌اید ✅\n{JOIN_LINK}")
            return

        if user.get("submitted"):
            send(chat_id, f"{id_line}درخواست شما در حال بررسی است ⏳")
            return

        if not user.get("rules"):
            send_welcome(chat_id, id_line)
            return

        send(chat_id, id_line + START_MSG, user_keyboard(user))
        return

    # ----- /new و /aistats (هوش مصنوعی) -----
    if text == "/new" and can_use_ai(chat_id):
        do_ai_new(chat_id)
        return

    if text == "/aistats" and chat_id == ADMIN_ID and AI_ENABLED:
        do_ai_stats(chat_id)
        return

    # ----- /id -----
    if text == "/id":
        send(chat_id, f"🆔 شناسه عددی شما:\n{chat_id}")
        return

    # ----- /panel (فقط مدیران) -----
    if text == "/panel":
        if not is_admin:
            send(chat_id, "شما دسترسی ندارید.")
            return
        send_panel(chat_id)
        return

    # ----- /cancel -----
    if text == "/cancel":
        record = db.get(str(chat_id))
        if record and record.get("status") != "approved" and not record.get("submitted"):
            db.pop(str(chat_id), None)
            save_db()
            send(chat_id, "عملیات لغو شد. برای شروع مجدد /start را بفرستید.")
        elif record and record.get("submitted"):
            send(chat_id, "درخواست شما ارسال شده و قابل لغو نیست. منتظر نتیجه باشید ⏳")
        else:
            send(chat_id, "چیزی برای لغو وجود ندارد.")
        return

    # ----- پیام‌های معمولی -----
    # مدیران: پیام متنی به هوش مصنوعی می‌رود
    if is_admin and AI_ENABLED and text and not text.startswith("/"):
        ai_pool.submit(run_ai, chat_id, text)
        return

    user = db.get(str(chat_id))

    if not user:
        send(chat_id, "لطفاً ابتدا /start را ارسال کنید.")
        return

    if user.get("status") == "approved":
        if AI_ENABLED:
            if not text:
                send(chat_id, "فعلاً فقط پیام متنی را می‌فهمم 🙂", ai_main_menu())
            elif text.startswith("/"):
                send(chat_id, "دستور ناشناخته است. از دکمه‌ها استفاده کنید 👇", ai_main_menu())
            else:
                ai_pool.submit(run_ai, chat_id, text)
        else:
            send(chat_id, f"شما قبلاً تأیید شده‌اید ✅\n{JOIN_LINK}")
        return

    if user.get("submitted"):
        send(chat_id, "درخواست شما در حال بررسی است ⏳")
        return

    waiting = user.get("waiting")

    if not waiting:
        if not user.get("rules"):
            send_welcome(chat_id)
        else:
            send(chat_id, "لطفاً از دکمه‌های زیر استفاده کنید.", user_keyboard(user))
        return

    if not text:
        send(chat_id, "لطفاً فقط متن بفرستید.")
        return

    if waiting == "name":
        if len(text) < 2 or len(text) > 50:
            send(chat_id, "نام باید بین ۲ تا ۵۰ حرف باشد. دوباره بفرستید:")
            return
        user["name"] = text

    elif waiting == "phone":
        if not valid_phone(text):
            send(chat_id, "شماره نامعتبر است. فقط عدد بفرستید (مثلاً 09123456789):")
            return
        user["phone"] = clean_phone(text)

    user.pop("waiting", None)
    save_profile_info(user, frm)
    save_db()

    if user.get("name") and user.get("phone"):
        send(chat_id, "هر دو بخش دریافت شد ✅")
        submit_to_admin(chat_id, user)
    else:
        missing = "شماره موبایل" if not user.get("phone") else "نام"
        send(
            chat_id,
            f"دریافت شد ✅\nحالا {missing} را از دکمه مربوطه ثبت کنید.",
            user_keyboard(user),
        )


def handle_update(update):
    if update.get("callback_query"):
        handle_callback(update["callback_query"])
    elif update.get("message"):
        handle_text(update["message"])


# ========== اجرا ==========
def main():
    print("🤖 ربات روشن شد...")
    offset = None

    while True:
        try:
            res = get_updates(offset)

            if res.get("ok"):
                for update in res.get("result", []):
                    offset = update["update_id"] + 1
                    try:
                        handle_update(update)
                    except Exception as e:
                        print("خطا در پردازش:", e)
            else:
                time.sleep(3)

        except KeyboardInterrupt:
            print("ربات متوقف شد.")
            break
        except Exception as e:
            print("خطای حلقه اصلی:", e)
            time.sleep(3)


if __name__ == "__main__":
    main()
'''


def _requests_shim():
    """Tiny stand-in for the `requests` library (used only if it is not installed)."""
    import json as jsonlib

    class Timeout(Exception):
        pass

    class Resp:
        def __init__(self, code, body):
            self.status_code = code
            self.text = body.decode("utf-8", "replace")

        def json(self):
            return jsonlib.loads(self.text)

    def _do(url, data=None, headers=None, timeout=30):
        req = urllib.request.Request(url, data, headers or {})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return Resp(r.status, r.read())
        except urllib.error.HTTPError as e:
            return Resp(e.code, e.read())
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise Timeout(str(e))
            raise
        except (socket.timeout, TimeoutError) as e:
            raise Timeout(str(e))

    def post(url, json=None, headers=None, timeout=30):
        h = dict(headers or {})
        h.setdefault("Content-Type", "application/json")
        return _do(url, jsonlib.dumps(json or {}).encode(), h, timeout)

    def get(url, params=None, headers=None, timeout=30):
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        return _do(url, None, headers, timeout)

    return types.SimpleNamespace(post=post, get=get, Timeout=Timeout)


def run_clan_bot():
    """Runs the second bot in its own namespace and files; a crash here never stops the messenger."""
    if not os.getenv("CLAN_BOT_TOKEN"):
        return log("clan bot: no token, skipped")
    try:
        try:
            import requests as rq
        except ImportError:
            rq = _requests_shim()
            log("clan bot: using built-in requests fallback")
        mod = types.ModuleType("clan_bot")
        mod.__dict__.update(requests=rq, DATA_DIR=HERE)
        exec(compile(CLAN_BOT_CODE, "clan_bot", "exec"), mod.__dict__)
        mod.main()
    except Exception as e:
        log("clan bot stopped:", repr(e))



if __name__ == "__main__":
    load_env()
    init_db()
    threading.Thread(target=bot_loop, daemon=True).start()
    threading.Thread(target=settle_loop, daemon=True).start()
    threading.Thread(target=run_clan_bot, daemon=True).start()
    srv = None
    for port in range(PORT, PORT + 10):
        try:
            srv = ThreadingHTTPServer(("0.0.0.0", port), H)
            break
        except OSError:
            continue
    if srv is None:
        raise SystemExit("هیچ پورتی آزاد نیست؛ پای‌دروید را کامل ببندید و دوباره باز کنید.")
    log("=== آماده است ===  در مرورگر بزنید:  http://localhost:%d" % srv.server_address[1])
    srv.serve_forever()