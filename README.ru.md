# Paymos Python SDK — официальный Python-клиент

[English](README.md) | [简体中文](README.zh-CN.md) | **Русский** | [Español](README.es.md) | [Deutsch](README.de.md) | [Türkçe](README.tr.md)

Официальный клиент на Python 3.10+ для Paymos Merchant API. Поддерживает подпись запросов по HMAC, счета, выводы, балансы, постоянные кошельки для каждого клиента с лентой пополнений, ограниченные курсорные итераторы, типизированные ошибки, безопасные повторы и проверку вебхуков по сырому телу запроса.

[![Видео: быстрый старт с Paymos API за 10 минут — от песочницы до подписанных вебхуков](https://i.ytimg.com/vi/aHQfHszuRBo/maxresdefault.jpg)](https://www.youtube.com/watch?v=aHQfHszuRBo)

> **Видеообзор (1:22, субтитры на 6 языках):** [Смотреть на YouTube](https://www.youtube.com/watch?v=aHQfHszuRBo)

```bash
pip install paymos-sdk
```

```python
import os

from paymos import InvoiceProduct, Paymos

paymos = Paymos(
    api_key=os.environ["PAYMOS_API_KEY"],
    api_secret=os.environ["PAYMOS_API_SECRET"],
)

# Compatible amount-only call (products omitted or None)
invoice = paymos.invoices.create(
    project_id="prj_...",
    amount="10.00",
    currency="USD",
    external_order_id="order_123",
)
```

Передавайте суммы десятичными строками.

### Позиции заказа (`products[]`)

Передайте необязательную последовательность словарей `InvoiceProduct` (`1..50` позиций) через `products`, чтобы показать состав заказа на странице Hosted Checkout, либо опустите `products` / передайте `products=None` для совместимого счёта только на общую сумму (`amount-only`). Для каждой позиции обязательны `title` (до 200 скалярных значений Unicode), положительный int32 `quantity` и десятичная строка `unit_amount` в валюте счёта; `description` (обычный текст, до 2000 скаляров) необязателен, допускает `None` и не отправляется по сети при значении `None`.

```python
# 1-item invoice with optional description
single_item: InvoiceProduct = {
    "title": "Studio Pro",
    "description": "One-month access",
    "quantity": 2,
    "unit_amount": "24.50",
}
single_invoice = paymos.invoices.create(
    project_id="prj_...",
    amount="47.00",
    currency="USD",
    external_order_id="order_product_single",
    products=[single_item],
)

# Multi-item cart including a minimal 3-field item (no description)
cart_invoice = paymos.invoices.create(
    project_id="prj_...",
    amount="59.00",
    currency="USD",
    external_order_id="order_product_multi",
    products=[
        single_item,
        {"title": "Priority Support", "quantity": 1, "unit_amount": "12.00"},
    ],
)

for item in cart_invoice["order"].get("products", []):
    print(item["title"], item["quantity"], item["unit_amount"])
```

- **Итоговая сумма берётся из `amount`:** `amount` задаёт точную сумму заказа и никогда не пересчитывается из `sum(quantity * unit_amount)`.
- **Повторный запрос после первого успеха:** первый успешный вызов фиксирует `order["products"]` на счёте. Повтор с тем же `external_order_id` и неизменными `(amount, currency, network)` вернёт HTTP 200 с исходным счётом и исходным `order["products"]`, даже если список `products` изменился; смена `(amount, currency, network)` выбросит `ConflictError` (`409 invoice_idempotency_conflict`). В старых счетах и счетах `amount-only` ключа `order["products"]` нет.
- **Вебхуки:** подписанные вебхуки по счетам не содержат `products`.

Метод `list()` возвращает одну страницу по курсору; `iterate()` лениво листает курсоры и по умолчанию останавливается после 100 страниц.

```python
for invoice in paymos.invoices.iterate(status=["paid", "paid_over"], max_pages=10):
    print(invoice["invoice_id"])
```

Платёжный канал — персональный набор многоразовых адресов пополнения одного плательщика. Создайте канал, прочитайте его сети, а затем опрашивайте ленту подтверждённых пополнений и сохраняйте курсор:

```python
channel = paymos.payment_channels.create(project_id="prj_...", external_id="customer_42")
for rail in channel["networks"]:
    print(rail["network"], rail["status"], rail.get("address", "not provisioned yet"))

feed = paymos.payment_channel_deposits.read(cursor=saved_cursor, limit=100)
for deposit in feed["items"]:
    credit_deposit(deposit)  # one credit per deposit["id"], see below
save_cursor(feed["next_cursor"])
```

Лента и вебхук сообщают об одних и тех же пополнениях, поэтому оба потока идут через одну функцию `credit_deposit` с ключом по собственному `id` пополнения (`pcd_...`). Пример для SQL-хранилища (`credited_deposits.deposit_id` — первичный ключ, синтаксис PostgreSQL):

```python
def credit_deposit(deposit):
    if not deposit["is_final"] or deposit["project_id"] != MY_PROJECT_ID or deposit["is_test"] != MY_IS_TEST:
        return
    with db.transaction() as tx:
        # The insert and the balance update commit together or not at all. A second
        # delivery, a second endpoint's copy, or a re-read feed page inserts nothing.
        inserted = tx.execute(
            "INSERT INTO credited_deposits (deposit_id, payer, amount) VALUES (%s, %s, %s::numeric)"
            " ON CONFLICT (deposit_id) DO NOTHING",
            (deposit["id"], deposit["payment_channel_external_id"], deposit["net"]),
        )
        if inserted.rowcount == 1:
            tx.execute(
                "UPDATE balances SET amount = amount + %s::numeric WHERE payer = %s",
                (deposit["net"], deposit["payment_channel_external_id"]),
            )
```

Четыре детали, на которых легко ошибиться, если действовать наугад. Повторный вызов с тем же `external_id` возвращает **тот же** канал — код `200` вместо `201`, и в обоих ответах приходит объект канала, так что вызывать метод на каждой оплате безопасно: повтор не создаёт дубль и не считается ошибкой. Ключ `address` у сети отсутствует, пока сеть не завершит выпуск адреса, и после появления уже не меняется — отсутствие адреса значит «ещё готовится», а не «адреса нет». Отсутствующий `minimum_deposit` значит «сейчас нельзя рассчитать минимум», никогда «минимума нет» — если принять его за ноль, клиент сможет отправить перевод ниже актуального минимума, и он не зачислится. Наконец, `next_cursor` никогда не пустой, даже на странице без элементов: сохраните его и продолжайте с него, не крутите цикл до ложного значения, как делает `iterate()` в обычных списках — такой цикл либо зависнет бесконечно, либо остановится на первой пустой странице и незаметно сорвёт сверку. Поле `confirmed_from` задаёт нижнюю границу только для первого запроса; дальше продолжение идёт исключительно по сохранённому курсору.

### Каталог, курсы и методы оплаты

```python
# Публичный каталог активов и сетей — GET /v1/catalog (без API-ключа и HMAC-заголовков)
catalog = paymos.catalog.get()

# Актуальные курсы — GET /v1/rates (ключ pk_ или rk_)
rates = paymos.rates.get(currency=["USDT", "USDC"], fiat=["USD", "EUR"])

# Методы оплаты проекта и payment_window_seconds — GET /v1/projects/{project_id}/payment-methods (ключ pk_)
methods = paymos.projects.payment_methods("prj_...")
print(methods["payment_window_seconds"], len(methods["items"]))
```

### Выводы, оценка комиссии и идемпотентность

С ключом выплат (`rk_test_...` или `rk_live_...`) проверьте доступные сети, минимумы, комиссии и оценку адреса (`warm`/`cold`) до создания вывода:

```python
from paymos import ConflictError

options = paymos.withdrawals.options()
estimate = paymos.withdrawals.estimate(
    currency="USDT",
    network="TRC20",
    destination_address="TLa2f6VPqDgRE67v1736s7bJ8Ray5wYjU7",
    amount="50.00",
)
print(estimate["fee"], estimate["destination_state"], estimate["total_debit"], estimate["blockers"])

try:
    withdrawal = paymos.withdrawals.create(
        destination_address="TLa2f6VPqDgRE67v1736s7bJ8Ray5wYjU7",
        network="TRC20",
        currency="USDT",
        amount="50.00",
        external_order_id="payout_2026_05_01_001",
        max_fee="2.00",  # необязательный потолок комиссии
    )
except ConflictError as err:
    if err.code == "withdrawal_fee_exceeded":
        print(err.actual_fee, err.max_fee)
    elif err.code == "withdrawal_idempotency_conflict":
        print(err.existing_withdrawal_id, err.conflicting_fields)
    raise

# После отправки транзакции элементы списка содержат tx_hash и explorer_url
page = paymos.withdrawals.list(status=["completed"], limit=20)
for item in page["items"]:
    print(item["withdrawal_id"], item.get("tx_hash"), item.get("explorer_url"))
```

Параметр `max_fee` отклонит вывод с кодом `409 withdrawal_fee_exceeded` (`err.actual_fee`, `err.max_fee`), если текущая комиссия сети превысит заданный предел. В `withdrawals.create` при повторе действует строгая проверка параметров: тот же `external_order_id` с прежними параметрами вернёт HTTP `200` и заголовок `Idempotent-Replayed: true`, а изменённые параметры поднимут `ConflictError` (`409 withdrawal_idempotency_conflict`) с `err.existing_withdrawal_id` и `err.conflicting_fields`.

Ошибки API выбрасывают типизированные подклассы `ApiError` и сохраняют HTTP-статус, детали ошибки (problem details), поле, код ошибки, заголовки и значение `Retry-After`. Транспорт по умолчанию не переходит по редиректам: подписанный запрос уходит только на `base_url`, а ответ `3xx` поднимает `ApiError` с этим статусом. Параметр `timeout` (в секундах, по умолчанию 30) ограничивает каждую блокирующую сокетную операцию — подключение и каждое чтение — а не весь запрос целиком: сервер, отдающий данные медленно, способен растянуть одну попытку дольше `timeout`. Повторы добавляют собственные попытки.

Проверяйте подпись вебхуков по точному сырому телу запроса до разбора JSON:

```python
from paymos import WebhookVerifier

event = WebhookVerifier(os.environ["PAYMOS_WEBHOOK_SECRET"]).construct_event(
    request.headers["X-Webhook-Signature"], request.get_data()
)
```

Все три события `payment_channel.deposit.*` передают в `data` полный объект пополнения платёжного канала. Метод `construct_event` возвращает `data` без уточнения типа, поэтому приведите его к `PaymentChannelDeposit` явно:

```python
from typing import cast

from paymos import PaymentChannelDeposit

if event["event_type"] == "payment_channel.deposit.confirmed":
    deposit = cast(PaymentChannelDeposit, event["data"])
    if deposit["is_final"]:
        credit_deposit(deposit)  # once per deposit["id"], shared with the feed
```

Поле `event["event_id"]` определяет конкретную доставку, а не платёж. Paymos создаёт отдельное событие со своим `event_id` для каждого подписанного эндпоинта, и каждое следующее событие по тому же счёту или пополнению тоже получает новый `event_id`. Сохраняйте `event_id`, чтобы отсекать повторные доставки, но зачисление и выдачу заказа привязывайте к бизнес-идентификатору: счёту/заказу (`data["invoice_id"]`, `data["order"]["external_id"]`) для событий счетов и `id` пополнения для событий каналов. Записывайте этот ключ в одной транзакции БД с обновлением заказа или баланса.

События `confirming` и `reorged` носят информационный характер и могут приходить не по порядку — `confirming` способен прийти позже `confirmed` по тому же пополнению, а после `reorged` может прийти новый `confirmed`. Зачисляйте средства только по `payment_channel.deposit.confirmed` при `is_final == True` и не позволяйте информационным событиям откатывать статус уже подтверждённого пополнения: зачисление на `confirming` выдаёт товар под перевод, который реорганизация блокчейна ещё может отменить.

Никогда не используйте секретный API-ключ в браузерном или мобильном коде. Полная документация:
https://paymos.io/ru/docs/server-sdks

## 401 и 403 — разные проблемы

Код **401** означает, что ключ отсутствует, повреждён или подпись не сходится — проверьте ключ или часы на сервере и остановите повторы.

Код **403** означает, что ключ принят, но запрос отклонён по другой причине, и охватывает две разные ситуации:

- **ключ не подходит для этого вызова** — `payout_key_required`, `payment_key_required`, `forbidden`;
- **ключ верный, но отказывает состояние аккаунта или проекта** — `whitelist_required`, `merchant_suspended`, `widget_inactive`, `terminal_not_enabled`, `not_sandbox`.

Если клиент указал адрес вывода, которого ещё нет в белом списке, это второй случай: с ключами всё в порядке, и поднимать дежурного инженера алертом не нужно. Всегда проверяйте `code` ошибки, прежде чем выбирать реакцию.

`PermissionError` наследует `AuthenticationError`, поэтому обработчик `except AuthenticationError`, написанный до этого разделения, продолжит перехватывать 403.
