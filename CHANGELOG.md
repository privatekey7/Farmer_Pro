# Что нового / What's new

**[Русский](#русский) | [English](#english)**

---

## Русский

### Версия 1.1.6 - 22.12.2026

#### Collector
- Бридж не отправляется, если баланс целевой сети не удалось прочитать. Раньше старые деньги в этой сети принимались за пришедшие, и перевод на биржу уходил раньше времени.
- Сбой в одной сети не останавливает кошелёк: остальные сети и биржа обрабатываются дальше, список отправленных транзакций не теряется.
- Если на биржу ничего не ушло, кошелёк показывается с ошибкой, а не как OK.
- Пока отправленный на газ перевод в пути, второй из другой сети не отправляется.
- Новые колонки: **Exchange $** (сколько ушло на биржу) и **Note** (почему деньги остались в сети).
- Сид-фраза с опечаткой больше не попадает в текст ошибки, таблицу, экспорт и лог. Если вы видели фразу в файле экспорта, удалите этот файл.

#### Проверки
- **Twitter**: каждый токен проверяется сам по себе. Раньше через один прокси могли несколько раз проверить первый токен, поэтому старые результаты лучше перепроверить.
- **SVM Balance**: в сеть уходят только адреса Solana. Ключи и сид-фразы, случайно попавшие в файл, пропускаются.
- **SVM Balance**: учитываются токены Token-2022, а мусорные токены из пулов без денег больше не завышают сумму.
- **Discord**: блокировка прокси больше не выдаётся за отключённый аккаунт, токен проверяется через другой прокси.
- После «Стоп» всё проверенное остаётся в таблице. Строки идут в порядке вашего файла, в том числе в Proxy Checker.
- В SVM, Twitter и Discord причина ошибки видна в колонке Note и попадает в экспорт.

#### Программа
- Если закрыть окно во время работы, программа переспросит. Collector сначала закончит начатый перевод, потом окно закроется само. Раньше кошелёк обрывался на середине.
- В README указана комиссия Collector: 0,5% с каждой операции обмена или бриджа, это поддержка автора. Размер не менялся.
- Во время работы можно открыть другую вкладку: результаты попадут туда, где вы нажали «Старт».
- Если работа прервалась или вы нажали «Стоп», программа так и пишет и показывает причину. Раньше было «Выполнено успешно».
- Файлы из «Блокнота» читаются с первой строки, ключи без `0x` принимаются. При загрузке видно, сколько строк пропущено.
- Если файл экспорта открыт в Excel, программа просит его закрыть. Раньше он молча не сохранялся.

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

### Version 1.1.6 - 22.12.2026

#### Collector
- A bridge is not sent if the balance on the target chain could not be read. Before, old funds there were taken for the arrived ones and the exchange transfer left too early.
- A failure on one chain no longer stops the wallet: the other chains and the exchange are still processed, and the list of sent transactions is kept.
- If nothing reached the exchange, the wallet is shown as an error, not OK.
- While a gas top-up is on its way, a second one from another chain is not sent.
- New columns: **Exchange $** (how much went to the exchange) and **Note** (why funds stayed on a chain).
- A seed phrase with a typo no longer ends up in the error text, table, export and log. If you have seen a phrase in an exported file, delete that file.

#### Checkers
- **Twitter**: every token is checked on its own. Before, the first token could be checked several times through the same proxy, so it is worth rechecking old results.
- **SVM Balance**: only Solana addresses are sent to the network. Keys and seed phrases that got into the file by accident are skipped.
- **SVM Balance**: Token-2022 tokens are counted, and junk tokens from empty pools no longer inflate the total.
- **Discord**: a blocked proxy is no longer reported as a disabled account; the token is checked through another proxy.
- After Stop everything already checked stays in the table. Rows follow the order of your file, Proxy Checker included.
- In SVM, Twitter and Discord the reason for an error is shown in the Note column and exported.

#### App
- If you close the window during a run, the app asks first. The Collector finishes the current transfer, then the window closes by itself. Before, the wallet was cut off halfway.
- The README now states the Collector fee: 0.5% on every swap or bridge operation, it supports the author. The amount has not changed.
- You can open another tab during a run: the results go to the tab where you pressed Start.
- If a run fails or you press Stop, the app says so and shows the reason. Before, it said "Completed successfully".
- Files saved in Notepad are read from the first line, and keys without `0x` are accepted. On loading you see how many lines were skipped.
- If the export file is open in Excel, the app asks you to close it. Before, it silently was not saved.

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
