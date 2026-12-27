# SDK de Paymos para Python

[English](README.md) | [简体中文](README.zh-CN.md) | [Русский](README.ru.md) | **Español** | [Deutsch](README.de.md) | [Türkçe](README.tr.md)

Cliente oficial de Python 3.10+ para la Paymos Merchant API. Incluye firma HMAC de solicitudes, facturas, retiros, saldos, billeteras estáticas por cliente con su feed de depósitos, iteradores de cursor acotados, errores estructurados, reintentos seguros y verificación de webhooks sobre el cuerpo sin procesar.

[![Ver vídeo: Inicio rápido de la API de Paymos en 10 minutos — Del Sandbox a los webhooks firmados](https://i.ytimg.com/vi/aHQfHszuRBo/maxresdefault.jpg)](https://www.youtube.com/watch?v=aHQfHszuRBo)

> **Recorrido en vídeo (1:22, subtítulos en 6 idiomas):** [Ver en YouTube](https://www.youtube.com/watch?v=aHQfHszuRBo)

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

Usa cadenas decimales para importes monetarios.

### Líneas de producto (`products[]`)

Pasa una secuencia opcional de diccionarios `InvoiceProduct` (`1..50` elementos) mediante `products` para mostrar los artículos en el checkout alojado, u omite `products` / pasa `products=None` para una factura compatible solo por importe (`amount-only`). Cada artículo requiere `title` (<= 200 valores escalares Unicode), int32 positivo `quantity` y cadena decimal `unit_amount` (en la divisa de la factura); `description` (texto plano, <= 2000 escalares) es opcional, admite `None` y se omite en la transmisión cuando vale `None`.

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

- **`amount` autoritativo:** `amount` es el total exacto del pedido y nunca se recalcula a partir de `sum(quantity * unit_amount)`.
- **Reproducción del primer éxito:** la primera creación exitosa fija `order["products"]` en la factura. Reintentar el mismo `external_order_id` con los mismos `(amount, currency, network)` devuelve HTTP 200 con la factura original y los `order["products"]` originales incluso si `products` cambió; modificar `(amount, currency, network)` lanza `ConflictError` (`409 invoice_idempotency_conflict`). Las facturas antiguas y `amount-only` omiten `order["products"]`.
- **Webhooks:** los webhooks firmados de facturas omiten `products`.

`list()` devuelve una página por cursor; `iterate()` recorre los cursores de forma diferida y se detiene tras 100 páginas de forma predeterminada.

```python
for invoice in paymos.invoices.iterate(status=["paid", "paid_over"], max_pages=10):
    print(invoice["invoice_id"])
```

Un canal de pago es el conjunto reutilizable de direcciones de depósito de un pagador. Créalo, lee sus redes y luego sondea el feed de depósitos confirmados guardando el cursor:

```python
channel = paymos.payment_channels.create(project_id="prj_...", external_id="customer_42")
for rail in channel["networks"]:
    print(rail["network"], rail["status"], rail.get("address", "not provisioned yet"))

feed = paymos.payment_channel_deposits.read(cursor=saved_cursor, limit=100)
for deposit in feed["items"]:
    credit_deposit(deposit)  # one credit per deposit["id"], see below
save_cursor(feed["next_cursor"])
```

El feed y el webhook de depósitos notifican los mismos depósitos, por lo que ambos pasan por una única función `credit_deposit` indexada por el propio `id` del depósito (`pcd_...`). Ejemplo con almacenamiento SQL (`credited_deposits.deposit_id` es la clave primaria; sintaxis PostgreSQL):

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

Cuatro detalles que atrapan a quien supone sin verificar. Repetir el mismo `external_id` devuelve el **mismo** canal — `200` en lugar de `201`, y ambos cuerpos contienen el canal, así que llamarlo en cada checkout es seguro: una repetición no es un duplicado ni un error. El campo `address` de una red falta hasta que esa red completa el aprovisionamiento y nunca cambia una vez aparece, por lo que su ausencia significa "todavía no", no "sin dirección". Un `minimum_deposit` ausente significa "no podemos cotizar un mínimo ahora mismo", nunca "no hay mínimo": interpretarlo como cero provoca que el comercio acepte un depósito por debajo del mínimo activo que jamás se acreditará. Y `next_cursor` nunca está vacío, ni siquiera en una página sin elementos: guárdalo y reanuda desde él, y nunca hagas un bucle hasta que sea falso (*falsy*) como hace `iterate()` con una lista, porque ese bucle o gira indefinidamente o se detiene en la primera página vacía dejando la conciliación retrasada en silencio. `confirmed_from` es únicamente el límite inferior del primer sondeo; después, el cursor guardado es el mecanismo de reanudación.

### Catálogo, tipos de cambio y métodos de pago

```python
# Catálogo público de activos y redes — GET /v1/catalog (sin clave API ni cabeceras HMAC)
catalog = paymos.catalog.get()

# Tipos de cambio — GET /v1/rates (clave Payment pk_ o Payout rk_)
rates = paymos.rates.get(currency=["USDT", "USDC"], fiat=["USD", "EUR"])

# Métodos de pago del proyecto y payment_window_seconds — GET /v1/projects/{project_id}/payment-methods (clave pk_)
methods = paymos.projects.payment_methods("prj_...")
print(methods["payment_window_seconds"], len(methods["items"]))
```

### Retiros, estimación de comisión e idempotencia

Usa una clave Payout (`rk_test_...` o `rk_live_...`) para consultar redes disponibles, mínimos, comisiones y la estimación `warm`/`cold` antes de crear un retiro:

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
        max_fee="2.00",  # límite máximo de comisión opcional
    )
except ConflictError as err:
    if err.code == "withdrawal_fee_exceeded":
        print(err.actual_fee, err.max_fee)
    elif err.code == "withdrawal_idempotency_conflict":
        print(err.existing_withdrawal_id, err.conflicting_fields)
    raise

# Los elementos de withdrawals.list incluyen tx_hash y explorer_url opcionales al difundirse
page = paymos.withdrawals.list(status=["completed"], limit=20)
for item in page["items"]:
    print(item["withdrawal_id"], item.get("tx_hash"), item.get("explorer_url"))
```

Pasar `max_fee` rechaza el retiro con `409 withdrawal_fee_exceeded` (`err.actual_fee`, `err.max_fee`) si la comisión real supera el tope. `withdrawals.create` valida estrictamente los parámetros al reintentar: repetir el mismo `external_order_id` con parámetros idénticos devuelve HTTP `200` con `Idempotent-Replayed: true`, mientras que cambiar parámetros lanza `ConflictError` (`409 withdrawal_idempotency_conflict`) con `err.existing_withdrawal_id` y `err.conflicting_fields`.

Los fallos de la API lanzan subclases tipadas de `ApiError` y conservan el código de estado HTTP, los detalles del problema (*problem details*), el campo, el código de error, las cabeceras y el valor de `Retry-After`. El transporte predeterminado no sigue redirecciones: una solicitud firmada solo se envía a `base_url`, y una respuesta `3xx` lanza `ApiError` con ese estado. `timeout` (en segundos, predeterminado 30) acota cada operación bloqueante de socket —conexión y cada lectura—, no la solicitud completa: un servidor que envíe datos lentamente puede hacer que un intento dure más que `timeout`. Los reintentos añaden sus propios intentos.

Verifica los webhooks contra el cuerpo sin procesar exacto de la solicitud antes de analizarlo:

```python
from paymos import WebhookVerifier

event = WebhookVerifier(os.environ["PAYMOS_WEBHOOK_SECRET"]).construct_event(
    request.headers["X-Webhook-Signature"], request.get_data()
)
```

Cada uno de los tres eventos `payment_channel.deposit.*` transporta en `data` un depósito de canal de pago completo. `construct_event` lo devuelve sin tipar, así que asígnalo tú mismo a `PaymentChannelDeposit`:

```python
from typing import cast

from paymos import PaymentChannelDeposit

if event["event_type"] == "payment_channel.deposit.confirmed":
    deposit = cast(PaymentChannelDeposit, event["data"])
    if deposit["is_final"]:
        credit_deposit(deposit)  # once per deposit["id"], shared with the feed
```

`event["event_id"]` identifica una entrega, no un pago. Paymos crea un evento independiente, con su propio `event_id`, para cada endpoint webhook suscrito al evento, y cada evento posterior sobre la misma factura o depósito también lleva su propio `event_id`. Guarda `event_id` para omitir una solicitud reentregada, pero vincula el dinero y la entrega del pedido a la identidad de negocio: la factura/pedido (`data["invoice_id"]`, `data["order"]["external_id"]`) para eventos de factura, y el `id` del depósito para eventos de depósito. Escribe esa clave en la misma transacción de base de datos que el cambio de pedido o saldo.

`confirming` y `reorged` son informativos y pueden llegar fuera de orden: un `confirming` puede aterrizar después del `confirmed` del mismo depósito, y un `reorged` puede ser superado por un `confirmed` posterior. Acredita únicamente en `payment_channel.deposit.confirmed` con `is_final` verdadero, y nunca dejes que un evento informativo haga retroceder un depósito que ya sabes confirmado: acreditar en `confirming` libera bienes frente a dinero que una reorganización todavía puede revertir.

Nunca utilices el secreto de la API en código de navegador o móvil. Documentación completa:
https://paymos.io/es/docs/server-sdks

## 401 y 403 son problemas distintos

Un **401** significa que la credencial falta, está mal formada o no puede verificarse: corrige la clave o el reloj de firma y deja de reintentar.

Un **403** significa que la credencial fue aceptada pero algo más rechazó la petición. Cubre dos situaciones muy distintas:

- **la clave no es la adecuada para esta llamada** — `payout_key_required`, `payment_key_required`, `forbidden`;
- **la clave está bien, pero el estado de la cuenta o del proyecto dice que no** — `whitelist_required`, `merchant_suspended`, `widget_inactive`, `terminal_not_enabled`, `not_sandbox`.

Un cliente que introduce una dirección de retiro que aún no está en la lista blanca corresponde al segundo caso: nada falla en tus credenciales y avisar al ingeniero de guardia por ellas es un error. Comprueba siempre el `code` del error antes de decidir qué hacer.

`PermissionError` hereda de `AuthenticationError`, por lo que `except AuthenticationError` escrito antes de esta separación sigue capturando errores 403.
