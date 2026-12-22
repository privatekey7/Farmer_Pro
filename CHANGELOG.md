# Что нового / What's new

**[Русский](#русский) | [English](#english)**

---

## Русский

### Версия 1.1.5 - 22.12.2026

- Таблица EVM Balance стала проще: адрес, статус, сумма, DeFi, главные токены и сети. Раньше часть колонок повторяла друг друга и обрезалась.
- Колонка Note появляется, только если есть что объяснить. Причина ошибки видна и при наведении на статус.
- Двойной клик по ячейке копирует полное значение, например весь адрес. Поиск и экспорт по-прежнему работают с полными данными.

### Версия 1.1.4 - 22.12.2026

#### Collector: исправления
- Если сеть уже приняла перевод, но ответила ошибкой «nonce too low», программа больше не отправляет его второй раз.
- При отправке на биржу деньги собираются и из остальных выбранных целевых сетей. Раньше они оставались на месте.
- Кошелёк, остановленный до перевода на биржу, показывается с ошибкой, а не как OK. Его нужно запустить ещё раз.

### Версия 1.1.3 - 22.12.2026

- **EVM Balance**: кошельки в таблице и в экспорте идут в том же порядке, что и в вашем файле. Скорость проверки прежняя.

### Версия 1.1.2 - 20.12.2026

#### EVM Balance Checker снова работает
Проверка почти всех кошельков заканчивалась статусами `unverified` и ошибками. Причина на стороне Rabby: главный запрос токенов он теперь ограничивает для всех сразу и часто отвечает ошибкой 429, а общий баланс и списки DeFi нередко приходят с чужими суммами. Программа под это переделана.

- Ошибка 429 от Rabby больше не валит проверку: запрос через секунду повторяется сам.
- Токены берутся из двух независимых запросов через разные прокси, количество каждого сверяется с блокчейном.
- Позиция в DeFi учитывается, только если Rabby показал её дважды и отдельный запрос по протоколу дал ту же сумму. Если в списке нашлась чужая позиция, весь список отбрасывается.
- Hyperliquid, Lighter и Polymarket по-прежнему берутся напрямую из их API.
- В колонке Note написано, почему у кошелька статус `unverified`.
- Кошельки с `unverified` и ошибкой перепроверяются в конце прогона.

На 243 кошельках через 100 прокси: все со статусом OK, около полутора минут на прогон, два прогона подряд совпали до цента. До исправления из 60 кошельков подтверждались только 5.

### Версия 1.1.1 — 26.09.2026

#### EVM Balance Checker — исправления
- Исправлены **завышенные балансы Hyperliquid**: спам-токены получали цену чужой пары
  (кошелёк с $0.35 показывал $4.6M).
- Теперь учитываются **DeFi-позиции в EVM-сетях** — стейкинг, лендинг, пулы ликвидности
  (TitanX, Recall, Aave, Pendle и др.). Раньше они не попадали в итог.
- Каждая DeFi-позиция **подтверждается повторно**: чужие позиции, которые Rabby иногда
  подставляет, отбрасываются.
- Заметно меньше статусов `unverified` и ошибок: неподтверждённые кошельки
  автоматически перепроверяются через 30 секунд.
- Скорость проверки подобрана под лимиты Rabby — без ошибок 429
  (около 1 кошелька одновременно на 3 прокси).

### Версия 1.1.0 — 24.09.2026

#### EVM Balance Checker — только честные балансы
- Балансы теперь **перепроверяются**: токены сверяются напрямую с блокчейном, а итог
  подтверждается двумя независимыми проверками через разные прокси. Больше никаких
  «чужих» или завышенных сумм.
- Позиции в **Hyperliquid, Lighter и Polymarket** берутся напрямую из этих сервисов.
- Новый статус **`unverified`** (оранжевый) — баланс не удалось надёжно подтвердить.
  Такой кошелёк не входит в общую сумму. Просто запустите проверку для него ещё раз.
- В таблице появились колонки **Tokens $** (токены) и **DeFi $** (позиции в протоколах).

#### Collector — надёжнее, безопаснее, быстрее
- **Своп только на нужную сумму** — программа больше не выдаёт токенам «бесконечное»
  разрешение на списание.
- **Защита от токенов-ловушек**: перед обменом своп проверяется «вхолостую». Токены,
  которые нельзя продать (honeypot, огромная комиссия), запоминаются и больше не трогаются.
- **Каждый кошелёк работает через свой прокси** — все запросы и транзакции. Кошельки
  не связываются между собой по IP. Нерабочие прокси отсеиваются автоматически.
- **Одна целевая сеть на кошелёк.** Если выбрано несколько целевых сетей, для каждого
  кошелька случайно выбирается одна — все средства собираются в неё.
- **Бридж выгоднее**: выбирается маршрут, после которого у вас останется больше денег.
  Бридж не делается, если комиссия съедает слишком большую часть суммы.
- Газ считается точнее — транзакции не «зависают» и не переплачивают.
- При обрыве связи транзакция безопасно отправляется повторно через другой сервер —
  без риска двойной отправки.
- **Новое: «Сумма на биржу (% от баланса)».** Можно отправлять не всё, а, например,
  случайно 90–95% с каждого кошелька. По умолчанию — 100% (как раньше).
- **Новое: «Кошельков одновременно»** (1–20). Ускоряет работу с большим списком.
  По умолчанию 1 — строго по очереди, как раньше.
- Если средства уже лежат в целевой сети, повторный запуск просто отправит их на биржу.
- Исправлен перевод на биржу, если адрес субаккаунта записан маленькими буквами.
- Исправлена работа в BNB Chain, Polygon и похожих сетях.
- Понятные итоги в таблице: **Swaps / Bridges** в виде «успешно/попыток»,
  **Swapped $**, **Bridged $**, **Refuel $**, **Target** (куда собраны средства).
- В логе — зелёные сообщения **Success** об успешных действиях и кнопка-фильтр для них.

#### Экспорт
- Строка **TOTAL** с итоговыми суммами (EVM, SVM, Collector).
- Collector: новый лист **Operations** — все отправленные транзакции с сетью, суммой,
  хэшем и статусом.
- Исправлены ошибки сохранения в CSV и XLSX у Collector.

#### Скорость
- **Proxy Checker**: 100 прокси проверяются примерно за 9 секунд (раньше ~60).
  Нерабочие прокси больше не считаются ошибкой запуска.
- **SVM Balance Checker**: 60 кошельков — примерно 8 секунд (раньше ~42).
- **Twitter Checker**: быстрее и стабильнее; при проблеме с прокси запрос
  автоматически повторяется через другой.

### Как обновиться
Если скачивали через `git`:
```bash
git pull
pip install -r requirements.txt
```
Если скачивали архивом — скачайте новый архив и распакуйте поверх старой папки.

---

## English

### Version 1.1.5 - 22.12.2026

- The EVM Balance table is simpler: address, status, total, DeFi, top tokens and chains. Some columns used to repeat each other and were cut off.
- The Note column appears only when there is something to explain. The reason for an error is also shown when you hover over the status.
- Double-click a cell to copy its full value, for example the whole address. Search and export still use the full data.

### Version 1.1.4 - 22.12.2026

#### Collector fixes
- If the network has already accepted a transfer but answers "nonce too low", it is no longer sent a second time.
- When sending to an exchange, funds on the other selected target chains are collected too. Before, they stayed where they were.
- A wallet stopped before the exchange transfer is shown as an error, not OK. It needs another run.

### Version 1.1.3 - 22.12.2026

- **EVM Balance**: wallets in the table and in the export follow the order of your file. The check is as fast as before.

### Version 1.1.2 - 20.12.2026

#### EVM Balance Checker works again
Almost every wallet ended up `unverified` or with an error. The cause is on Rabby's side: it now rate-limits the main token request for everyone and often answers 429, while the total balance and DeFi lists often come back with someone else's numbers. The checker was rebuilt around that.

- A 429 from Rabby no longer fails the check: the request is retried after a second.
- Tokens come from two independent requests through different proxies; every amount is checked on-chain.
- A DeFi position counts only if Rabby returns it twice and a separate protocol request gives the same value. If a list contains a foreign position, the whole list is dropped.
- Hyperliquid, Lighter and Polymarket still come straight from their own APIs.
- The Note column says why a wallet is `unverified`.
- `unverified` and failed wallets are rechecked at the end of the run.

243 wallets through 100 proxies: all OK, about a minute and a half per run, two runs in a row matched to the cent. Before the fix only 5 of 60 wallets were confirmed.

### Version 1.1.1 — 26.09.2026

#### EVM Balance Checker — fixes
- Fixed **inflated Hyperliquid balances**: spam tokens were priced by another trading
  pair (a $0.35 wallet showed $4.6M).
- **DeFi positions on EVM chains** are now counted — staking, lending, liquidity pools
  (TitanX, Recall, Aave, Pendle and more). Previously they were missing from the total.
- Every DeFi position is **double-checked**: foreign positions that Rabby sometimes
  returns are dropped.
- Far fewer `unverified` statuses and errors: unconfirmed wallets are rechecked
  automatically after 30 seconds.
- Check speed is tuned to Rabby limits — no 429 errors
  (about 1 wallet at a time per 3 proxies).

### Version 1.1.0 — 24.09.2026

#### EVM Balance Checker — only honest balances
- Balances are now **double-checked**: tokens are verified directly on-chain, and the
  total is confirmed by two independent checks through different proxies. No more
  "someone else's" or inflated amounts.
- **Hyperliquid, Lighter and Polymarket** positions come directly from those services.
- New **`unverified`** status (orange) — the balance could not be reliably confirmed.
  Such a wallet is not included in the total. Just check it again.
- New table columns: **Tokens $** (tokens) and **DeFi $** (protocol positions).

#### Collector — more reliable, safer, faster
- **Approve only the swap amount** — no more "unlimited" token approvals.
- **Scam-token protection**: every swap is simulated first. Tokens that can't be sold
  (honeypots, huge fees) are remembered and skipped from then on.
- **Each wallet uses its own proxy** for all requests and transactions. Wallets are not
  linked by IP. Dead proxies are filtered out automatically.
- **One target chain per wallet.** If several target chains are selected, one is picked
  at random for each wallet and all funds are collected there.
- **Smarter bridging**: the route that leaves you the most money is chosen. No bridge is
  made if the fee would eat too much of the amount.
- More accurate gas — transactions don't get stuck and don't overpay.
- If the connection drops, the transaction is safely re-sent through another server —
  no risk of double sending.
- **New: "Amount to exchange (% of balance)".** Send not everything but, for example, a
  random 90–95% from each wallet. Default is 100% (as before).
- **New: "Wallets at once"** (1–20). Speeds up large wallet lists.
  Default is 1 — one by one, as before.
- If funds are already on the target chain, a re-run simply sends them to the exchange.
- Fixed exchange transfers when the subaccount address is written in lowercase.
- Fixed BNB Chain, Polygon and similar networks.
- Clearer results: **Swaps / Bridges** as "successful/attempts", **Swapped $**,
  **Bridged $**, **Refuel $**, **Target** (where funds were collected).
- Green **Success** messages in the log, plus a filter button for them.

#### Export
- **TOTAL** row with totals (EVM, SVM, Collector).
- Collector: new **Operations** sheet — every sent transaction with chain, amount,
  hash and status.
- Fixed Collector CSV and XLSX saving errors.

#### Speed
- **Proxy Checker**: 100 proxies in about 9 seconds (was ~60). Dead proxies no longer
  mark the run as failed.
- **SVM Balance Checker**: 60 wallets in about 8 seconds (was ~42).
- **Twitter Checker**: faster and more stable; on a proxy problem the request is
  automatically retried through another proxy.

### How to update
If you installed with `git`:
```bash
git pull
pip install -r requirements.txt
```
If you downloaded an archive — download the new one and unpack it over the old folder.
