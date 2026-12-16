import os
import logging
import requests

from flask import Flask, request, jsonify
from openai import OpenAI

app = Flask(__name__)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
WORKSROUTER_KEY = os.getenv("WORKSROUTER_API_KEY")
MODEL_ID = os.getenv("WORKSROUTER_MODEL")

TELEGRAM_URL = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

client = OpenAI(
    api_key=WORKSROUTER_KEY,
    base_url="https://api.worksrouter.com/v1"
) if WORKSROUTER_KEY else None


def send_message(chat_id, text):
    url = f"{TELEGRAM_URL}/sendMessage"

    requests.post(
        url,
        json={
            "chat_id": chat_id,
            "text": text[:4000]
        },
        timeout=20
    ).raise_for_status()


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


@app.route("/", methods=["GET"])
def home():
    return jsonify({
        "status": "online",
        "bot": "Telegram AI Assistant"
    })


@app.route("/telegram/webhook", methods=["POST"])
def webhook():

    data = request.get_json(silent=True) or {}

    message = data.get("message", {})
    chat = message.get("chat", {})
    chat_id = chat.get("id")
    text = message.get("text", "").strip()

    if not chat_id or not text:
        return jsonify({"ok": True})

    try:

        if text == "/start":
            send_message(
                chat_id,
                "مرحباً بك! أنا مساعدك الذكي. كيف يمكنني مساعدتك؟"
            )
            return jsonify({"ok": True})

        if text == "/help":
            send_message(
                chat_id,
                "أرسل أي سؤال وسأحاول الإجابة عنه."
            )
            return jsonify({"ok": True})

        send_message(chat_id, "⏳ أفكر في إجابتك...")

        answer = ask_ai(text)

        send_message(chat_id, answer)

    except Exception:
        logger.exception("AI request failed")

        send_message(
            chat_id,
            "حدث خطأ أثناء الاتصال بالذكاء الاصطناعي. يرجى المحاولة مرة أخرى."
        )

    return jsonify({"ok": True})


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "telegram_configured": bool(TELEGRAM_TOKEN),
        "worksrouter_configured": bool(WORKSROUTER_KEY),
        "model_configured": bool(MODEL_ID)
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 10000)))
