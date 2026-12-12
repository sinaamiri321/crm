"""CRM Messenger backend + embedded Persian PWA. Secrets are read from environment/.env/config.txt."""
import json, os, re, threading, time, urllib.error, urllib.request

HERE = os.environ.get("DATA_DIR") or (os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd())
os.makedirs(HERE, exist_ok=True)   # database + state live here (use a persistent disk!)
_lock = threading.Lock()

CONFIG = {   # مقدارهای محرمانه را در پنل هاست (Environment Variables) وارد کنید، نه اینجا
    "SOROUSH_BOT_TOKEN": "",
    "SOROUSH_API_BASE": "https://api.splus.ir",
    "SOROUSH_BOT_LINK": "https://splus.ir/Crmappbot",
    "PAY_LINK": "https://donito.me/crmapp",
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
:root{--bg:#f2f3f7;--card:#fff;--tx:#1c1c1e;--mut:#6f6f76;--line:#e3e3e8;--ac:#e91e63;--blue:#2d9cdb;box-sizing:border-box;padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#2b2b2d;--card:#38383a;--tx:#f2f2f2;--mut:#a3a3a8;--line:#4a4a4d;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#2b2b2d;--card:#38383a;--tx:#f2f2f2;--mut:#a3a3a8;--line:#4a4a4d;color-scheme:dark}
html,body{height:100%;margin:0}
body{background:var(--bg);color:var(--tx);font-family:Vazirmatn,Tahoma,sans-serif;font-size:15px}
#app{position:relative;height:100%;display:flex;flex-direction:column;max-width:520px;margin:auto}
header{display:flex;align-items:center;justify-content:space-between;padding:12px 16px;background:var(--card);border-bottom:1px solid var(--line)}
.cr-th header{background:linear-gradient(90deg,#111,#3b2d00);color:#ffd54f;border:0}
main{flex:1;overflow-y:auto}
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
.login{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;padding:24px;text-align:center}
.login .btn{width:100%;max-width:300px}
.logo{color:var(--tx)}.logo svg{width:90px;height:90px}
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
const API=''; // آدرس سرور پایتون؛ خالی = حالت نمایشی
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
const RES=/(ادمین|سازنده|مدیر|پشتیبان|admin|creator|support)/i;
const now=Date.now();
const BOT={name:'ربات',user:'help_bot',shape:'circle',color:'',frame:'',status:'🤖 ربات',stars:5};
const dflt={logged:false,coins:0,phone:'',code:Math.random().toString(36).slice(2,8),dn:'',un:'',bio:'',bd:'',bdShow:false,photo:'',lastDaily:'',invites:0,theme:'',creator:false,own:{},
 cf:{name:'',img:'',status:'none'},sel:{shape:'circle',color:'def',frame:'none',status:'none',font:'def'},
 chats:[{id:'pub',name:'گپ عمومی',pin:1,verified:1,unread:12},{id:'saved',name:'پیام‌های ذخیره‌شده',unread:0},{id:'bot',name:'ربات راهنما',unread:3}],
 msgs:{pub:[{s:{name:'سارا',user:'sara_v',shape:'hex',color:'#ef6c00',frame:'f-neon',status:'🥷 نینجا',admin:1,stars:5},t:'به گپ عمومی خوش آمدید 👋',ts:now-3600000},{s:{name:'امیر',user:'amir_k',shape:'circle',color:'',frame:'',status:'',stars:4},t:'سلام بچه‌ها',ts:now-120000}],saved:[],bot:[{s:BOT,t:'سلام! از فروشگاه با سکه آیتم بخر.',ts:now-60000}]}};
function load(){try{return JSON.parse(localStorage.getItem('msgr2'))}catch(e){return null}}
function save(){try{localStorage.setItem('msgr2',JSON.stringify(S))}catch(e){toast('حافظه پر است؛ عکس کوچک‌تری انتخاب کنید')}}
let S=Object.assign({},dflt,load()||{});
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
 if(!S.logged){loginView();if(API&&pend()){const m=$('#lmsg');if(m)m.innerHTML='در حال بررسی ورود… <button class="btn b2 sm" onclick="checkLogin()">ادامه</button>';startPoll();checkLogin()}return}
 if(V.view)return rViews();
 if(V.edit)return editView();
 if(V.chat)return chatView();
 mainView();
}
// ---------- ورود ----------
function loginView(){
 $('#app').innerHTML=`<div class="login"><div class="logo">${ICON.logo}<div style="font-weight:700;letter-spacing:4px">CRM</div></div><h1 style="margin:6px 0">پیام‌رسان CRM</h1>
 <p class="mut">برای ورود، شمارهٔ خود را با سروش+ تأیید کنید</p>
 <button class="btn" onclick="loginBot('soroush')">ورود با سروش+</button>
 <p class="mut small" id="lmsg">${API?'':'حالت نمایشی: سرور وصل نیست و ورود فقط آزمایشی است'}</p></div>`;
}
const pend=()=>{try{return localStorage.getItem('pend')}catch(e){return null}};
const setPend=t=>{try{t?localStorage.setItem('pend',t):localStorage.removeItem('pend')}catch(e){}};
let pollT=null;
async function checkLogin(){
 const tk=pend();if(!tk||S.logged)return;
 const m=$('#lmsg');
 try{
  const s=await(await fetch(API+'/auth/bot/status/'+tk)).json();
  if(s.status==='done'){clearInterval(pollT);setPend('');S.tok=s.session;applyUser(s.user);S.logged=true;done()}
  else if(s.status==='expired'){clearInterval(pollT);setPend('');if(m)m.textContent='لینک منقضی شد، دوباره تلاش کنید'}
 }catch(e){if(m)m.textContent='اتصال به سرور برقرار نیست؛ پای‌دروید باید باز و روشن باشد'}
}
function startPoll(){clearInterval(pollT);pollT=setInterval(checkLogin,2000)}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)checkLogin()});
window.addEventListener('focus',checkLogin);
async function loginBot(p){
 if(!API){S.logged=true;return done()}
 const m=$('#lmsg');
 try{
  const r=await(await fetch(API+'/auth/bot/start',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider:p})})).json();
  setPend(r.token);
  m.innerHTML=`<a class="btn" style="display:inline-block;text-decoration:none" href="${esc(r.link)}" target="_blank" rel="noopener">باز کردن ربات سروش+</a><br>اگر ربات کد خواست، این کد را بفرستید:<br><b dir="ltr" style="font-size:34px;letter-spacing:6px">${esc(r.code)}</b><br>بعد از تأیید شماره برگردید؛ ورود خودکار انجام می‌شود.<br><button class="btn b2 sm" onclick="checkLogin()">تأیید کردم؛ ادامه</button>`;
  startPoll();
 }catch(e){m.textContent='خطا در اتصال به سرور'}
}
function done(){save();render()}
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
 <div class="mut small">🪙 ${fa(PRICE[t])} سکه · یا ${fa(TOM[t]/1000)} هزار تومان</div>
 ${own?`<button class="btn b2" onclick="go('me')">انتخاب از پروفایل ←</button>`:`<button class="btn" onclick="buy('${t}')">خرید با سکه</button>${API?`<button class="btn b2" onclick="openPayItem('${t}')">پرداخت با لینک دونیت</button>`:''}`}</div>`;
}
function shopTab(){
 $('#main').innerHTML=`<div class="pad"><div class="grid">${['shape','color','frame','status','custom','admin'].map(pcard).join('')}</div>
 <h3>خرید سکه</h3><div class="grid">${PACKS.map(p=>`<div class="card">${WARN}${p[2]?`<div class="pill" style="color:var(--ac);font-weight:700">${p[2]}</div>`:''}<div class="pv" style="font-size:30px">🪙</div><b>${fa(p[0])} سکه</b><div class="mut small">${fa(p[1]/1000)} هزار تومان</div><button class="btn b2" onclick="packClick(${p[0]})">خرید</button></div>`).join('')}</div></div>`;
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
function applyUser(u){if(u.coins!==undefined){S.coins=u.coins;S.own=u.owned||{};S.icode=u.icode;S.invited=u.invited||0;S.pending=u.pending||0;S.usedCode=!!u.used_code}S.uid=u.id;S.dn=u.name;S.un=u.username;S.bio=u.bio||'';S.photo=u.img||'';S.phone=u.phone||S.phone;S.creator=!!u.creator;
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
 if(V.view==='pay')return payView();
 if(V.view==='payadm')return payAdmView();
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
// ---------- خرید سکه با لینک پرداخت (تأیید دستی توسط سازنده) ----------
const WARN='<div class="warn">❌ فقط به قیمت محصول دونیت کنید ❌<br>قیمت‌های متفرقه مسدود می‌شوند ❌</div>';
const stFa={pending:'⏳ در انتظار بررسی',ok:'✅ تأیید شد',rej:'❌ رد شد'};
function packClick(c){API?openPay(c):toast('خرید سکه فقط در حالت واقعی فعال است')}
async function openPay(c){const j=await api('/api/pay/info');if(!j)return;R.pay=j;R.pack=c;R.item='';V.view='pay';render()}
async function openPayItem(t){const j=await api('/api/pay/info');if(!j)return;R.pay=j;R.pack=0;R.item=t;V.view='pay';render()}
async function payView(){
 const it=R.item||'',p=it?{coins:0,toman:TOM[it],name:LBL[it]}:(R.pay.packs.find(x=>x.coins===R.pack)||R.pay.packs[0]);
 $('#app').innerHTML=`<header><button class="bk" onclick="V.view=null;render()">→</button><b>${it?'خرید '+esc(p.name):'خرید سکه'}</b></header>
 <main><div class="pad"><div class="card">${WARN}<b>${it?esc(p.name):fa(p.coins)+' سکه'} · ${fa(p.toman)} تومان</b></div>
 ${R.pay.link?`<div class="card">۱) مبلغ <b>${fa(p.toman)}</b> تومان را از این لینک پرداخت کنید:<br><a class="btn" style="display:inline-block;text-decoration:none" href="${esc(R.pay.link)}" target="_blank" rel="noopener">رفتن به صفحه‌ی پرداخت</a></div>`:'<div class="card mut">لینک پرداخت هنوز تنظیم نشده است.</div>'}
 <div class="card">۲) بعد از پرداخت، مبلغ و کد پیگیری را بنویسید:<div class="fld">مبلغ پرداختی (تومان)<input id="pa2" inputmode="numeric" dir="ltr" placeholder="${p.toman}"></div><div class="fld"><input id="pr" dir="ltr" maxlength="40" placeholder="کد پیگیری"></div>
 <button class="btn" onclick="paySubmit(${p.coins},'${it}')">ثبت درخواست</button><p class="mut small">بعد از بررسی و تأیید مدیر، ${it?'قابلیت برای شما فعال می‌شود':'سکه‌ها به حساب شما اضافه می‌شود'}.</p></div>
 <h3>درخواست‌های من</h3><div id="pm"></div></div></main>`;
 const l=await api('/api/pay/mine'),el=$('#pm');if(!l||!el)return;
 el.innerHTML=l.map(r=>`<div class="card" style="text-align:right"><b>${r.item?esc(LBL[r.item]||r.item):fa(r.coins)+' سکه'}</b> · <span class="mut small" dir="ltr">${esc(r.ref)}</span><br>${stFa[r.status]||esc(r.status)}</div>`).join('')||'<p class="mut c">درخواستی ندارید</p>';
}
async function paySubmit(c,it){const j=await api('/api/pay/submit',{pack:c,item:it||'',ref:$('#pr').value,amount:$('#pa2').value});if(j){toast('درخواست ثبت شد؛ منتظر تأیید بمانید');payView()}}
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
if(API&&S.tok&&S.logged)api('/api/me').then(j=>{if(j){applyUser(j);render()}});
</script>
</body>
</html>
"""


# ======================= server + database + login bot =======================
import base64, secrets, sqlite3, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.getenv("PORT") or os.getenv("SERVER_PORT") or 8000)
TTL = 300                                   # login lifetime (seconds)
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
CREATE TABLE IF NOT EXISTS badlist(uid INTEGER PRIMARY KEY, note TEXT DEFAULT '', ban INTEGER DEFAULT 0, ts REAL);
CREATE TABLE IF NOT EXISTS reads(chat INTEGER, uid INTEGER, last INTEGER, PRIMARY KEY(chat,uid));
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
                             ("users", "cf_ok INTEGER DEFAULT 0"), ("payreq", "item TEXT DEFAULT ''")):
                try:
                    DB.execute("ALTER TABLE %s ADD COLUMN %s" % (t_, col_))
                    DB.commit()
                except sqlite3.OperationalError:
                    pass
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
    return d


def blocked(a, b):
    return bool(q("SELECT 1 FROM blocks WHERE uid=? AND bid=?", (a, b), one=True))


def make_user(phone, name, uname):
    creator = 1 if phone == norm_phone(os.getenv("CREATOR_PHONE")) else 0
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