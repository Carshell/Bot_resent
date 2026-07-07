import json
import logging
import os
import re
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

(
    FULL_NAME,
    PHONE,
    EMAIL,
    WORKPLACE,
    COMBAT,
) = range(5)

COMBAT_YES = "combat_yes"
COMBAT_NO = "combat_no"

ADMINS_FILE = Path(os.environ.get("ADMINS_FILE", "data/admins.json"))

EMAIL_PATTERN = re.compile(
    r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
)
FULL_NAME_PATTERN = re.compile(
    r"^[\w\s\-'’.ґєіїҐЄІЇа-яА-ЯёЁ]+$"
)


def is_valid_full_name(name: str) -> bool:
    name = " ".join(name.split())
    if len(name) < 5:
        return False
    if len(name.split()) < 2:
        return False
    return bool(FULL_NAME_PATTERN.fullmatch(name))


def load_admins() -> list[int]:
    if not ADMINS_FILE.exists():
        return []

    with ADMINS_FILE.open(encoding="utf-8") as file:
        data = json.load(file)

    return [int(admin_id) for admin_id in data.get("admins", [])]


def save_admins(admins: list[int]) -> None:
    ADMINS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with ADMINS_FILE.open("w", encoding="utf-8") as file:
        json.dump({"admins": admins}, file, ensure_ascii=False, indent=2)


def ensure_initial_admin() -> list[int]:
    admins = load_admins()
    if admins:
        return admins

    initial_admin = os.environ.get("TARGET_USER_ID")
    if not initial_admin:
        raise RuntimeError("TARGET_USER_ID environment variable is required")

    admins = [int(initial_admin)]
    save_admins(admins)
    return admins


def is_admin(user_id: int) -> bool:
    return user_id in load_admins()


def add_admin(user_id: int) -> bool:
    admins = load_admins()
    if user_id in admins:
        return False

    admins.append(user_id)
    save_admins(admins)
    return True


async def resolve_admin_target(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> tuple[int | None, str | None]:
    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        user = update.message.reply_to_message.from_user
        return user.id, user.username

    if not context.args:
        return None, None

    argument = context.args[0].strip()
    if argument.lstrip("-").isdigit():
        return int(argument), None

    username = argument.lstrip("@")
    try:
        chat = await context.bot.get_chat(f"@{username}")
        return chat.id, chat.username or username
    except TelegramError:
        return None, username


def is_valid_email(email: str) -> bool:
    return bool(EMAIL_PATTERN.fullmatch(email.strip()))


PHONE_CHARS_PATTERN = re.compile(r"^[\d\s\-+()]+$")


def is_valid_phone(phone: str) -> bool:
    phone = phone.strip()
    if not phone or not PHONE_CHARS_PATTERN.fullmatch(phone):
        return False

    digits = re.sub(r"\D", "", phone)
    return 7 <= len(digits) <= 15


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text(
        "Вітаємо! Будь ласка, заповніть анкету.\n\nВведіть ваше ФІО:"
    )
    return FULL_NAME


async def full_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()
    if not is_valid_full_name(name):
        await update.message.reply_text(
            "Некоректне ФІО. Введіть прізвище, ім'я та по батькові "
            "(мінімум 2 слова, лише літери)."
        )
        return FULL_NAME

    context.user_data["full_name"] = " ".join(name.split())
    await update.message.reply_text("Введіть номер телефону:")
    return PHONE


async def phone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    phone_value = update.message.text.strip()
    if not is_valid_phone(phone_value):
        await update.message.reply_text(
            "Некоректний номер телефону.\n"
            "Введіть номер із цифрами (7–15 цифр), "
            "можна з +, пробілами, дужками або дефісами."
        )
        return PHONE

    context.user_data["phone"] = phone_value
    await update.message.reply_text("Введіть пошту:")
    return EMAIL


async def email(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    email_value = update.message.text.strip()
    if not is_valid_email(email_value):
        await update.message.reply_text(
            "Некоректна пошта.\n"
            "Введіть email у форматі: example@gmail.com"
        )
        return EMAIL

    context.user_data["email"] = email_value
    await update.message.reply_text("Введіть місце роботи:")
    return WORKPLACE


async def workplace(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["workplace"] = update.message.text.strip()
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Так", callback_data=COMBAT_YES),
                InlineKeyboardButton("Ні", callback_data=COMBAT_NO),
            ]
        ]
    )
    await update.message.reply_text(
        "Участь у бойових діях:",
        reply_markup=keyboard,
    )
    return COMBAT


def format_submission(user_id: int, username: str | None, data: dict) -> str:
    username_text = f"@{username}" if username else "немає"
    return (
        "Нова анкета:\n\n"
        f"Telegram ID: {user_id}\n"
        f"Username: {username_text}\n\n"
        f"ФІО: {data['full_name']}\n"
        f"Номер телефону: {data['phone']}\n"
        f"Пошта: {data['email']}\n"
        f"Місце роботи: {data['workplace']}\n"
        f"Участь у бойових діях: {data['combat']}"
    )


async def send_submission(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    combat_answer: str,
) -> int:
    query = update.callback_query
    await query.answer()

    context.user_data["combat"] = combat_answer
    user = query.from_user
    data = context.user_data.copy()

    message = format_submission(user.id, user.username, data)

    for admin_id in load_admins():
        try:
            await context.bot.send_message(chat_id=admin_id, text=message)
        except Exception:
            logger.exception("Failed to send submission to admin %s", admin_id)

    await query.edit_message_text(
        "Дякуємо! Вашу анкету надіслано.\n\n"
        "Щоб заповнити знову, надішліть /start"
    )

    context.user_data.clear()
    return ConversationHandler.END


async def combat_yes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    return await send_submission(update, context, "Так")


async def combat_no(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    return await send_submission(update, context, "Ні")


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await update.message.reply_text(f"Ваш Telegram ID: {user.id}")


async def new_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    caller_id = update.effective_user.id
    if not is_admin(caller_id):
        await update.message.reply_text("У вас немає прав для цієї команди.")
        return

    new_admin_id, username = await resolve_admin_target(update, context)
    if new_admin_id is None:
        if username:
            await update.message.reply_text(
                f"Не вдалося знайти користувача @{username}.\n"
                "Користувач має хоча б раз написати боту /start, "
                "або відповідайте командою на його повідомлення."
            )
        else:
            await update.message.reply_text(
                "Використання:\n"
                "/new_admin <telegram_id>\n"
                "/new_admin @username\n"
                "Або відповідайте /new_admin на повідомлення користувача"
            )
        return

    username_text = f" (@{username})" if username else ""
    if add_admin(new_admin_id):
        await update.message.reply_text(
            f"Адміна {new_admin_id}{username_text} додано."
        )
    else:
        await update.message.reply_text(
            f"Користувач {new_admin_id}{username_text} вже є адміном."
        )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text("Анкету скасовано. Надішліть /start, щоб почати знову.")
    return ConversationHandler.END


def main() -> None:
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN environment variable is required")

    ensure_initial_admin()

    application = Application.builder().token(token).build()

    conversation = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            FULL_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, full_name)],
            PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, phone)],
            EMAIL: [MessageHandler(filters.TEXT & ~filters.COMMAND, email)],
            WORKPLACE: [MessageHandler(filters.TEXT & ~filters.COMMAND, workplace)],
            COMBAT: [
                CallbackQueryHandler(combat_yes, pattern=f"^{COMBAT_YES}$"),
                CallbackQueryHandler(combat_no, pattern=f"^{COMBAT_NO}$"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    application.add_handler(conversation)
    application.add_handler(CommandHandler("myid", myid))
    application.add_handler(CommandHandler("new_admin", new_admin))
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
