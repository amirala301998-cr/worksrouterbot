import os
from flask import request, jsonify
from openai import OpenAI
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
import psycopg

from flask import Flask, request, jsonify
from openai import OpenAI
from psycopg.rows import dict_row


# =========================
# CONFIGURATION
# =========================

app = Flask(__name__)

def generate_image(prompt):
    api_key = os.environ.get("IMAGE_API_KEY")
    model = os.environ.get("IMAGE_MODEL", "gpt-image-2.5")

    if not api_key:
        raise Exception("WorksRouter API key is missing")

    client = OpenAI(
        base_url="https://api.worksrouter.com/v1",
        api_key=api_key,
    )

    response = client.images.generate(
        model=model,
        prompt=prompt,
    )

    if not response.data:
        raise Exception("Image generation returned no result")

    image = response.data[0]

    if image.url:
        return image.url

    if image.b64_json:
        import base64
        return base64.b64decode(image.b64_json)

    raise Exception("No image URL or image data returned")

def handle_image_command(chat_id, user_id, prompt):
    if not prompt.strip():
        send_message(
            chat_id,
            "اكتب وصف الصورة بعد الأمر.\nمثال:\n/image قطة في الفضاء"
        )
        return

    try:
        send_message(chat_id, "🎨 جارٍ إنشاء الصورة، انتظر قليلاً...")

        result = generate_image(prompt)

        if isinstance(result, bytes):
            import base64
            import requests

            response = requests.post(
                f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendPhoto",
                data={"chat_id": chat_id},
                files={"photo": ("image.png", result, "image/png")},
                timeout=120
            )
        else:
            import requests

            response = requests.post(
                f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendPhoto",
                data={
                    "chat_id": chat_id,
                    "photo": result
                },
                timeout=120
            )

        response.raise_for_status()

    except Exception as e:
        send_message(chat_id, f"❌ فشل إنشاء الصورة: {str(e)}")

@app.route("/test-image", methods=["GET"])
def test_image():
    # التحقق من كلمة السر
    secret = os.environ.get("IMAGE_TEST_SECRET")
    
    if request.args.get("key") != secret or not secret:
        return jsonify({"error": "Unauthorized"}), 401

    api_key = os.environ.get("IMAGE_API_KEY")
    model = os.environ.get("IMAGE_MODEL", "gpt-image-2.5")

    print("IMAGE_API_KEY loaded:", bool(api_key))
    print("IMAGE_MODEL:", model)

    if not api_key:
        return jsonify({"error": "IMAGE_API_KEY is missing"}), 500

    try:
        client = OpenAI(
            base_url="https://api.worksrouter.com/v1",
            api_key=api_key,
        )

        response = client.images.generate(
            model=model,
            prompt="A beautiful futuristic city at night, cinematic lighting",
        )

        image_url = response.data[0].url

        return jsonify({
            "status": "success",
            "model": model,
            "image_url": image_url
        })

    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
WORKSROUTER_KEY = os.getenv("WORKSROUTER_API_KEY")
MODEL_ID = os.getenv("WORKSROUTER_MODEL")
DATABASE_URL = os.getenv("DATABASE_URL")

ADMIN_USER_ID = int(os.getenv("ADMIN_USER_ID", "5382176499"))

CHANNEL_USERNAME = "@abkaich"
CHANNEL_URL = "https://t.me/abkaich"

DAILY_POINTS = 10
REFERRAL_POINTS = 50
QUESTION_COST = 1

# أسعار الباقات بالنجوم
PACKAGES = {
    "basic": {
        "name": "Basic",
        "points": 500,
        "stars": int(os.getenv("BASIC_STARS", "50"))
    },
    "pro": {
        "name": "Pro",
        "points": 2000,
        "stars": int(os.getenv("PRO_STARS", "150"))
    },
    "premium": {
        "name": "Premium",
        "points": 5000,
        "stars": int(os.getenv("PREMIUM_STARS", "300"))
    }
}

TELEGRAM_URL = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

client = OpenAI(
    api_key=WORKSROUTER_KEY,
    base_url="https://api.worksrouter.com/v1"
) if WORKSROUTER_KEY else None

ALGERIA_TZ = ZoneInfo("Africa/Algiers")


# =========================
# DATABASE
# =========================

def db():
    return psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row
    )


def init_db():
    with db() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                balance INTEGER NOT NULL DEFAULT 0,
                referrer_id BIGINT,
                referral_paid BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                amount INTEGER NOT NULL,
                transaction_type TEXT NOT NULL,
                description TEXT,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS claims (
                user_id BIGINT NOT NULL,
                claim_date DATE NOT NULL,
                PRIMARY KEY (user_id, claim_date)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS processed_updates (
                update_id BIGINT PRIMARY KEY,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                telegram_charge_id TEXT PRIMARY KEY,
                user_id BIGINT NOT NULL,
                package_name TEXT NOT NULL,
                points INTEGER NOT NULL,
                stars INTEGER NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)


def ensure_user(user_id, username=None, first_name=None, referrer_id=None):
    with db() as conn:

        existing = conn.execute(
            "SELECT user_id FROM users WHERE user_id = %s",
            (user_id,)
        ).fetchone()

        if existing:
            conn.execute("""
                UPDATE users
                SET username = %s, first_name = %s
                WHERE user_id = %s
            """, (username, first_name, user_id))

            return False

        if referrer_id == user_id:
            referrer_id = None

        if referrer_id:
            referrer = conn.execute(
                "SELECT user_id FROM users WHERE user_id = %s",
                (referrer_id,)
            ).fetchone()

            if not referrer:
                referrer_id = None

        conn.execute("""
            INSERT INTO users
                (user_id, username, first_name, referrer_id)
            VALUES (%s, %s, %s, %s)
        """, (user_id, username, first_name, referrer_id))

        return True


def get_balance(user_id):
    with db() as conn:
        row = conn.execute(
            "SELECT balance FROM users WHERE user_id = %s",
            (user_id,)
        ).fetchone()

        return row["balance"] if row else 0


def add_points(user_id, amount, description, transaction_type="credit"):
    with db() as conn:

        conn.execute("""
            UPDATE users
            SET balance = balance + %s
            WHERE user_id = %s
        """, (amount, user_id))

        conn.execute("""
            INSERT INTO transactions
                (user_id, amount, transaction_type, description)
            VALUES (%s, %s, %s, %s)
        """, (user_id, amount, transaction_type, description))


def deduct_point(user_id):
    with db() as conn:

        result = conn.execute("""
            UPDATE users
            SET balance = balance - %s
            WHERE user_id = %s AND balance >= %s
            RETURNING balance
        """, (QUESTION_COST, user_id, QUESTION_COST)).fetchone()

        if not result:
            return False

        conn.execute("""
            INSERT INTO transactions
                (user_id, amount, transaction_type, description)
            VALUES (%s, %s, 'usage', 'AI question')
        """, (user_id, -QUESTION_COST))

        return True


def refund_point(user_id):
    add_points(
        user_id,
        QUESTION_COST,
        "Refund after failed AI request",
        "refund"
    )


# =========================
# TELEGRAM
# =========================

def telegram(method, payload=None):
    response = requests.post(
        f"{TELEGRAM_URL}/{method}",
        json=payload or {},
        timeout=30
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram error"))

    return result.get("result")


def send_message(chat_id, text, keyboard=None):
    payload = {
        "chat_id": chat_id,
        "text": text
    }

    if keyboard:
        payload["reply_markup"] = keyboard

    telegram("sendMessage", payload)


def main_keyboard():
    return {
        "keyboard": [
            [{"text": "🎁 Claim"}, {"text": "💰 Balance"}],
            [{"text": "👥 Invite"}, {"text": "⭐ Packages"}],
            [{"text": "📊 Usage"}, {"text": "❓ Help"}]
        ],
        "resize_keyboard": True
    }


def subscription_keyboard():
    return {
        "inline_keyboard": [
            [
                {
                    "text": "📢 Subscribe to channel",
                    "url": CHANNEL_URL
                }
            ],
            [
                {
                    "text": "✅ Verify subscription",
                    "callback_data": "check_subscription"
                }
            ]
        ]
    }


def is_subscribed(user_id):
    try:
        member = telegram("getChatMember", {
            "chat_id": CHANNEL_USERNAME,
            "user_id": user_id
        })

        status = member.get("status")

        if status in ("creator", "administrator", "member"):
            return True

        if status == "restricted":
            return member.get("is_member", False)

        return False

    except Exception:
        logger.exception("Subscription verification failed")
        return False


def require_subscription(chat_id):
    send_message(
        chat_id,
        "🔒 يجب الاشتراك في قناتنا الرسمية أولاً لاستخدام البوت.\n\n"
        "اشترك في القناة ثم اضغط على زر التحقق.",
        subscription_keyboard()
    )


# =========================
# REFERRALS
# =========================

def reward_referrer(user_id):
    with db() as conn:

        user = conn.execute("""
            SELECT referrer_id, referral_paid
            FROM users
            WHERE user_id = %s
            FOR UPDATE
        """, (user_id,)).fetchone()

        if not user:
            return

        referrer_id = user["referrer_id"]

        if not referrer_id or user["referral_paid"]:
            return

        conn.execute("""
            UPDATE users
            SET balance = balance + %s
            WHERE user_id = %s
        """, (REFERRAL_POINTS, referrer_id))

        conn.execute("""
            INSERT INTO transactions
                (user_id, amount, transaction_type, description)
            VALUES (%s, %s, 'referral', %s)
        """, (
            referrer_id,
            REFERRAL_POINTS,
            f"Successful referral: {user_id}"
        ))

        conn.execute("""
            UPDATE users
            SET referral_paid = TRUE
            WHERE user_id = %s
        """, (user_id,))


# =========================
# DAILY CLAIM
# =========================

def claim_daily(user_id):
    today = datetime.now(ALGERIA_TZ).date()

    with db() as conn:

        result = conn.execute("""
            INSERT INTO claims (user_id, claim_date)
            VALUES (%s, %s)
            ON CONFLICT DO NOTHING
            RETURNING user_id
        """, (user_id, today)).fetchone()

        if not result:
            return False

        conn.execute("""
            UPDATE users
            SET balance = balance + %s
            WHERE user_id = %s
        """, (DAILY_POINTS, user_id))

        conn.execute("""
            INSERT INTO transactions
                (user_id, amount, transaction_type, description)
            VALUES (%s, %s, 'daily_claim', 'Daily claim')
        """, (user_id, DAILY_POINTS))

        return True


# =========================
# AI
# =========================

def ask_ai(message):
    if not client:
        raise RuntimeError("WorksRouter API key missing")

    if not MODEL_ID:
        raise RuntimeError("Model ID missing")

    response = client.chat.completions.create(
        model=MODEL_ID,
        messages=[
            {
                "role": "system",
                "content": (
                    "أنت مساعد ذكاء اصطناعي ذكي وودود. "
                    "أجب باللغة العربية بوضوح ودقة."
                )
            },
            {
                "role": "user",
                "content": message
            }
        ],
        stream=False
    )

    return response.choices[0].message.content


# =========================
# PACKAGES & PAYMENTS
# =========================

def show_packages(chat_id):
    text = "⭐ باقات النقاط\n\n"

    for key, package in PACKAGES.items():
        text += (
            f"📦 {package['name']}\n"
            f"النقاط: {package['points']}\n"
            f"السعر: {package['stars']} ⭐\n\n"
        )

    keyboard = {
        "inline_keyboard": [
            [
                {
                    "text": f"شراء {p['name']} - {p['stars']} ⭐",
                    "callback_data": f"buy_{key}"
                }
            ]
            for key, p in PACKAGES.items()
        ]
    }

    send_message(chat_id, text, keyboard)


def send_package_invoice(chat_id, user_id, package_key):
    package = PACKAGES.get(package_key)

    if not package:
        return

    telegram("sendInvoice", {
        "chat_id": chat_id,
        "title": f"{package['name']} Package",
        "description": f"الحصول على {package['points']} نقطة",
        "payload": json.dumps({
            "user_id": user_id,
            "package": package_key
        }),
        "currency": "XTR",
        "prices": [
            {
                "label": package["name"],
                "amount": package["stars"]
            }
        ],
        "provider_token": ""
    })


def handle_pre_checkout(query):
    telegram("answerPreCheckoutQuery", {
        "pre_checkout_query_id": query["id"],
        "ok": True
    })


def handle_successful_payment(message):
    payment = message.get("successful_payment", {})
    user_id = message["from"]["id"]

    charge_id = payment.get("telegram_payment_charge_id")
    currency = payment.get("currency")
    total_amount = payment.get("total_amount")

    if currency != "XTR" or not charge_id:
        return

    try:
        payload = json.loads(payment.get("invoice_payload", "{}"))
        package_key = payload.get("package")

        package = PACKAGES.get(package_key)

        if not package:
            return

        if payload.get("user_id") != user_id:
            return

        if total_amount != package["stars"]:
            return

        with db() as conn:

            inserted = conn.execute("""
                INSERT INTO payments
                    (telegram_charge_id, user_id, package_name, points, stars)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING
                RETURNING telegram_charge_id
            """, (
                charge_id,
                user_id,
                package_key,
                package["points"],
                package["stars"]
            )).fetchone()

            if not inserted:
                return

            conn.execute("""
                UPDATE users
                SET balance = balance + %s
                WHERE user_id = %s
            """, (package["points"], user_id))

            conn.execute("""
                INSERT INTO transactions
                    (user_id, amount, transaction_type, description)
                VALUES (%s, %s, 'purchase', %s)
            """, (
                user_id,
                package["points"],
                f"Purchased {package['name']}"
            ))

        send_message(
            message["chat"]["id"],
            f"✅ تم الدفع بنجاح!\n"
            f"أضيفت {package['points']} نقطة إلى رصيدك."
        )

    except Exception:
        logger.exception("Payment processing failed")


# =========================
# USER COMMANDS
# =========================

def handle_start(message):
    user = message["from"]
    user_id = user["id"]

    args = message.get("text", "").split(maxsplit=1)

    referrer_id = None

    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            referrer_id = int(args[1][4:])
        except ValueError:
            pass

    ensure_user(
        user_id,
        user.get("username"),
        user.get("first_name"),
        referrer_id
    )

    if not is_subscribed(user_id):
        require_subscription(message["chat"]["id"])
        return

    reward_referrer(user_id)

    send_message(
        message["chat"]["id"],
        "مرحباً بك! 🤖\n\n"
        "أنا مساعدك الذكي.\n"
        "استخدم الأزرار للحصول على النقاط وإدارة حسابك.",
        main_keyboard()
    )


def handle_claim(chat_id, user_id):
    if claim_daily(user_id):
        send_message(
            chat_id,
            f"🎉 حصلت على {DAILY_POINTS} نقاط مجانية!\n"
            f"رصيدك الحالي: {get_balance(user_id)}",
            main_keyboard()
        )
    else:
        send_message(
            chat_id,
            "⏳ لقد استلمت نقاط اليوم بالفعل.\n"
            "عد غداً للحصول على 10 نقاط جديدة."
        )


def handle_balance(chat_id, user_id):
    send_message(
        chat_id,
        f"💰 رصيدك الحالي: {get_balance(user_id)} نقطة."
    )


def handle_invite(chat_id, user_id):
    bot_info = telegram("getMe")
    bot_username = bot_info["username"]

    link = f"https://t.me/{bot_username}?start=ref_{user_id}"

    send_message(
        chat_id,
        "👥 ادعُ أصدقاءك إلى البوت!\n\n"
        "تحصل على 50 نقطة عن كل مستخدم جديد يدخل عبر رابطك "
        "ويشترك في القناة الرسمية.\n\n"
        f"🔗 رابط دعوتك:\n{link}"
    )


def handle_usage(chat_id, user_id):
    with db() as conn:
        rows = conn.execute("""
            SELECT amount, transaction_type, description, created_at
            FROM transactions
            WHERE user_id = %s
            ORDER BY id DESC
            LIMIT 10
        """, (user_id,)).fetchall()

    if not rows:
        send_message(chat_id, "لا توجد عمليات مسجلة حتى الآن.")
        return

    text = "📊 آخر عمليات حسابك:\n\n"

    for row in rows:
        text += (
            f"• {row['description'] or row['transaction_type']}: "
            f"{row['amount']:+d} نقطة\n"
        )

    send_message(chat_id, text)


def handle_admin(chat_id, user_id, text):
    if user_id != ADMIN_USER_ID:
        return False

    parts = text.split()

    if parts[0] == "/addpoints" and len(parts) == 3:
        try:
            target_id = int(parts[1])
            amount = int(parts[2])

            if amount <= 0:
                raise ValueError()

            ensure_user(target_id)
            add_points(
                target_id,
                amount,
                "Admin points addition",
                "admin_credit"
            )

            send_message(
                chat_id,
                f"✅ تمت إضافة {amount} نقطة للمستخدم {target_id}."
            )

        except ValueError:
            send_message(
                chat_id,
                "الاستخدام الصحيح:\n/addpoints USER_ID AMOUNT"
            )

        return True

    if parts[0] == "/users":
        with db() as conn:
            row = conn.execute("""
                SELECT COUNT(*) AS total,
                       COALESCE(SUM(balance), 0) AS points
                FROM users
            """).fetchone()

        send_message(
            chat_id,
            f"👥 عدد المستخدمين: {row['total']}\n"
            f"💰 مجموع النقاط: {row['points']}"
        )

        return True

    return False


# =========================
# MESSAGE HANDLER
# =========================

def handle_message(message):
    user = message.get("from", {})
    chat = message.get("chat", {})
    user_id = user.get("id")
    chat_id = chat.get("id")

    text = message.get("text", "").strip()

    if not user_id or not chat_id or not text:
        return

    if text.startswith("/start"):
        handle_start(message)
        return

    ensure_user(
        user_id,
        user.get("username"),
        user.get("first_name")
    )

    if not is_subscribed(user_id):
        require_subscription(chat_id)
        return

    reward_referrer(user_id)

    if text.startswith("/image"):
        prompt = text[len("/image"):].strip()
        handle_image_command(chat_id, user_id, prompt)
        return

    if text.startswith("/"):
        if handle_admin(chat_id, user_id, text):
            return

    if text in ("/claim", "🎁 Claim"):
        handle_claim(chat_id, user_id)
        return

    if text in ("/balance", "💰 Balance"):
        handle_balance(chat_id, user_id)
        return

    if text in ("/invite", "👥 Invite"):
        handle_invite(chat_id, user_id)
        return

    if text in ("/usage", "📊 Usage"):
        handle_usage(chat_id, user_id)
        return

    if text in ("/packages", "⭐ Packages"):
        show_packages(chat_id)
        return

    if text in ("/help", "❓ Help"):
        send_message(
            chat_id,
            "الأوامر المتاحة:\n\n"
            "/claim - استلام النقاط اليومية\n"
            "/balance - معرفة رصيدك\n"
            "/invite - دعوة الأصدقاء\n"
            "/packages - شراء النقاط\n"
            "/usage - سجل العمليات"
        )
        return

    if get_balance(user_id) < QUESTION_COST:
        send_message(
            chat_id,
            "❌ رصيدك غير كافٍ.\n\n"
            "يمكنك الحصول على نقاط عبر Claim أو دعوة الأصدقاء "
            "أو شراء إحدى الباقات.",
            main_keyboard()
        )
        return

    if not deduct_point(user_id):
        send_message(chat_id, "رصيدك غير كافٍ.")
        return

    try:
        telegram("sendChatAction", {
            "chat_id": chat_id,
            "action": "typing"
        })

        answer = ask_ai(text)

        send_message(chat_id, answer or "لم أتمكن من إنشاء إجابة.")

    except Exception:
        logger.exception("AI request failed")
        refund_point(user_id)

        send_message(
            chat_id,
            "حدث خطأ أثناء الاتصال بالذكاء الاصطناعي. "
            "تمت إعادة النقطة إلى رصيدك."
        )


# =========================
# CALLBACK HANDLER
# =========================

def handle_callback(callback):
    data = callback.get("data", "")
    user_id = callback["from"]["id"]
    chat_id = callback["message"]["chat"]["id"]

    telegram("answerCallbackQuery", {
        "callback_query_id": callback["id"]
    })

    if data == "check_subscription":

        if not is_subscribed(user_id):
            send_message(
                chat_id,
                "❌ لم يتم العثور على اشتراكك بعد. "
                "اشترك ثم حاول مجدداً."
            )
            return

        reward_referrer(user_id)

        send_message(
            chat_id,
            "✅ تم التحقق من اشتراكك بنجاح!\n"
            "مرحباً بك في البوت.",
            main_keyboard()
        )
        return

    if data.startswith("buy_"):

        if not is_subscribed(user_id):
            require_subscription(chat_id)
            return

        package_key = data[4:]

        if package_key not in PACKAGES:
            return

        send_package_invoice(chat_id, user_id, package_key)


# =========================
# FLASK ROUTES
# =========================

@app.route("/", methods=["GET"])
def home():
    return jsonify({
        "status": "online",
        "bot": "Telegram AI Assistant"
    })


@app.route("/health", methods=["GET"])
def health():
    database_ok = False

    try:
        with db() as conn:
            conn.execute("SELECT 1")
            database_ok = True
    except Exception:
        logger.exception("Database health check failed")

    return jsonify({
        "status": "ok" if database_ok else "error",
        "database": database_ok,
        "telegram_configured": bool(TELEGRAM_TOKEN),
        "worksrouter_configured": bool(WORKSROUTER_KEY),
        "model_configured": bool(MODEL_ID)
    })


@app.route("/telegram/webhook", methods=["POST"])
def webhook():
    data = request.get_json(silent=True) or {}

    update_id = data.get("update_id")

    if update_id is not None:
        try:
            with db() as conn:
                result = conn.execute("""
                    INSERT INTO processed_updates (update_id)
                    VALUES (%s)
                    ON CONFLICT DO NOTHING
                    RETURNING update_id
                """, (update_id,)).fetchone()

                if not result:
                    return jsonify({"ok": True})

        except Exception:
            logger.exception("Update registration failed")
            return jsonify({"ok": False}), 500

    try:
        if "message" in data:
            message = data["message"]

            if "successful_payment" in message:
                handle_successful_payment(message)
            else:
                handle_message(message)

        elif "callback_query" in data:
            handle_callback(data["callback_query"])

        elif "pre_checkout_query" in data:
            handle_pre_checkout(data["pre_checkout_query"])

    except Exception:
        logger.exception("Webhook processing failed")

    return jsonify({"ok": True})


# =========================
# STARTUP
# =========================

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is missing")

if not TELEGRAM_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN is missing")

init_db()


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 10000))
            )
