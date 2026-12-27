# Paymos Python SDK（官方 Python 客户端）

[English](README.md) | **简体中文** | [Русский](README.ru.md) | [Español](README.es.md) | [Deutsch](README.de.md) | [Türkçe](README.tr.md)

Paymos 商户稳定币支付 API 的官方 Python 3.10+ 客户端。内置 HMAC-SHA256 请求签名、发票、提现、余额查询、按客户分配的静态钱包及其充值流、带页数上限的游标迭代器、结构化异常体系、安全重试机制以及基于原始请求体的 Webhook 签名验证。

[![观看视频：10 分钟 Paymos API 快速入门 — 从沙盒到签名 Webhook](https://i.ytimg.com/vi/aHQfHszuRBo/maxresdefault.jpg)](https://www.youtube.com/watch?v=aHQfHszuRBo)

> **视频演示（1:22，提供 6 种语言字幕）：** [在 YouTube 上观看](https://www.youtube.com/watch?v=aHQfHszuRBo)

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

所有金额一律使用十进制字符串。

### 商品明细行（`products[]`）

通过可选参数 `products` 传入由 `InvoiceProduct` 字典组成的序列（`1..50` 个条目），即可在托管收银台上展示商品明细；省略 `products` 或传入 `products=None` 则创建兼容的纯金额（`amount-only`）发票。每个条目必须包含 `title`（不超过 200 个 Unicode 标量值）、正 int32 整数 `quantity` 以及十进制字符串 `unit_amount`（采用发票计价币种）；`description`（纯文本，不超过 2000 个标量值）为可选且可为 `None`，值为 `None` 时不会随请求发送。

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

- **以 `amount` 为权威总额：** `amount` 即为订单精确总额，服务端绝不会根据 `sum(quantity * unit_amount)` 重新计算。
- **首次成功重放机制：** 首次创建成功即会锁定发票上的 `order["products"]`。使用相同的幂等键 `external_order_id` 且保持 `(amount, currency, network)` 不变再次调用时，即使 `products` 有变动，接口也会返回 HTTP 200 及原始发票与原始 `order["products"]`；若修改 `(amount, currency, network)`，则会抛出 `ConflictError`（`409 invoice_idempotency_conflict`）。历史发票及纯金额发票不含 `order["products"]`。
- **Webhook：** 签名后的发票 Webhook 不包含 `products`。

`list()` 返回单页游标数据；`iterate()` 会按需懒加载翻页，默认最多拉取 100 页后停止。

```python
for invoice in paymos.invoices.iterate(status=["paid", "paid_over"], max_pages=10):
    print(invoice["invoice_id"])
```

支付通道是单个付款人专属的可复用充值地址集合。先创建通道并读取其各网络状态，再轮询已确认充值流并持久化保存游标：

```python
channel = paymos.payment_channels.create(project_id="prj_...", external_id="customer_42")
for rail in channel["networks"]:
    print(rail["network"], rail["status"], rail.get("address", "not provisioned yet"))

feed = paymos.payment_channel_deposits.read(cursor=saved_cursor, limit=100)
for deposit in feed["items"]:
    credit_deposit(deposit)  # one credit per deposit["id"], see below
save_cursor(feed["next_cursor"])
```

充值流与充值 Webhook 报告的是同一批充值记录，因此两条路径必须汇总到同一个按充值自身 `id`（`pcd_...`）去重的 `credit_deposit` 函数中。以下给出基于 SQL 数据库的示例（`credited_deposits.deposit_id` 为主键，PostgreSQL 语法）：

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

调用方如果凭直觉假设，容易在四个细节上踩坑。重复传入相同的 `external_id` 会返回**同一个**通道——状态码是 `200` 而不是 `201`，两次响应体都是通道对象，因此每次结账直接调用都是安全的：重复调用既不是重复创建，也不是错误。在某条网络完成地址分配之前，该网络的 `address` 字段会缺失，且一旦生成永不改变，因此缺失表示“尚未分配完成”，而不是“没有地址”。缺失的 `minimum_deposit` 表示“当前暂时无法报价最小充值额”，绝不代表“没有最小额度”——将其当作 0 处理会让商户接受低于实时最小额的充值，而该笔充值永远不会入账。此外，`next_cursor` 永远不为空，哪怕当前页一条记录都没有：请保存它并从它继续轮询，切勿像 `iterate()` 遍历列表那样循环直到它为假值（falsy），因为这种循环要么无限空转，要么在第一个空页就提前退出，导致对账悄悄落后。`confirmed_from` 仅作为首次轮询的下界；此后一律依赖保存下来的游标继续拉取。

### 目录查询、汇率与项目支付方式

```python
# 公开资产与网络目录 — GET /v1/catalog（不发送 API 密钥或 HMAC 请求头）
catalog = paymos.catalog.get()

# 实时汇率 — GET /v1/rates（支持 pk_ 或 rk_ 密钥）
rates = paymos.rates.get(currency=["USDT", "USDC"], fiat=["USD", "EUR"])

# 项目支付方式与 payment_window_seconds — GET /v1/projects/{project_id}/payment-methods（需要 pk_ 密钥）
methods = paymos.projects.payment_methods("prj_...")
print(methods["payment_window_seconds"], len(methods["items"]))
```

### 提现、费用预估与幂等校验

发起提现前，使用出款密钥（`rk_test_...` 或 `rk_live_...`）查询可用网络、最低限额、手续费以及目标地址的 `warm`/`cold` 预估：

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
        max_fee="2.00",  # 可选手续费上限
    )
except ConflictError as err:
    if err.code == "withdrawal_fee_exceeded":
        print(err.actual_fee, err.max_fee)
    elif err.code == "withdrawal_idempotency_conflict":
        print(err.existing_withdrawal_id, err.conflicting_fields)
    raise

# 广播上链后，提现列表条目包含可选的 tx_hash 与 explorer_url
page = paymos.withdrawals.list(status=["completed"], limit=20)
for item in page["items"]:
    print(item["withdrawal_id"], item.get("tx_hash"), item.get("explorer_url"))
```

传入 `max_fee` 可在实时手续费超过上限时直接拒绝出款（`409 withdrawal_fee_exceeded`，附带 `err.actual_fee` 与 `err.max_fee`）。`withdrawals.create` 在重放时严格校验参数：相同 `external_order_id` 且参数完全一致会返回 HTTP `200` 与 `Idempotent-Replayed: true`，参数不一致则抛出 `ConflictError`（`409 withdrawal_idempotency_conflict`），可通过 `err.existing_withdrawal_id` 和 `err.conflicting_fields` 查看详情。

API 调用失败会抛出带类型的 `ApiError` 子类，并完整保留 HTTP 状态码、错误详情（problem details）、字段名、错误码、响应头以及 `Retry-After` 值。默认传输层不自动跟随重定向：签名请求只会发送至 `base_url`，收到 `3xx` 响应会直接抛出携带该状态码的 `ApiError`。`timeout`（单位为秒，默认 30）约束的是每一次阻塞式套接字操作（建立连接以及每次读取），而不是整个请求的总耗时：如果服务端持续缓慢输出数据，单次请求耗时仍可能超过 `timeout`，且重试会各自计算尝试次数。

解析 Webhook 之前，务必先针对精确的原始请求体执行 HMAC-SHA256 签名验证：

```python
from paymos import WebhookVerifier

event = WebhookVerifier(os.environ["PAYMOS_WEBHOOK_SECRET"]).construct_event(
    request.headers["X-Webhook-Signature"], request.get_data()
)
```

三种 `payment_channel.deposit.*` 事件的 `data` 均为完整的支付通道充值对象。`construct_event` 返回未绑定具体类型的 `data`，请自行将其断言为 `PaymentChannelDeposit`：

```python
from typing import cast

from paymos import PaymentChannelDeposit

if event["event_type"] == "payment_channel.deposit.confirmed":
    deposit = cast(PaymentChannelDeposit, event["data"])
    if deposit["is_final"]:
        credit_deposit(deposit)  # once per deposit["id"], shared with the feed
```

`event["event_id"]` 标识的是**单次投递**，而非单笔支付。对于订阅同一事件的每个 Webhook 端点，Paymos 都会创建带有各自 `event_id` 的独立事件；同一笔发票或充值的后续状态事件也各有独立的 `event_id`。保存 `event_id` 用于跳过重复投递，但资金入账与订单履约必须绑定业务主键：发票事件以发票/订单（`data["invoice_id"]`、`data["order"]["external_id"]`）为准，充值事件以充值 `id` 为准，并将该主键写入与订单或余额更新同一个数据库事务中。

`confirming` 与 `reorged` 仅作状态提示，可能乱序到达——同一笔充值的 `confirming` 可能晚于 `confirmed` 到达，而 `reorged` 也可能被后续的 `confirmed` 取代。务必仅在 `payment_channel.deposit.confirmed` 且 `is_final` 为 `True` 时入账，绝不要让提示性事件回退已确认的充值状态：在 `confirming` 阶段入账发货，意味着面对链重组仍可能撤回的资金就提前放行了商品。

切勿在浏览器前端或移动端代码中使用 API 密钥。完整文档：
https://paymos.io/zh-hans/docs/server-sdks

## 401 与 403 代表截然不同的问题

**401** 表示凭证缺失、格式有误或无法验签——请修正密钥或服务器签名时钟，并停止重试。

**403** 表示凭证已通过校验，但因其他原因被拒绝，涵盖两类完全不同的情况：

- **密钥类型与本次调用不匹配** — `payout_key_required`、`payment_key_required`、`forbidden`；
- **密钥本身正常，但账户或项目状态拒绝操作** — `whitelist_required`、`merchant_suspended`、`widget_inactive`、`terminal_not_enabled`、`not_sandbox`。

客户填写了尚未加入白名单的提现地址即属于第二种情况：你的 API 凭证本身没有任何问题，为此叫醒值班工程师是错误的应对方式。请务必先按错误的 `code` 分支判断，再决定处理动作。

`PermissionError` 继承自 `AuthenticationError`，因此在此拆分前编写的 `except AuthenticationError` 代码仍会继续捕获 403 错误。
