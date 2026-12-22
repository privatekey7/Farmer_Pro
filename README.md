# FarmerPro
<img width="1193" height="727" alt="Снимок экрана 2026-04-20 150801" src="https://github.com/user-attachments/assets/2bcfb31c-2c54-4203-9747-c21c440e6b54" />

**[English](#english) | [Русский](#русский)**

---

## English

A modular desktop tool for managing crypto accounts and wallets.

| Module | Description |
|--------|-------------|
| EVM Balance Checker | Check balances of EVM wallets across networks |
| SVM Balance Checker | Check balances of Solana wallets |
| Token Collector | Collect tokens from wallets via swap and bridge, then send them to an exchange |
| Proxy Checker | Check proxy availability and quality |
| Twitter Checker | Check Twitter/X account status |
| Discord Token Checker | Check Discord token status |

### What's new in v1.1.6 (22.12.2026)

- **Collector**: one failed chain no longer stops the wallet, a wallet that sent nothing to the exchange is not shown as OK,
  new **Exchange $** and **Note** columns.
- **Twitter**: every token is checked on its own; it is worth rechecking old results.
- **SVM Balance**: keys from the file never leave your computer, Token-2022 is counted, junk tokens do not inflate the total.
- **App**: results no longer land in another tab, Stop keeps what was checked, failures show the reason.

### What's new in v1.1.5 (22.12.2026)

- **EVM Balance**: a cleaner results table without repeated and cut-off columns. Double-click copies the full address.

### What's new in v1.1.4 (22.12.2026)

- **Collector**: no double transfer after a "nonce too low" reply, funds on all selected target chains reach the exchange,
  a wallet stopped halfway is no longer shown as OK.

### What's new in v1.1.3 (22.12.2026)

- **EVM Balance**: wallets in the table and in the export follow the order of your file. The check is as fast as before.

### What's new in v1.1.2 (20.12.2026)

- **EVM Balance** works again: Rabby's rate limits (429) are retried, foreign balances from Rabby are filtered out,
  243 wallets are checked in about a minute and a half with no `unverified`. The Note column explains any `unverified` status.

### What's new in v1.1.1 (26.09.2026)

- **EVM Balance** — fixed inflated Hyperliquid balances; DeFi positions on EVM chains (staking, lending, pools)
  are now counted and double-checked; far fewer `unverified` and errors.

### What's new in v1.1.0 (24.09.2026)

- **EVM Balance** — balances are double-checked on-chain, no more fake or inflated totals. New `unverified` status.
- **Collector** — safer swaps, scam-token protection, own proxy per wallet, smarter bridging.
  New settings: **Amount to exchange (% of balance)** and **Wallets at once**.
- **Export** — `TOTAL` row and a new **Operations** sheet with all Collector transactions.
- **Proxy / SVM / Twitter checkers** — several times faster.

Full list: [CHANGELOG.md](CHANGELOG.md)

### Installation

```bash
git clone https://github.com/privatekey7/Farmer_Pro.git
cd Farmer_Pro
pip install -r requirements.txt
python main.py
```

### Supporting the author

Collector charges **0.5%** on every swap or bridge operation. This is how you support the author and the development of the app. All other modules are free.

### Proxy file

Use one entry per line. Blank lines and lines beginning with `#` are ignored.
All modules accept `host:port`, `host:port:user:pass`, `user:pass:host:port`,
`user:pass@host:port`, and `host:port@user:pass`, with an optional
`http://`, `https://`, `socks5://`, or `socks5h://` prefix. With no prefix,
the app uses HTTP to reach the proxy; it can still tunnel HTTPS traffic.
Put IPv6 addresses in brackets (for example, `[2001:db8::1]:8080`).
If a password makes the format ambiguous, use a URL such as
`http://user:p%40ss%3Aword@proxy.example:8080`.
SOCKS4 is not supported; use a SOCKS5 or HTTP endpoint instead.
The app shows how many lines it skipped and logs their line numbers to the console.

### Updating

```bash
git pull
pip install -r requirements.txt
```

For detailed documentation visit: https://privatekey7.gitbook.io/farmerpro-en/

---

## Русский

Модульный десктопный инструмент для работы с крипто-аккаунтами и кошельками.

| Модуль | Описание |
|--------|----------|
| EVM Balance Checker | Проверка балансов EVM-кошельков по сетям |
| SVM Balance Checker | Проверка балансов Solana-кошельков |
| Token Collector | Сбор токенов с кошельков через свап и бридж и отправка на биржу |
| Proxy Checker | Проверка работоспособности прокси |
| Twitter Checker | Проверка статуса Twitter/X аккаунтов |
| Discord Token Checker | Проверка статуса Discord токенов |

### Что нового в v1.1.6 (22.12.2026)

- **Collector**: сбой в одной сети не останавливает кошелёк, кошелёк без перевода на биржу не показывается как OK,
  новые колонки **Exchange $** и **Note**.
- **Twitter**: каждый токен проверяется сам по себе, старые результаты лучше перепроверить.
- **SVM Balance**: ключи из файла не уходят в сеть, учитываются токены Token-2022, мусорные токены не завышают сумму.
- **Программа**: результаты не попадают в чужую вкладку, после «Стоп» всё проверенное остаётся, при сбое видна причина.

### Что нового в v1.1.5 (22.12.2026)

- **EVM Balance**: таблица без повторов и обрезанных колонок. Двойной клик копирует полный адрес.

### Что нового в v1.1.4 (22.12.2026)

- **Collector**: перевод не уходит второй раз после ответа «nonce too low», на биржу попадают деньги из всех выбранных целевых сетей,
  остановленный на полпути кошелёк больше не показывается как OK.

### Что нового в v1.1.3 (22.12.2026)

- **EVM Balance**: кошельки в таблице и в экспорте идут в том же порядке, что и в вашем файле. Скорость проверки прежняя.

### Что нового в v1.1.2 (20.12.2026)

- **EVM Balance** снова работает: ошибки 429 от Rabby повторяются сами, чужие суммы из Rabby отсеиваются.
  243 кошелька проверяются примерно за полторы минуты без `unverified`. Если статус всё же `unverified`, причина в колонке Note.

### Что нового в v1.1.1 (26.09.2026)

- **EVM Balance** — исправлены завышенные балансы Hyperliquid; DeFi-позиции в EVM-сетях (стейкинг, лендинг, пулы)
  теперь учитываются и перепроверяются; заметно меньше `unverified` и ошибок.

### Что нового в v1.1.0 (24.09.2026)

- **EVM Balance** — балансы перепроверяются в блокчейне, больше никаких фейковых или завышенных сумм. Новый статус `unverified`.
- **Collector** — безопасные свапы, защита от токенов-ловушек, свой прокси на каждый кошелёк, выгодные бриджи.
  Новые настройки: **Сумма на биржу (% от баланса)** и **Кошельков одновременно**.
- **Экспорт** — строка `TOTAL` и новый лист **Operations** со всеми транзакциями Collector.
- **Proxy / SVM / Twitter чекеры** — в несколько раз быстрее.

Полный список: [CHANGELOG.md](CHANGELOG.md)

### Установка

```bash
git clone https://github.com/privatekey7/Farmer_Pro.git
cd Farmer_Pro
pip install -r requirements.txt
python main.py
```

### Поддержка автора

Collector берёт **0,5%** с каждой операции обмена или бриджа. Так вы поддерживаете автора и развитие программы. Остальные модули бесплатные.

### Файл прокси

Указывайте по одному прокси на строку. Пустые строки и строки с `#` в начале
пропускаются. Все модули принимают `host:port`, `host:port:user:pass`,
`user:pass:host:port`, `user:pass@host:port` и `host:port@user:pass`.
Можно добавить префикс `http://`, `https://`, `socks5://` или `socks5h://`.
По умолчанию используется HTTP для подключения к прокси, в том числе
для HTTPS-трафика. IPv6 пишется в квадратных скобках: `[2001:db8::1]:8080`.
Если пароль затрудняет разбор строки, используйте URL, например
`http://user:p%40ss%3Aword@proxy.example:8080`.
SOCKS4 не поддерживается: используйте SOCKS5 или HTTP.
Приложение показывает число пропущенных строк и выводит их номера в консоль.

### Обновление

```bash
git pull
pip install -r requirements.txt
```

Подробная документация: https://privatekey7.gitbook.io/farmerpro-ru/

## Автор

Канал в Telegram: [@privatekey_ai](https://t.me/privatekey_ai) — Claude Code, ИИ-агенты и новые нейросети на практике.
Вопросы и предложения — в [чате канала](https://t.me/privatekey_ai_chat).
