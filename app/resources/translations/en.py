TRANSLATIONS: dict[str, str] = {
    # Toolbar
    "start_btn": "▶ Start",
    "stop_btn": "■ Stop",
    "faq_btn": "FAQ",

    # File inputs
    "wallets_label": "Wallets:",
    "proxy_label": "Proxy:   ",
    "tokens_label_input": "Tokens:  ",
    "browse_btn": "Browse",
    "file_not_loaded": "File not loaded",
    "n_addresses_loaded": "✓ {n} addresses loaded",
    "n_wallets_loaded": "✓ {n} wallets loaded",
    "n_proxies_loaded": "✓ {n} proxies loaded",
    "proxy_import_with_rejections": "{n} proxies loaded; {rejected} skipped. See the console for details.",
    "proxy_file_encoding_error": "Proxy file could not be read as UTF-8.",
    "n_tokens_loaded": "✓ {n} tokens loaded",
    "lines_skipped_suffix": "; lines skipped: {n}",
    "no_suitable_lines": "⚠ No suitable lines. Skipped: {n}",
    "error_fmt": "Error: {e}",

    # Files header (collector)
    "files_header": "<b>Files</b>",

    # Export group
    "export_group": "Export",
    "tokens_checkbox": "Tokens",
    "tokens_filter_label": "Tokens:",
    "filter_all": "All",
    "export_btn": "💾 Export",

    # Export dialogs
    "save_csv": "Save CSV",
    "save_json": "Save JSON",
    "save_xlsx": "Save XLSX",
    "save_error_title": "Save Error",
    "save_error_msg": "Could not save the file:\n{path}\n\nClose it in Excel and try again.",

    # Filter group (collector)
    "filters_group": "Filters",
    "min_value_label": "Min. token value ($):",
    "exclude_chains_label": "Exclude chains:",
    "slippage_label": "Slippage (%):",

    # Bridge group (collector)
    "bridge_group": "Bridge",
    "target_chains_label": "Target chains:",

    # Delays group (collector)
    "delays_group": "Delays",
    "delay_between_wallets_label": "Between wallets (sec):",

    # Exchange group (collector)
    "exchange_group": "Exchange Subaccount",
    "send_to_exchange_checkbox": "Send to exchange subaccount",
    "subaccounts_label": "Subaccounts:",
    "after_bridge_delay_label": "Delay after bridge (sec):",
    "wallets_subaccounts_mismatch": "⚠ Wallets: {w}, subaccounts: {s}",
    "n_subaccounts_loaded": "✓ {s} subaccounts loaded",

    # Twitter/Discord checker
    "status_label": "Status:",
    "format_label": "Format:",
    "proxy_label_checker": "Proxy:  ",
    "tokens_label_checker": "Tokens:  ",

    # Results table
    "cell_copied": "Copied",
    "search_placeholder": "Search...",
    "total_fmt": "Total: ${total:,.2f}",
    "export_csv_btn": "Export CSV",
    "export_json_btn": "Export JSON",
    "export_xlsx_btn": "Export XLSX",

    # Log widget
    "clear_log_btn": "Clear log",

    # File dialogs
    "select_wallets_file": "Select wallets file",
    "select_proxy_file": "Select proxy file",
    "select_subaccounts_file": "Select subaccounts file",
    "select_tokens_file": "Select tokens file",

    # RPC
    "rpc_url_label": "RPC URL:",

    # Chain picker
    "pick_chains_placeholder": "select chains...",
    "chain_search_placeholder": "Search…",

    # Placeholder view
    "placeholder_module_msg": "Module: {module_name}\n\nSettings will be added in the next iteration.",

    # SVM token filter
    "all_tokens": "All",
    "empty_results_title": "No results yet",
    "empty_results_subtitle": "Load a file and press Start to begin",
    "empty_log_title": "Log is empty",
    "empty_log_subtitle": "Activity will appear here during execution",

    # Drop zone
    "drop_hint": "Drop file here or click Browse",
    "select_file": "Select file",

    # Collector tooltips
    "min_value_tooltip": "Tokens below this USD value will be skipped",
    "slippage_tooltip": "Maximum allowed price slippage for swaps",
    "delay_min_tooltip": "Minimum delay between processing wallets",
    "delay_max_tooltip": "Maximum delay between processing wallets",
    "after_bridge_delay_tooltip": "Wait time after bridge before next operation",
    "parallel_wallets_label": "Wallets at once:",
    "parallel_wallets_tooltip": "How many wallets to process in parallel. Delays after swaps, bridges and between wallets apply within each worker. 1 — strictly one by one, as before",
    "exchange_pct_label": "Amount to exchange (% of balance):",
    "exchange_pct_tooltip": "Percent of the available balance on the target chain (minus transfer gas). From = To — fixed percent; different values — a random percent in the range for each wallet. 100% — send everything",
    "min_bridge_tooltip": "Skip bridge if balance is below this USD value",

    # Sidebar
    "sidebar_collapse_tooltip": "Collapse sidebar",
    "sidebar_expand_tooltip": "Expand sidebar",

    "freeze_log_tooltip": "Freeze log (pause auto-scroll)",

    "toast_finished_ok": "✓ Completed successfully",
    "toast_finished_errors": "⚠ Completed with errors",
    "toast_stopped": "■ Stopped: {done} of {total} checked",
    "toast_failed": "✗ Interrupted: {reason}",

    # Closing during a run
    "close_title": "Still running",
    "close_text": "The check is not finished yet.\n\nIf you close the window, the results will be lost. To keep them, press \"Keep running\", then Stop and export.",
    "close_text_funds": "The app is moving funds right now.\n\nIf you close the window, it will finish the current transfer and then close by itself. This may take a few minutes. Run the unfinished wallets again later.\n\nThe list of transfers will be lost. To keep it, press \"Keep running\", then Stop and export.",
    "close_stop_btn": "Stop and close",
    "close_stay_btn": "Keep running",
    "toast_closing": "Stopping. The window will close by itself, please do not turn off the computer.",

    # Validation
    "validation_no_wallets": "Load wallets file first",
    "validation_no_proxies": "Load proxies file first",
    "validation_no_tokens": "Load tokens file first",
    "validation_no_items": "Load input file first",

    # Log collapse
    "log_expand_btn": "▲ Log",
    "log_collapse_btn": "▼ Log",
}
