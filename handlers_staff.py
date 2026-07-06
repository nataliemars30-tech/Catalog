from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton, InputMediaPhoto
from telegram.ext import ContextTypes, ConversationHandler
from receipt_parser import parse_receipt_image, format_receipt_for_bot, receipt_to_composition, receipt_to_cost
from database import (
    get_staff, save_bouquet, save_media, get_bouquet, get_media,
    get_my_bouquets, toggle_status, delete_bouquet, update_bouquet_field,
    update_bouquet_tags, get_unchecked_bouquets, get_checklist, mark_platform_done,
    calc_prices, price_category_label, search_bouquets
)
from constants import (
    TAGS_COLOR, TAGS_TYPE, TAGS_SEASON, TAGS_PACKAGE,
    PRICE_LABELS, PLATFORMS, format_tags, tag_label
)
from keyboards import (
    staff_main_menu, tag_keyboard, confirm_keyboard,
    bouquet_list_keyboard, bouquet_card_keyboard, checklist_keyboard
)

# ConversationHandler states
(
    ADD_MEDIA, ADD_NAME, ADD_COMPOSITION, ADD_PRICE,
    ADD_TAGS_COLOR, ADD_TAGS_TYPE, ADD_TAGS_SEASON, ADD_TAGS_PACKAGE,
    ADD_COLLECTION, ADD_CONFIRM,
    SEARCH_MODE, SEARCH_TEXT,
    EDIT_FIELD, EDIT_VALUE,
) = range(14)


# ── СТАРТ ──────────────────────────────────────────────────────────────────

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = get_staff(update.effective_user.id)
    if user:
        name = user[1]
        role = user[2]
        role_label = "Директор 👑" if role == "director" else "Флорист 🌸"
        await update.message.reply_text(
            f"Привет, {name}! {role_label}\n\nКаталог студии REN:",
            reply_markup=staff_main_menu()
        )
    else:
        await update.message.reply_text(
            "Привет! Ты ещё не в команде REN.\n"
            "Попроси директора добавить тебя через /addstaff."
        )


# ── ДОБАВИТЬ БУКЕТ ─────────────────────────────────────────────────────────

async def add_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query:
        await query.answer()
        msg = query.message
    else:
        msg = update.message

    user = get_staff(update.effective_user.id)
    if not user:
        await msg.reply_text("Нет доступа.")
        return ConversationHandler.END

    ctx.user_data.clear()
    ctx.user_data["media"] = []
    ctx.user_data["tags"] = []
    ctx.user_data["author_id"] = update.effective_user.id

    await msg.reply_text(
        "➕ *Новый букет*\n\n"
        "Шаг 1/8 — Пришли фото и видео.\n"
        "Можно несколько — отправляй по одному. Когда всё — нажми *Готово*.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Готово (фото загружены)", callback_data="media_done")
        ]])
    )
    return ADD_MEDIA


async def add_media(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.message.photo:
        ctx.user_data["media"].append(("photo", update.message.photo[-1].file_id))
        await update.message.reply_text(
            f"📸 Фото {len(ctx.user_data['media'])} добавлено. "
            "Шли ещё или нажми *Готово* ниже.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Готово (фото загружены)", callback_data="media_done")
            ]])
        )
    elif update.message.video:
        ctx.user_data["media"].append(("video", update.message.video.file_id))
        await update.message.reply_text(
            f"🎥 Видео добавлено. Шли ещё или нажми *Готово*.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Готово (фото загружены)", callback_data="media_done")
            ]])
        )
    return ADD_MEDIA


async def add_media_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    if not ctx.user_data.get("media"):
        await update.callback_query.message.reply_text("Нужно хотя бы одно фото!")
        return ADD_MEDIA
    await update.callback_query.message.reply_text(
        "Шаг 2/8 — *Название букета*\n\nНапиши как он называется:",
        parse_mode="Markdown"
    )
    return ADD_NAME


async def add_name(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["name"] = update.message.text.strip()
    await update.message.reply_text(
        f"Шаг 3/8 — *Состав*\n\n"
        "Выбери способ:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📸 Скрин отгрузки из МойСклад", callback_data="comp_from_receipt")],
            [InlineKeyboardButton("✏️ Написать вручную", callback_data="comp_manual")],
            [InlineKeyboardButton("⏭ Пропустить", callback_data="comp_skip")],
        ])
    )
    return ADD_COMPOSITION


async def add_composition_choice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "comp_from_receipt":
        await query.message.reply_text(
            "📸 Пришли скрин отгрузки из МойСклад.\n"
            "_Бот распознает состав и себестоимость автоматически._",
            parse_mode="Markdown"
        )
        ctx.user_data["awaiting_receipt"] = True
        return ADD_COMPOSITION
    elif query.data == "comp_manual":
        await query.message.reply_text(
            "Напиши состав:\n"
            "_Пионы Sarah Bernhardt — 7\nЭвкалипт — 3 ветки\nКрафт-бумага_\n\n"
            "Или /skip чтобы пропустить.",
            parse_mode="Markdown"
        )
        ctx.user_data["awaiting_receipt"] = False
        return ADD_COMPOSITION
    else:  # comp_skip
        ctx.user_data["composition"] = ""
        ctx.user_data["cost"] = 0
        await _ask_price(query.message)
        return ADD_PRICE


async def add_composition(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # Если прислали фото — пробуем распознать как скрин склада
    if update.message.photo and ctx.user_data.get("awaiting_receipt"):
        await update.message.reply_text("🔍 Распознаю скрин, секунду...")
        try:
            photo = update.message.photo[-1]
            file = await photo.get_file()
            image_bytes = await file.download_as_bytearray()
            parsed = parse_receipt_image(bytes(image_bytes))
            formatted = format_receipt_for_bot(parsed)
            composition = receipt_to_composition(parsed)
            cost = receipt_to_cost(parsed)
            ctx.user_data["composition"] = composition
            ctx.user_data["cost"] = cost

            await update.message.reply_text(
                f"✅ *Распознано:*\n\n{formatted}\n\n"
                f"Состав букета заполнен автоматически.\n"
                f"Себестоимость: *{cost} ₽*\n\n"
                f"Всё верно?",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("✅ Верно, продолжить", callback_data="receipt_ok")],
                    [InlineKeyboardButton("✏️ Исправить состав вручную", callback_data="comp_manual")],
                ])
            )
            return ADD_COMPOSITION
        except Exception as e:
            await update.message.reply_text(
                f"❌ Не удалось распознать скрин: {e}\n\nНапиши состав вручную:"
            )
            ctx.user_data["awaiting_receipt"] = False
            return ADD_COMPOSITION

    # Подтверждение распознанного скрина
    if update.callback_query and update.callback_query.data == "receipt_ok":
        await update.callback_query.answer()
        await _ask_price(update.callback_query.message)
        return ADD_PRICE

    # Обычный текстовый ввод состава
    if update.message and update.message.text:
        if update.message.text.strip() == "/skip":
            ctx.user_data["composition"] = ""
            ctx.user_data["cost"] = 0
        else:
            ctx.user_data["composition"] = update.message.text.strip()
            ctx.user_data["cost"] = 0
        await _ask_price(update.message)
        return ADD_PRICE

    return ADD_COMPOSITION


async def _ask_price(message):
    await message.reply_text(
        "Шаг 4/8 — *Цена в магазине (₽)*\n\nНапиши цену целым числом:",
        parse_mode="Markdown"
    )


async def add_price(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        price = int(update.message.text.strip())
        ctx.user_data["price_shop"] = price
    except ValueError:
        await update.message.reply_text("Напиши число, например: 3500")
        return ADD_PRICE

    cost = ctx.user_data.get("cost", 0)
    if cost:
        prices = calc_prices(price)
        margin = price - cost
        margin_pct = round(margin / price * 100) if price else 0
        margin_info = f"\n💡 Себестоимость: {cost} ₽ · Маржа: {margin} ₽ ({margin_pct}%)"
    else:
        margin_info = ""

    await update.message.reply_text(
        f"Шаг 5/8 — *Цвет / настроение*\n{margin_info}\n\nВыбери (можно несколько):",
        parse_mode="Markdown",
        reply_markup=tag_keyboard(TAGS_COLOR, ctx.user_data["tags"], "color")
    )
    return ADD_TAGS_COLOR


async def add_tags_color(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "tags_next":
        await query.message.reply_text(
            "Шаг 6/8 — *Тип букета*\n\nВыбери (можно несколько):",
            parse_mode="Markdown",
            reply_markup=tag_keyboard(TAGS_TYPE, ctx.user_data["tags"], "type")
        )
        return ADD_TAGS_TYPE

    tag = data.replace("tag_color_", "")
    if tag in ctx.user_data["tags"]:
        ctx.user_data["tags"].remove(tag)
    else:
        ctx.user_data["tags"].append(tag)

    await query.edit_message_reply_markup(
        reply_markup=tag_keyboard(TAGS_COLOR, ctx.user_data["tags"], "color")
    )
    return ADD_TAGS_COLOR


async def add_tags_type(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "tags_next":
        await query.message.reply_text(
            "Шаг 7/8 — *Сезон*\n\nВыбери (можно несколько):",
            parse_mode="Markdown",
            reply_markup=tag_keyboard(TAGS_SEASON, ctx.user_data["tags"], "season")
        )
        return ADD_TAGS_SEASON

    tag = data.replace("tag_type_", "")
    if tag in ctx.user_data["tags"]:
        ctx.user_data["tags"].remove(tag)
    else:
        ctx.user_data["tags"].append(tag)

    await query.edit_message_reply_markup(
        reply_markup=tag_keyboard(TAGS_TYPE, ctx.user_data["tags"], "type")
    )
    return ADD_TAGS_TYPE


async def add_tags_season(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "tags_next":
        await query.message.reply_text(
            "Шаг 7.5/8 — *Упаковка*",
            parse_mode="Markdown",
            reply_markup=tag_keyboard(TAGS_PACKAGE, ctx.user_data["tags"], "package")
        )
        return ADD_TAGS_PACKAGE

    tag = data.replace("tag_season_", "")
    if tag in ctx.user_data["tags"]:
        ctx.user_data["tags"].remove(tag)
    else:
        ctx.user_data["tags"].append(tag)

    await query.edit_message_reply_markup(
        reply_markup=tag_keyboard(TAGS_SEASON, ctx.user_data["tags"], "season")
    )
    return ADD_TAGS_SEASON


async def add_tags_package(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "tags_next":
        await query.message.reply_text(
            "Шаг 8/8 — *Коллекция*\n\n"
            "Если букет входит в коллекцию — напиши название.\n"
            "Или /skip если без коллекции.",
            parse_mode="Markdown"
        )
        return ADD_COLLECTION

    tag = data.replace("tag_package_", "")
    if tag in ctx.user_data["tags"]:
        ctx.user_data["tags"].remove(tag)
    else:
        ctx.user_data["tags"].append(tag)

    await query.edit_message_reply_markup(
        reply_markup=tag_keyboard(TAGS_PACKAGE, ctx.user_data["tags"], "package")
    )
    return ADD_TAGS_PACKAGE


async def add_collection(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    ctx.user_data["collection"] = "" if text == "/skip" else text

    prices = calc_prices(ctx.user_data["price_shop"])
    tags_str = format_tags(ctx.user_data["tags"])
    price_cat = price_category_label(ctx.user_data["price_shop"])

    preview = (
        f"*{ctx.user_data['name']}*\n\n"
        f"📝 Состав: {ctx.user_data.get('composition') or '—'}\n"
        f"💰 В магазине: {prices['price_shop']} ₽\n"
        f"📦 Flowwow: {prices['price_flowwow']} ₽\n"
        f"🌐 Tilda: {prices['price_tilda']} ₽\n"
        f"🟡 Яндекс.Маркет: {prices['price_yandex']} ₽\n"
        f"🌸 Флорист.ру: {prices['price_florist']} ₽\n"
        f"💛 Флавери: {prices['price_flaveri']} ₽\n\n"
        f"🏷 Теги: {tags_str}\n"
        f"💰 Категория: {price_cat}\n"
        f"✨ Коллекция: {ctx.user_data.get('collection') or '—'}\n\n"
        f"Медиа: {len(ctx.user_data['media'])} файл(ов)\n\n"
        f"Сохраняем?"
    )
    await update.message.reply_text(
        preview,
        parse_mode="Markdown",
        reply_markup=confirm_keyboard()
    )
    return ADD_CONFIRM


async def add_confirm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "confirm_no":
        await query.message.reply_text("Отменено.", reply_markup=staff_main_menu())
        return ConversationHandler.END

    bouquet_id = save_bouquet(ctx.user_data)
    for media_type, file_id in ctx.user_data["media"]:
        save_media(bouquet_id, file_id, media_type)

    prices = calc_prices(ctx.user_data["price_shop"])
    checklist_text = (
        f"✅ Букет *{ctx.user_data['name']}* добавлен! (ID: {bouquet_id})\n\n"
        f"📋 Выложи на маркетплейсы:\n\n"
        f"☐ Flowwow — {prices['price_flowwow']} ₽\n"
        f"☐ Tilda — {prices['price_tilda']} ₽\n"
        f"☐ Яндекс.Маркет — {prices['price_yandex']} ₽\n"
        f"☐ Флорист.ру — {prices['price_florist']} ₽\n"
        f"☐ Флавери — {prices['price_flaveri']} ₽"
    )
    await query.message.reply_text(
        checklist_text,
        parse_mode="Markdown",
        reply_markup=checklist_keyboard(bouquet_id)
    )
    return ConversationHandler.END


# ── МОИ БУКЕТЫ ─────────────────────────────────────────────────────────────

async def my_bouquets(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query:
        await query.answer()
    uid = update.effective_user.id
    bouquets = get_my_bouquets(uid)
    if not bouquets:
        text = "У тебя пока нет добавленных букетов."
        if query:
            await query.message.reply_text(text)
        else:
            await update.message.reply_text(text)
        return

    text = f"📋 *Твои букеты* — {len(bouquets)} шт.\n\n"
    for b in bouquets:
        status = "✅" if b[4] == "active" else "❌"
        text += f"{status} [{b[0]}] *{b[1]}* — {b[2]} ₽\n"

    kb = bouquet_list_keyboard(bouquets, prefix="staff")
    if query:
        await query.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)
    else:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)


# ── ВСЕ БУКЕТЫ (директор) ─────────────────────────────────────────────────

async def all_bouquets(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query:
        await query.answer()
    user = get_staff(update.effective_user.id)
    if not user or user[2] != "director":
        await (query.message if query else update.message).reply_text("Только для директора.")
        return

    bouquets = search_bouquets(active_only=False)
    if not bouquets:
        await (query.message if query else update.message).reply_text("Каталог пуст.")
        return

    text = f"📊 *Весь каталог* — {len(bouquets)} букетов\n\n"
    for b in bouquets:
        status = "✅" if b[5] == "active" else "❌"
        text += f"{status} [{b[0]}] *{b[1]}* — {b[2]} ₽\n"

    kb = bouquet_list_keyboard(bouquets, prefix="staff")
    if query:
        await query.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)
    else:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)


# ── ПРОСМОТР БУКЕТА ────────────────────────────────────────────────────────

async def view_bouquet_staff(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    bouquet_id = int(query.data.replace("staff_view_", ""))
    b = get_bouquet(bouquet_id)
    if not b:
        await query.message.reply_text("Букет не найден.")
        return

    media = get_media(bouquet_id)
    tags_str = format_tags(b[10])
    status = "✅ Активен" if b[12] == "active" else "❌ Неактивен"

    caption = (
        f"*{b[1]}* (ID: {b[0]})\n"
        f"👤 Автор: {b[2] or '—'}\n\n"
        f"📝 Состав: {b[3] or '—'}\n\n"
        f"💰 В магазине: {b[4]} ₽\n"
        f"📦 Flowwow: {b[6]} ₽\n"
        f"🌐 Tilda: {b[5]} ₽\n"
        f"🟡 Яндекс.Маркет: {b[7]} ₽\n"
        f"🌸 Флорист.ру: {b[8]} ₽\n"
        f"💛 Флавери: {b[9]} ₽\n\n"
        f"🏷 Теги: {tags_str}\n"
        f"✨ Коллекция: {b[11] or '—'}\n"
        f"Статус: {status}"
    )

    user = get_staff(update.effective_user.id)
    is_director = user and user[2] == "director"

    if media:
        photos = [m for m in media if m[1] == "photo"]
        if photos:
            await query.message.reply_photo(
                photo=photos[0][0],
                caption=caption,
                parse_mode="Markdown",
                reply_markup=bouquet_card_keyboard(bouquet_id, b[12], is_director, "staff")
            )
        else:
            await query.message.reply_text(
                caption, parse_mode="Markdown",
                reply_markup=bouquet_card_keyboard(bouquet_id, b[12], is_director, "staff")
            )
    else:
        await query.message.reply_text(
            caption, parse_mode="Markdown",
            reply_markup=bouquet_card_keyboard(bouquet_id, b[12], is_director, "staff")
        )


# ── ВКЛ/ВЫКЛ БУКЕТ ────────────────────────────────────────────────────────

async def toggle_bouquet(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    bouquet_id = int(query.data.replace("toggle_", ""))
    new_status = toggle_status(bouquet_id)
    label = "✅ Активен" if new_status == "active" else "❌ Неактивен"
    await query.message.reply_text(f"Статус изменён: {label}")


# ── УДАЛИТЬ БУКЕТ (только директор) ───────────────────────────────────────

async def delete_bouquet_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = get_staff(update.effective_user.id)
    if not user or user[2] != "director":
        await query.message.reply_text("Удаление — только для директора.")
        return
    bouquet_id = int(query.data.replace("delete_", ""))
    b = get_bouquet(bouquet_id)
    if not b:
        await query.message.reply_text("Букет не найден.")
        return
    await query.message.reply_text(
        f"Удалить *{b[1]}* (ID: {bouquet_id})?\nЭто нельзя отменить.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🗑 Да, удалить", callback_data=f"confirm_delete_{bouquet_id}"),
            InlineKeyboardButton("Отмена", callback_data="cancel")
        ]])
    )


async def confirm_delete(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = get_staff(update.effective_user.id)
    if not user or user[2] != "director":
        await query.message.reply_text("Нет доступа.")
        return
    bouquet_id = int(query.data.replace("confirm_delete_", ""))
    delete_bouquet(bouquet_id)
    await query.message.reply_text("🗑 Букет удалён.", reply_markup=staff_main_menu())


# ── ЧТО НЕ ВЫЛОЖЕНО ───────────────────────────────────────────────────────

async def not_posted(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query:
        await query.answer()
    bouquets = get_unchecked_bouquets()
    if not bouquets:
        text = "🎉 Все букеты выложены на маркетплейсы!"
        if query:
            await query.message.reply_text(text)
        else:
            await update.message.reply_text(text)
        return

    text = f"✏️ *Не выложено* — {len(bouquets)} букетов:\n\n"
    for b in bouquets:
        checklist = get_checklist(b[0])
        pending = [c[1] for c in checklist if not c[2]]
        text += f"[{b[0]}] *{b[1]}* — ждёт: {', '.join(pending)}\n"

    kb = bouquet_list_keyboard(bouquets, prefix="checklist")
    if query:
        await query.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)
    else:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)


async def show_checklist(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    bouquet_id = int(query.data.replace("checklist_view_", ""))
    b = get_bouquet(bouquet_id)
    checklist = get_checklist(bouquet_id)

    text = f"📋 Чеклист — *{b[1]}*\n\n"
    text += f"💰 Цены для выкладки:\n"
    text += f"Flowwow: {b[6]} ₽\n"
    text += f"Tilda: {b[5]} ₽\n"
    text += f"Яндекс.Маркет: {b[7]} ₽\n"
    text += f"Флорист.ру: {b[8]} ₽\n"
    text += f"Флавери: {b[9]} ₽\n\n"
    text += "Отмечай по мере выкладки ↓"

    await query.message.reply_text(
        text, parse_mode="Markdown",
        reply_markup=checklist_keyboard(bouquet_id, checklist)
    )


async def mark_done(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    parts = query.data.replace("done_", "").split("_")
    checklist_id = int(parts[0])
    bouquet_id = int(parts[1])
    mark_platform_done(checklist_id)
    checklist = get_checklist(bouquet_id)
    remaining = [c for c in checklist if not c[2]]
    if not remaining:
        await query.message.reply_text("🎉 Всё выложено!")
    else:
        await query.edit_message_reply_markup(
            reply_markup=checklist_keyboard(bouquet_id, checklist)
        )


# ── ПОИСК ─────────────────────────────────────────────────────────────────

async def search_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query:
        await query.answer()
    ctx.user_data["search_tags"] = []
    await (query.message if query else update.message).reply_text(
        "🔍 *Поиск букетов*\n\nВыбери способ:",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🏷 По тегам (кнопками)", callback_data="search_by_tags")],
            [InlineKeyboardButton("✏️ Текстом", callback_data="search_by_text")],
        ])
    )
    return SEARCH_MODE


async def search_by_tags(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data.startswith("stag_"):
        tag = query.data.replace("stag_", "")
        if tag in ctx.user_data.get("search_tags", []):
            ctx.user_data["search_tags"].remove(tag)
        else:
            ctx.user_data["search_tags"].append(tag)

    all_tags = {**TAGS_COLOR, **TAGS_TYPE, **TAGS_SEASON, **TAGS_PACKAGE}
    selected = ctx.user_data.get("search_tags", [])

    buttons = []
    row = []
    for tag, label in all_tags.items():
        mark = "✅ " if tag in selected else ""
        row.append(InlineKeyboardButton(f"{mark}{label}", callback_data=f"stag_{tag}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    price_buttons = []
    from constants import PRICE_LABELS
    for key, label in PRICE_LABELS.items():
        mark = "✅ " if key in selected else ""
        price_buttons.append(InlineKeyboardButton(f"{mark}{label}", callback_data=f"stag_{key}"))

    buttons.append(price_buttons[:3])
    buttons.append(price_buttons[3:])
    buttons.append([
        InlineKeyboardButton("🔍 Найти", callback_data="do_search"),
        InlineKeyboardButton("❌ Сбросить", callback_data="search_reset")
    ])

    await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup(buttons))
    return SEARCH_MODE


async def do_search(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    tags = ctx.user_data.get("search_tags", [])
    bouquets = search_bouquets(tags=tags if tags else None)
    await _show_search_results(query.message, bouquets)
    return ConversationHandler.END


async def search_by_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text(
        "Напиши запрос:\n_Примеры: «пионы», «свадебный до 5000», «коллекция лето»_",
        parse_mode="Markdown"
    )
    return SEARCH_TEXT


async def search_text_input(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    bouquets = search_bouquets(query=text)
    await _show_search_results(update.message, bouquets)
    return ConversationHandler.END


async def _show_search_results(message, bouquets):
    if not bouquets:
        await message.reply_text(
            "Ничего не найдено. Попробуй другие теги.",
            reply_markup=staff_main_menu()
        )
        return
    text = f"🔍 *Найдено: {len(bouquets)} букетов*\n\n"
    for b in bouquets:
        text += f"[{b[0]}] *{b[1]}* — {b[2]} ₽\n"
    await message.reply_text(
        text, parse_mode="Markdown",
        reply_markup=bouquet_list_keyboard(bouquets, prefix="staff")
    )


async def search_reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    ctx.user_data["search_tags"] = []
    return await search_by_tags(update, ctx)


async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query:
        await query.answer()
        await query.message.reply_text("Отменено.", reply_markup=staff_main_menu())
    else:
        await update.message.reply_text("Отменено.", reply_markup=staff_main_menu())
    return ConversationHandler.END


# ── УПРАВЛЕНИЕ СОТРУДНИКАМИ (директор) ────────────────────────────────────

async def add_staff_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = get_staff(update.effective_user.id)
    if not user or user[2] != "director":
        await update.message.reply_text("Только для директора.")
        return
    args = ctx.args
    if len(args) < 2:
        await update.message.reply_text(
            "Использование: /addstaff [telegram_id] [имя]\n"
            "Пример: /addstaff 123456789 Аня\n\n"
            "Роль по умолчанию: флорист. Для директора добавь director:\n"
            "/addstaff 123456789 Нат director"
        )
        return
    tid = int(args[0])
    name = args[1]
    role = args[2] if len(args) > 2 else "florist"
    from database import add_staff
    add_staff(tid, name, role)
    await update.message.reply_text(f"✅ {name} добавлен(а) как {role}.")


async def list_staff_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = get_staff(update.effective_user.id)
    if not user or user[2] != "director":
        await update.message.reply_text("Только для директора.")
        return
    from database import get_all_staff
    staff = get_all_staff()
    if not staff:
        await update.message.reply_text("Команда пуста.")
        return
    text = "*Команда REN:*\n\n"
    for s in staff:
        role_label = "👑 Директор" if s[2] == "director" else "🌸 Флорист"
        text += f"{role_label} — {s[1]} (ID: {s[0]})\n"
    await update.message.reply_text(text, parse_mode="Markdown")
