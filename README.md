# CRM Messenger

پیام‌رسان فارسی CRM. بک‌اند Python/SQLite با رابط PWA تعبیه‌شده و کلاینت اندروید Kotlin.

## اجرا
Python 3.10+:
```bash
cp .env.example .env
python backend/app.py
```
سپس `http://127.0.0.1:8000` را باز کنید. مقادیر خصوصی را فقط در `.env` تنظیم کنید.

## Docker
```bash
cp .env.example .env
docker compose up -d --build
```
برای انتشار عمومی HTTPS و دیسک پایدار لازم است.

## Android
پوشهٔ `android/` پوستهٔ Kotlin/WebView را دارد. مقدار `API_BASE_URL` را در GitHub repository variables به آدرس HTTPS سرور تنظیم و workflow را اجرا کنید.

## پرداخت (کافه‌بازار)
خرید سکه و قابلیت‌ها با پرداخت درون‌برنامه‌ای بازار (Poolakey) انجام می‌شود؛ لینک دونیت حذف شده است.
در پنل بازار این محصولات را با همین شناسه بسازید (قیمت‌ها از `PACKS` و `ITEM_TOMAN` در `backend/app.py`):
- سکه: `coins_500`، `coins_1000`، `coins_5000`، `coins_10000`، `coins_20000`
- قابلیت: `item_shape`، `item_color`، `item_frame`، `item_status`، `item_custom`، `item_admin`

سرور امضای هر خرید را با `BAZAAR_RSA_KEY` بررسی می‌کند و هر `purchaseToken` فقط یک بار سکه می‌دهد (جدول `bazaar`).

## امضای APK (نسخهٔ تستی)
همه‌چیز برای تست آماده است و نیازی به تنظیم secret نیست: کلید تستی در `android/release-key.jks` (رمز `crmtest123`، alias: `crm-test`) و کلید عمومی بازار به‌صورت پیش‌فرض در پروژه قرار دارد.
برای انتشار نهایی: کلید خودتان را بسازید، secretهای `KEYSTORE_BASE64`، `KEYSTORE_PASSWORD`، `KEY_ALIAS` را بگذارید، `BAZAAR_RSA_KEY` را از پنل بازار عوض کنید و فایل keystore تستی را از مخزن حذف کنید.
برای آپدیت در بازار همیشه باید با همان کلید امضا کنید.

## امنیت
توکن و شمارهٔ مدیر در سورس عمومی نیستند. توکن قبلاً افشاشده را باطل و جایگزین کنید. پیش از انتشار واقعی، ممیزی امنیتی، پشتیبان‌گیری و سیاست حریم خصوصی لازم است.
