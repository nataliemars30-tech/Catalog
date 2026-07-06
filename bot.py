import os
import logging
from telegram.ext import (
    ApplicationBuilder, CommandHandler, CallbackQueryHandler,
    MessageHandler, ConversationHandler, filters
)
from database import init_db
from handlers_staff import (
    start, add_start, add_media, add_media_done, add_name,
    add_composition_choice, add_composition, add_price, add_tags_color, add_tags_type,
    add_tags_season, add_tags_package, add_collection, add_confirm,
    my_bouquets, all_bouquets, view_bouquet_staff, toggle_bouquet,
    delete_bouquet_handler, confirm_delete, not_posted, show_checklist,
    mark_done, search_start, search_by_tags, do_search, search_by_text,
    search_text_input, search_reset, cancel,
    add_staff_cmd, list_staff_cmd,
    ADD_MEDIA, ADD_NAME, ADD_COMPOSITION, ADD_PRICE,
    ADD_TAGS_COLOR, ADD_TAGS_TYPE, ADD_TAGS_SEASON, ADD_TAGS_PACKAGE,
    ADD_COLLECTION, ADD_CONFIRM, SEARCH_MODE, SEARCH_TEXT,
)
from handlers_client import (
    client_start, client_categories, client_by_price, client_search,
    client_new, client_by_tag, client_view_bouquet, client_similar, client_back
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)


def main():
    init_db()
    logger.info("БД инициализирована")

    token = os.environ["BOT_TOKEN"]
    app = ApplicationBuilder().token(token).build()

    # Добавление букета — ConversationHandler
    add_conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(add_start, pattern="^add_bouquet$")],
        states={
            ADD_MEDIA: [
                MessageHandler(filters.PHOTO | filters.VIDEO, add_media),
                CallbackQueryHandler(add_media_done, pattern="^media_done$"),
            ],
            ADD_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_name)],
            ADD_COMPOSITION: [
                CallbackQueryHandler(add_composition_choice, pattern="^(comp_from_receipt|comp_manual|comp_skip)$"),
                CallbackQueryHandler(add_composition, pattern="^receipt_ok$"),
                MessageHandler(filters.PHOTO, add_composition),
                MessageHandler(filters.TEXT, add_composition),
            ],
            ADD_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_price)],
            ADD_TAGS_COLOR: [CallbackQueryHandler(add_tags_color, pattern="^(tag_color_|tags_next)")],
            ADD_TAGS_TYPE: [CallbackQueryHandler(add_tags_type, pattern="^(tag_type_|tags_next)")],
            ADD_TAGS_SEASON: [CallbackQueryHandler(add_tags_season, pattern="^(tag_season_|tags_next)")],
            ADD_TAGS_PACKAGE: [CallbackQueryHandler(add_tags_package, pattern="^(tag_package_|tags_next)")],
            ADD_COLLECTION: [MessageHandler(filters.TEXT, add_collection)],
            ADD_CONFIRM: [CallbackQueryHandler(add_confirm, pattern="^confirm_")],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CallbackQueryHandler(cancel, pattern="^cancel$"),
        ],
        allow_reentry=True,
    )

    # Поиск — ConversationHandler
    search_conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(search_start, pattern="^search_start$")],
        states={
            SEARCH_MODE: [
                CallbackQueryHandler(search_by_tags, pattern="^(search_by_tags|stag_)"),
                CallbackQueryHandler(search_by_text, pattern="^search_by_text$"),
                CallbackQueryHandler(do_search, pattern="^do_search$"),
                CallbackQueryHandler(search_reset, pattern="^search_reset$"),
            ],
            SEARCH_TEXT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, search_text_input)
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CallbackQueryHandler(cancel, pattern="^cancel$"),
        ],
        allow_reentry=True,
    )

    # Команды
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("addstaff", add_staff_cmd))
    app.add_handler(CommandHandler("staff", list_staff_cmd))

    # Conversations
    app.add_handler(add_conv)
    app.add_handler(search_conv)

    # Сотрудники — кнопки главного меню
    app.add_handler(CallbackQueryHandler(my_bouquets, pattern="^my_bouquets$"))
    app.add_handler(CallbackQueryHandler(all_bouquets, pattern="^all_bouquets$"))
    app.add_handler(CallbackQueryHandler(not_posted, pattern="^not_posted$"))

    # Просмотр и управление букетами (сотрудники)
    app.add_handler(CallbackQueryHandler(view_bouquet_staff, pattern="^staff_view_"))
    app.add_handler(CallbackQueryHandler(toggle_bouquet, pattern="^toggle_"))
    app.add_handler(CallbackQueryHandler(delete_bouquet_handler, pattern="^delete_"))
    app.add_handler(CallbackQueryHandler(confirm_delete, pattern="^confirm_delete_"))

    # Чеклист выкладки
    app.add_handler(CallbackQueryHandler(show_checklist, pattern="^checklist_view_"))
    app.add_handler(CallbackQueryHandler(mark_done, pattern="^done_"))

    # Клиентские хендлеры
    app.add_handler(CallbackQueryHandler(client_categories, pattern="^client_categories$"))
    app.add_handler(CallbackQueryHandler(client_by_price, pattern="^client_by_price$"))
    app.add_handler(CallbackQueryHandler(client_search, pattern="^client_search$"))
    app.add_handler(CallbackQueryHandler(client_new, pattern="^client_new$"))
    app.add_handler(CallbackQueryHandler(client_by_tag, pattern="^client_tag_"))
    app.add_handler(CallbackQueryHandler(client_view_bouquet, pattern="^client_view_"))
    app.add_handler(CallbackQueryHandler(client_similar, pattern="^similar_"))
    app.add_handler(CallbackQueryHandler(client_back, pattern="^client_back$"))

    # Заглушка для noop-кнопок (уже выложено)
    app.add_handler(CallbackQueryHandler(lambda u, c: u.callback_query.answer(), pattern="^noop$"))

    logger.info("Каталог-бот REN запущен")
    app.run_polling()


if __name__ == "__main__":
    main()
