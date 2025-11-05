import os
import aiosqlite
from datetime import datetime
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from telegram.constants import ParseMode
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ConversationHandler, ContextTypes, filters
)

# -------------------- تنظیمات محیط --------------------
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")  # توکن ربات از BotFather
CHANNEL_ID = os.getenv("CHANNEL_ID")  # مثلا: @rent_my_machine (عمومی) یا عدد -100... (خصوصی)
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "supersecret")  # یک رشته‌ی تصادفی
PUBLIC_URL = os.getenv("RENDER_EXTERNAL_URL")  # Render خودش می‌گذارد، مثل https://xxx.onrender.com

if not BOT_TOKEN or not CHANNEL_ID:
    raise RuntimeError("BOT_TOKEN و CHANNEL_ID باید در Environment تنظیم شوند.")

DB_PATH = "listings.db"
ASK_MACHINE, ASK_CITY, ASK_CONTACT, ASK_PHOTO, CONFIRM = range(5)

# -------------------- قالب‌های متن --------------------
CAPTION_TEMPLATE = (
    "🛠️ آگهی کرایه‌ی ماشین‌آلات ساختمانی\n\n"
    "• دستگاه: {machine}\n"
    "• شهر ارائه خدمات: {city}\n"
    "• راه ارتباط: {contact}\n"
    "—\n"
    "ثبت‌شده توسط @{bot_username}"
)

HELP_TEXT = (
    "راهنما:\n"
    "/start — ثبت آگهی جدید\n"
    "/my — مشاهده، ویرایش یا حذف آگهی‌های شما\n"
    "/help — نمایش راهنما\n\n"
    "توجه: ربات باید در کانال «ادمین» باشد (ارسال/ویرایش/حذف پیام)."
)

# -------------------- FastAPI و Telegram App --------------------
app = FastAPI()
telegram_app = Application.builder().token(BOT_TOKEN).build()

# -------------------- کمکی/دیتابیس --------------------
def escape_md(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
         .replace("_", "\\_")
         .replace("*", "\\*")
         .replace("`", "\\`")
         .replace("[", "\\[")
    )

def build_caption(bot_username, machine, city, contact) -> str:
    return CAPTION_TEMPLATE.format(
        machine=escape_md(machine),
        city=escape_md(city),
        contact=escape_md(contact),
        bot_username=bot_username
    )

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS listings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_user_id INTEGER NOT NULL,
                owner_username TEXT,
                machine TEXT NOT NULL,
                city TEXT NOT NULL,
                contact TEXT NOT NULL,
                photo_file_id TEXT,
                channel_message_id INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        try:
            await db.execute("ALTER TABLE listings ADD COLUMN photo_file_id TEXT")
        except Exception:
            pass
        await db.commit()

async def fetch_user_listings(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM listings WHERE owner_user_id = ? ORDER BY id DESC",
            (user_id,)
        ) as cur:
            return await cur.fetchall()

async def fetch_listing_by_id(listing_id: int, owner_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM listings WHERE id = ? AND owner_user_id = ?",
            (listing_id, owner_id)
        ) as cur:
            return await cur.fetchone()

# -------------------- گفت‌وگو: ثبت آگهی --------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    text = (
        "سلام و وقت بخیر 🌐\n"
        "برای ثبت آگهی کرایه‌ی ماشین‌آلات ساختمانی، لازم است به چند پرسش کوتاه پاسخ دهید.\n\n"
        "در این فرآیند موارد زیر دریافت می‌شود:\n"
        "1) نام کامل دستگاه به همراه مدل و مشخصات فنی\n"
        "2) شهر و محدوده‌ی ارائه‌ی خدمات\n"
        "3) شماره تماس یا آیدی تلگرام جهت ارتباط\n"
        "4) یک تصویر واضح از دستگاه\n\n"
        "لطفاً ابتدا *نام کامل دستگاه* را ارسال فرمایید:"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)
    return ASK_MACHINE

async def ask_machine(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if len(t) < 3:
        await update.message.reply_text(
            "نام دستگاه نیاز به توضیح کامل‌تری دارد. لطفاً با جزئیات بیشتری ارسال نمایید."
        )
        return ASK_MACHINE
    context.user_data["machine"] = t
    await update.message.reply_text(
        "سپاسگزارم ✅\nاکنون لطفاً نام *شهر یا محدوده‌ی ارائه‌ی خدمات* را ارسال نمایید:",
        parse_mode=ParseMode.MARKDOWN
    )
    return ASK_CITY

async def ask_city(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if len(t) < 2:
        await update.message.reply_text(
            "نام شهر معتبر نیست. لطفاً نام شهر را مجدداً ارسال فرمایید."
        )
        return ASK_CITY
    context.user_data["city"] = t
    await update.message.reply_text(
        "متشکرم 🌟\nلطفاً *روش تماس* را ارسال نمایید.\n(شماره تماس یا آیدی تلگرام)",
        parse_mode=ParseMode.MARKDOWN
    )
    return ASK_CONTACT

async def ask_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = (update.message.text or "").strip()
    if len(t) < 3:
        await update.message.reply_text(
            "اطلاعات تماس معتبر نیست. لطفاً شماره یا آیدی قابل استفاده ارسال نمایید."
        )
        return ASK_CONTACT
    context.user_data["contact"] = t
    await update.message.reply_text(
        "لطفاً اکنون یک تصویر واضح از دستگاه ارسال نمایید.\n"
        "توجه: تصویر را به‌صورت «Photo» ارسال کنید (نه به‌صورت فایل)."
    )
    return ASK_PHOTO

async def ask_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.photo:
        await update.message.reply_text(
            "تصویر شناسایی نشد. لطفاً مجدداً تصویر را به‌صورت Photo ارسال فرمایید."
        )
        return ASK_PHOTO

    photo_id = update.message.photo[-1].file_id
    context.user_data["photo_file_id"] = photo_id

    bot_username = (await context.bot.get_me()).username
    caption = build_caption(
        bot_username,
        context.user_data["machine"],
        context.user_data["city"],
        context.user_data["contact"]
    )

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ تأیید و انتشار", callback_data="confirm_post")],
        [InlineKeyboardButton("✏️ ویرایش دستگاه", callback_data="edit_machine"),
         InlineKeyboardButton("🏙️ ویرایش شهر", callback_data="edit_city")],
        [InlineKeyboardButton("☎️ ویرایش راه ارتباط", callback_data="edit_contact"),
         InlineKeyboardButton("🖼️ تعویض تصویر", callback_data="edit_photo")],
        [InlineKeyboardButton("❌ انصراف", callback_data="cancel")]
    ])

    await update.message.reply_photo(
        photo=photo_id,
        caption=caption + "\n\n_(پیش‌نمایش)_",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=kb
    )
    return CONFIRM

async def confirm_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "cancel":
        try:
            await query.edit_message_caption(caption="فرآیند لغو شد. هر زمان آماده بودید، /start را ارسال فرمایید.")
        except Exception:
            await query.edit_message_text("فرآیند لغو شد. هر زمان آماده بودید، /start را ارسال فرمایید.")
        context.user_data.clear()
        return ConversationHandler.END

    if data.startswith("edit_"):
        field = data.split("_", 1)[1]
        prompts = {
            "machine": "لطفاً نام کامل دستگاه (به‌همراه مدل و مشخصات) را ارسال نمایید:",
            "city": "لطفاً نام شهر یا محدوده‌ی ارائه‌ی خدمات را ارسال نمایید:",
            "contact": "لطفاً راه ارتباط (شماره تماس یا آیدی تلگرام) را ارسال نمایید:",
            "photo": "لطفاً تصویر جدید دستگاه را ارسال نمایید (به‌صورت Photo).",
        }
        context.user_data["edit_field"] = field
        try:
            await query.edit_message_caption(caption=prompts[field])
        except Exception:
            await query.edit_message_text(prompts[field])
        return {"machine": ASK_MACHINE, "city": ASK_CITY, "contact": ASK_CONTACT, "photo": ASK_PHOTO}[field]

    if data == "confirm_post":
        machine = context.user_data["machine"]
        city = context.user_data["city"]
        contact = context.user_data["contact"]
        photo_file_id = context.user_data["photo_file_id"]
        caption = build_caption((await context.bot.get_me()).username, machine, city, contact)

        msg = await context.bot.send_photo(
            chat_id=CHANNEL_ID,
            photo=photo_file_id,
            caption=caption,
            parse_mode=ParseMode.MARKDOWN
        )

        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""
                INSERT INTO listings (
                    owner_user_id, owner_username, machine, city, contact, photo_file_id,
                    channel_message_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                query.from_user.id,
                query.from_user.username,
                machine, city, contact, photo_file_id,
                msg.message_id,
                datetime.utcnow().isoformat()
            ))
            await db.commit()

        try:
            await query.edit_message_caption(caption="✅ آگهی شما با موفقیت در کانال منتشر شد.\n\nبرای مدیریت آگهی‌ها از دستور /my استفاده نمایید.")
        except Exception:
            await query.edit_message_text("✅ آگهی شما با موفقیت در کانال منتشر شد.\n\nبرای مدیریت آگهی‌ها از دستور /my استفاده نمایید.")
        context.user_data.clear()
        return ConversationHandler.END

# -------------------- مدیریت آگهی‌های من --------------------
async def my_listings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = await fetch_user_listings(update.effective_user.id)
    if not rows:
        await update.message.reply_text("در حال حاضر آگهی فعالی ندارید. برای ثبت آگهی جدید، دستور /start را ارسال فرمایید.")
        return

    for r in rows:
        caption = (
            f"شناسه آگهی: {r['id']}\n"
            f"🛠️ دستگاه: {r['machine']}\n"
            f"🏙️ شهر: {r['city']}\n"
            f"☎️ تماس: {r['contact']}\n"
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✏️ ویرایش", callback_data=f"edit:{r['id']}"),
             InlineKeyboardButton("🗑️ حذف", callback_data=f"delete:{r['id']}")]
        ])
        if r["photo_file_id"]:
            await update.message.reply_photo(photo=r["photo_file_id"], caption=caption, reply_markup=kb)
        else:
            await update.message.reply_text(caption, reply_markup=kb)

async def edit_or_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action, sid = query.data.split(":")
    listing_id = int(sid)
    row = await fetch_listing_by_id(listing_id, query.from_user.id)
    if not row:
        await query.edit_message_text("آگهی یافت نشد یا متعلق به شما نیست.")
        return

    if action == "delete":
        try:
            await context.bot.delete_message(chat_id=CHANNEL_ID, message_id=row["channel_message_id"])
        except Exception:
            pass
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("DELETE FROM listings WHERE id = ?", (listing_id,))
            await db.commit()
        await query.edit_message_text("🗑️ آگهی با موفقیت حذف شد.")
        return

    if action == "edit":
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("دستگاه", callback_data=f"field:machine:{listing_id}")],
            [InlineKeyboardButton("شهر", callback_data=f"field:city:{listing_id}")],
            [InlineKeyboardButton("راه ارتباط", callback_data=f"field:contact:{listing_id}")],
            [InlineKeyboardButton("تصویر", callback_data=f"field:photo:{listing_id}")]
        ])
        await query.edit_message_text("لطفاً بخش مورد نظر جهت ویرایش را انتخاب نمایید:", reply_markup=kb)
        return

async def choose_field(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, field, sid = query.data.split(":")
    listing_id = int(sid)
    context.user_data["edit_listing_id"] = listing_id
    context.user_data["edit_field"] = field

    prompts = {
        "machine": "لطفاً مقدار جدید برای «دستگاه» را ارسال نمایید:",
        "city": "لطفاً مقدار جدید برای «شهر» را ارسال نمایید:",
        "contact": "لطفاً مقدار جدید برای «راه ارتباط» را ارسال نمایید:",
        "photo": "لطفاً تصویر جدید دستگاه را ارسال نمایید (به‌صورت Photo).",
    }
    await query.edit_message_text(prompts[field])

    context.user_data["awaiting_edit_text"] = (field != "photo")
    context.user_data["awaiting_edit_photo"] = (field == "photo")

async def receive_edit_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get("awaiting_edit_text"):
        return

    new_value = (update.message.text or "").strip()
    if len(new_value) < 2:
        await update.message.reply_text("مقدار واردشده کوتاه است. لطفاً مجدداً ارسال فرمایید.")
        return

    listing_id = context.user_data.get("edit_listing_id")
    field = context.user_data.get("edit_field")
    row = await fetch_listing_by_id(listing_id, update.effective_user.id)
    if not row:
        await update.message.reply_text("آگهی یافت نشد یا متعلق به شما نیست.")
        context.user_data.pop("awaiting_edit_text", None)
        return

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(f"UPDATE listings SET {field} = ? WHERE id = ?", (new_value, listing_id))
        await db.commit()

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)) as cur:
            updated = await cur.fetchone()

    caption = build_caption((await context.bot.get_me()).username, updated["machine"], updated["city"], updated["contact"])

    try:
        await context.bot.edit_message_caption(
            chat_id=CHANNEL_ID,
            message_id=updated["channel_message_id"],
            caption=caption,
            parse_mode=ParseMode.MARKDOWN
        )
    except Exception:
        msg = await context.bot.send_photo(
            chat_id=CHANNEL_ID,
            photo=updated["photo_file_id"],
            caption=caption,
            parse_mode=ParseMode.MARKDOWN
        )
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE listings SET channel_message_id = ? WHERE id = ?", (msg.message_id, listing_id))
            await db.commit()

    await update.message.reply_text("✅ اطلاعات با موفقیت به‌روزرسانی شد.")
    context.user_data.pop("awaiting_edit_text", None)

async def receive_edit_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get("awaiting_edit_photo"):
        return
    if not update.message.photo:
        await update.message.reply_text("لطفاً تصویر را به‌صورت Photo ارسال نمایید.")
        return

    new_file_id = update.message.photo[-1].file_id
    listing_id = context.user_data.get("edit_listing_id")
    row = await fetch_listing_by_id(listing_id, update.effective_user.id)
    if not row:
        await update.message.reply_text("آگهی یافت نشد یا متعلق به شما نیست.")
        context.user_data.pop("awaiting_edit_photo", None)
        return

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE listings SET photo_file_id = ? WHERE id = ?", (new_file_id, listing_id))
        await db.commit()

    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)) as cur:
            updated = await cur.fetchone()

    caption = build_caption((await context.bot.get_me()).username, updated["machine"], updated["city"], updated["contact"])

    try:
        await context.bot.edit_message_media(
            chat_id=CHANNEL_ID,
            message_id=updated["channel_message_id"],
            media=InputMediaPhoto(media=new_file_id, caption=caption, parse_mode=ParseMode.MARKDOWN)
        )
    except Exception:
        msg = await context.bot.send_photo(
            chat_id=CHANNEL_ID, photo=new_file_id, caption=caption, parse_mode=ParseMode.MARKDOWN
        )
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE listings SET channel_message_id = ? WHERE id = ?", (msg.message_id, listing_id))
            await db.commit()

    await update.message.reply_text("🖼️ تصویر با موفقیت جایگزین شد.")
    context.user_data.pop("awaiting_edit_photo", None)

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP_TEXT)

def register_handlers(app_: Application):
    app_.add_handler(CommandHandler("help", help_cmd))
    app_.add_handler(CommandHandler("my", my_listings))
    app_.add_handler(CallbackQueryHandler(edit_or_delete, pattern=r"^(edit|delete):\d+$"))
    app_.add_handler(CallbackQueryHandler(choose_field, pattern=r"^field:(machine|city|contact|photo):\d+$"))
    app_.add_handler(MessageHandler(filters.PHOTO & ~filters.COMMAND, receive_edit_photo))
    app_.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, receive_edit_text))
    conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            ASK_MACHINE: [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_machine)],
            ASK_CITY:    [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_city)],
            ASK_CONTACT: [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_contact)],
            ASK_PHOTO:   [MessageHandler(filters.PHOTO, ask_photo),
                          MessageHandler(~filters.PHOTO & ~filters.COMMAND, ask_photo)],
            CONFIRM:     [CallbackQueryHandler(confirm_buttons)]
        },
        fallbacks=[CommandHandler("help", help_cmd)],
        allow_reentry=True
    )
    app_.add_handler(conv)

register_handlers(telegram_app)

# -------------------- FastAPI lifecycle / routes --------------------
@app.on_event("startup")
async def on_startup():
    await init_db()
    await telegram_app.initialize()
    if not PUBLIC_URL:
        raise RuntimeError("RENDER_EXTERNAL_URL تنظیم نشده است. Render آن را فراهم می‌کند.")
    webhook_url = f"{PUBLIC_URL}/webhook/{WEBHOOK_SECRET}"
    await telegram_app.bot.set_webhook(webhook_url)

@app.on_event("shutdown")
async def on_shutdown():
    await telegram_app.bot.delete_webhook()
    await telegram_app.shutdown()

@app.get("/")
async def health():
    me = await telegram_app.bot.get_me()
    return {"ok": True, "bot": f"@{me.username}"}

@app.post("/webhook/{secret}")
async def webhook(secret: str, request: Request):
    if secret != WEBHOOK_SECRET:
        return {"ok": False, "detail": "forbidden"}
    data = await request.json()
    update = Update.de_json(data, telegram_app.bot)
    await telegram_app.process_update(update)
    return {"ok": True}
