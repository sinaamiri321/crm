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
برای انتشار عمومی HTTPS و دیسک پایدار لازم است. پرداخت‌ها در نسخهٔ فعلی با رسید و تأیید دستی مدیر هستند.

## Android
پوشهٔ `android/` پوستهٔ Kotlin/WebView را دارد. مقدار `API_BASE_URL` را در GitHub repository variables به آدرس HTTPS سرور تنظیم و workflow را اجرا کنید.

## امنیت
توکن و شمارهٔ مدیر در سورس عمومی نیستند. توکن قبلاً افشاشده را باطل و جایگزین کنید. پیش از انتشار واقعی، ممیزی امنیتی، پشتیبان‌گیری و سیاست حریم خصوصی لازم است.
