TRANSLATIONS: dict[str, str] = {
    # Toolbar
    "start_btn": "▶ Старт",
    "stop_btn": "■ Стоп",
    "faq_btn": "FAQ",

    # File inputs
    "wallets_label": "Кошельки:",
    "proxy_label": "Прокси:   ",
    "tokens_label_input": "Токены:  ",
    "browse_btn": "Обзор",
    "file_not_loaded": "Файл не загружен",
    "n_addresses_loaded": "✓ {n} адресов загружено",
    "n_wallets_loaded": "✓ {n} кошельков загружено",
    "n_proxies_loaded": "✓ {n} прокси загружено",
    "proxy_import_with_rejections": "Прокси загружено: {n}; пропущено: {rejected}. Подробности в консоли.",
    "proxy_file_encoding_error": "Не удалось прочитать файл прокси в кодировке UTF-8.",
    "n_tokens_loaded": "✓ {n} токенов загружено",
    "lines_skipped_suffix": "; пропущено строк: {n}",
    "no_suitable_lines": "⚠ Подходящих строк нет. Пропущено: {n}",
    "error_fmt": "Ошибка: {e}",

    # Files header (collector)
    "files_header": "<b>Файлы</b>",

    # Export group
    "export_group": "Экспорт",
    "tokens_checkbox": "Токены",
    "tokens_filter_label": "Токены:",
    "filter_all": "Все",
    "export_btn": "💾 Экспорт",

    # Export dialogs
    "save_csv": "Сохранить CSV",
    "save_json": "Сохранить JSON",
    "save_xlsx": "Сохранить XLSX",
    "save_error_title": "Ошибка сохранения",
    "save_error_msg": "Не удалось сохранить файл:\n{path}\n\nЗакройте его в Excel и повторите.",

    # Filter group (collector)
    "filters_group": "Фильтры",
    "min_value_label": "Мин. стоимость токена ($):",
    "exclude_chains_label": "Исключить сети:",
    "slippage_label": "Slippage (%):",

    # Bridge group (collector)
    "bridge_group": "Бридж",
    "target_chains_label": "Целевые сети:",

    # Delays group (collector)
    "delays_group": "Задержки",
    "delay_between_wallets_label": "Между кошельками (сек):",

    # Exchange group (collector)
    "exchange_group": "Субаккаунт биржи",
    "send_to_exchange_checkbox": "Отправить на субаккаунт биржи",
    "subaccounts_label": "Субаккаунты:",
    "after_bridge_delay_label": "Задержка после бриджа (сек):",
    "wallets_subaccounts_mismatch": "⚠ Кошельков: {w}, субаккаунтов: {s}",
    "n_subaccounts_loaded": "✓ {s} субаккаунтов загружено",

    # Twitter/Discord checker
    "status_label": "Статус:",
    "format_label": "Формат:",
    "proxy_label_checker": "Прокси:  ",
    "tokens_label_checker": "Токены:  ",

    # Results table
    "cell_copied": "Скопировано",
    "search_placeholder": "Поиск...",
    "total_fmt": "Итого: ${total:,.2f}",
    "export_csv_btn": "Экспорт CSV",
    "export_json_btn": "Экспорт JSON",
    "export_xlsx_btn": "Экспорт XLSX",

    # Log widget
    "clear_log_btn": "Очистить лог",

    # File dialogs
    "select_wallets_file": "Выбрать файл кошельков",
    "select_proxy_file": "Выбрать файл прокси",
    "select_subaccounts_file": "Выбрать файл субаккаунтов",
    "select_tokens_file": "Выбрать файл токенов",

    # RPC
    "rpc_url_label": "RPC URL:",

    # Chain picker
    "pick_chains_placeholder": "выберите сети...",
    "chain_search_placeholder": "Поиск…",

    # Placeholder view
    "placeholder_module_msg": "Модуль: {module_name}\n\nНастройки будут добавлены в следующей итерации.",

    # SVM token filter
    "all_tokens": "Все",
    "empty_results_title": "Результатов пока нет",
    "empty_results_subtitle": "Загрузите файл и нажмите Старт",
    "empty_log_title": "Лог пуст",
    "empty_log_subtitle": "Активность появится здесь во время выполнения",

    # Drop zone
    "drop_hint": "Перетащите файл сюда или нажмите Обзор",
    "select_file": "Выбрать файл",

    # Collector tooltips
    "min_value_tooltip": "Токены дешевле этой суммы в USD будут пропущены",
    "slippage_tooltip": "Максимально допустимое проскальзывание цены при свапе",
    "delay_min_tooltip": "Минимальная задержка между обработкой кошельков",
    "delay_max_tooltip": "Максимальная задержка между обработкой кошельков",
    "after_bridge_delay_tooltip": "Время ожидания после бриджа перед следующей операцией",
    "parallel_wallets_label": "Кошельков одновременно:",
    "parallel_wallets_tooltip": "Сколько кошельков обрабатывать параллельно. Паузы после свопов, бриджей и между кошельками соблюдаются внутри каждого потока. 1 — строго по очереди, как раньше",
    "exchange_pct_label": "Сумма на биржу (% от баланса):",
    "exchange_pct_tooltip": "Процент от доступного баланса в целевой сети (за вычетом газа на перевод). От = До — фиксированный процент; разные значения — случайный процент в диапазоне для каждого кошелька. 100% — отправить всё",
    "min_bridge_tooltip": "Пропустить бридж если баланс ниже этой суммы в USD",

    # Sidebar
    "sidebar_collapse_tooltip": "Свернуть панель",
    "sidebar_expand_tooltip": "Развернуть панель",

    "freeze_log_tooltip": "Заморозить лог (пауза авто-прокрутки)",

    "toast_finished_ok": "✓ Выполнено успешно",
    "toast_finished_errors": "⚠ Выполнено с ошибками",
    "toast_stopped": "■ Остановлено: проверено {done} из {total}",
    "toast_failed": "✗ Прервано: {reason}",

    # Closing during a run
    "close_title": "Работа ещё идёт",
    "close_text": "Проверка ещё не закончена.\n\nЕсли закрыть окно, результаты пропадут. Чтобы их сохранить, нажмите «Продолжить работу», потом «Стоп» и экспорт.",
    "close_text_funds": "Программа сейчас переводит деньги.\n\nЕсли закрыть окно, она закончит начатый перевод и закроется сама. Это может занять несколько минут. Кошельки, до которых дело не дошло, запустите потом ещё раз.\n\nСписок переводов пропадёт. Чтобы его сохранить, нажмите «Продолжить работу», потом «Стоп» и экспорт.",
    "close_stop_btn": "Остановить и закрыть",
    "close_stay_btn": "Продолжить работу",
    "toast_closing": "Останавливаю работу. Окно закроется само, не выключайте компьютер.",

    # Validation
    "validation_no_wallets": "Сначала загрузите файл кошельков",
    "validation_no_proxies": "Сначала загрузите файл прокси",
    "validation_no_tokens": "Сначала загрузите файл токенов",
    "validation_no_items": "Сначала загрузите входной файл",

    # Log collapse
    "log_expand_btn": "▲ Лог",
    "log_collapse_btn": "▼ Лог",
}
