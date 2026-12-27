# Paymos-SDK für Python

[English](README.md) | [简体中文](README.zh-CN.md) | [Русский](README.ru.md) | [Español](README.es.md) | **Deutsch** | [Türkçe](README.tr.md)

Offizieller Python-3.10+-Client für die Paymos Merchant API. Enthält HMAC-Anfragesignierung, Rechnungen, Auszahlungen, Guthaben, statische kundenbezogene Wallets samt Einzahlungs-Feed, begrenzte Cursor-Iteratoren, strukturierte Fehlerklassen, sichere Wiederholungsversuche und Raw-Body-Webhook-Verifizierung.

[![Video ansehen: Paymos-API-Schnellstart in 10 Minuten — Von der Sandbox bis zu signierten Webhooks](https://i.ytimg.com/vi/aHQfHszuRBo/maxresdefault.jpg)](https://www.youtube.com/watch?v=aHQfHszuRBo)

> **Video-Walkthrough (1:22, Untertitel in 6 Sprachen):** [Auf YouTube ansehen](https://www.youtube.com/watch?v=aHQfHszuRBo)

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

Verwenden Sie Dezimal-Strings für Geldbeträge.

### Produktpositionen (`products[]`)

Übergeben Sie über `products` optional eine Sequenz von `InvoiceProduct`-Dicts (`1..50` Einträge), um Positionen im Hosted Checkout anzuzeigen, oder lassen Sie `products` weg bzw. übergeben Sie `products=None` für eine kompatible reine Betragsrechnung (`amount-only`). Jeder Eintrag erfordert `title` (<= 200 Unicode-Skalarwerte), einen positiven int32 `quantity` und einen Dezimal-String `unit_amount` (in der Rechnungswährung); `description` (Klartext, <= 2000 Skalarwerte) ist optional, darf `None` sein und wird bei `None` auf dem Wire weggelassen.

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

- **Maßgebliches `amount`:** `amount` ist die exakte Bestellsumme und wird niemals aus `sum(quantity * unit_amount)` neu berechnet.
- **Replay des ersten Erfolgs:** Das erste erfolgreiche `create` fixiert `order["products"]` auf der Rechnung. Ein erneuter Aufruf derselben `external_order_id` mit identischem `(amount, currency, network)` liefert HTTP 200 mit der ursprünglichen Rechnung und den ursprünglichen `order["products"]`, selbst wenn sich `products` geändert hat; eine Änderung von `(amount, currency, network)` wirft `ConflictError` (`409 invoice_idempotency_conflict`). Ältere sowie `amount-only`-Rechnungen enthalten kein `order["products"]`.
- **Webhooks:** Signierte Rechnungs-Webhooks enthalten kein `products`.

`list()` liefert eine einzelne Cursor-Seite; `iterate()` folgt Cursorn lazy und stoppt standardmäßig nach 100 Seiten.

```python
for invoice in paymos.invoices.iterate(status=["paid", "paid_over"], max_pages=10):
    print(invoice["invoice_id"])
```

Ein Payment Channel ist der wiederverwendbare Satz von Einzahlungsadressen eines Zahlers. Erstellen Sie ihn, lesen Sie seine Netzwerke aus und pollen Sie dann den Feed bestätigter Einzahlungen, wobei Sie den Cursor speichern:

```python
channel = paymos.payment_channels.create(project_id="prj_...", external_id="customer_42")
for rail in channel["networks"]:
    print(rail["network"], rail["status"], rail.get("address", "not provisioned yet"))

feed = paymos.payment_channel_deposits.read(cursor=saved_cursor, limit=100)
for deposit in feed["items"]:
    credit_deposit(deposit)  # one credit per deposit["id"], see below
save_cursor(feed["next_cursor"])
```

Der Feed und der Einzahlungs-Webhook melden dieselben Einzahlungen; beide laufen daher über eine gemeinsame Funktion `credit_deposit`, geschlüsselt nach der eigenen `id` (`pcd_...`) der Einzahlung. Eine Skizze mit SQL-Datenbank (`credited_deposits.deposit_id` als Primärschlüssel; PostgreSQL-Syntax):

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

Vier Punkte, über die man leicht stolpert, wenn man rät. Das Wiederholen derselben `external_id` gibt **denselben** Channel zurück — `200` statt `201`, und beide Antworten enthalten den Channel; der Aufruf bei jedem Checkout ist also gefahrlos, da eine Wiederholung weder ein Duplikat noch ein Fehler ist. Das Feld `address` eines Netzwerks fehlt, bis die Bereitstellung abgeschlossen ist, und ändert sich danach nie wieder — fehlend bedeutet „noch nicht“, nicht „keine Adresse“. Ein fehlendes `minimum_deposit` bedeutet „wir können gerade kein Minimum angeben“, niemals „es gibt kein Minimum“ — wer es als Null interpretiert, akzeptiert Einzahlungen unterhalb des gültigen Minimums, die niemals gutgeschrieben werden. Und `next_cursor` ist niemals leer, auch nicht auf einer Seite ohne Einträge: Speichern Sie ihn und setzen Sie von dort aus fort, und laufen Sie niemals in einer Schleife bis er falsy ist, wie `iterate()` eine Liste beendet — eine solche Schleife läuft entweder endlos oder bricht bei der ersten ruhigen Seite ab und lässt den Abgleich unbemerkt zurückfallen. `confirmed_from` ist nur die Untergrenze für den ersten Poll; danach dient ausschließlich der gespeicherte Cursor zur Fortsetzung.

### Katalog, Wechselkurse und Zahlungsmethoden

```python
# Öffentlicher Asset- und Netzwerkkatalog — GET /v1/catalog (ohne API-Key und HMAC-Header)
catalog = paymos.catalog.get()

# Wechselkurse — GET /v1/rates (Payment-Key pk_ oder Payout-Key rk_)
rates = paymos.rates.get(currency=["USDT", "USDC"], fiat=["USD", "EUR"])

# Projekt-Zahlungsmethoden und payment_window_seconds — GET /v1/projects/{project_id}/payment-methods (pk_-Schlüssel)
methods = paymos.projects.payment_methods("prj_...")
print(methods["payment_window_seconds"], len(methods["items"]))
```

### Auszahlungen, Gebührenschätzung und Idempotenz

Prüfen Sie mit einem Payout-Schlüssel (`rk_test_...` oder `rk_live_...`) verfügbare Netzwerke, Mindestbeträge, Gebühren und eine Warm/Cold-Schätzung vor der Auszahlung:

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
        max_fee="2.00",  # optionale Gebührenobergrenze
    )
except ConflictError as err:
    if err.code == "withdrawal_fee_exceeded":
        print(err.actual_fee, err.max_fee)
    elif err.code == "withdrawal_idempotency_conflict":
        print(err.existing_withdrawal_id, err.conflicting_fields)
    raise

# Nach dem Broadcast enthalten Listeneinträge optional tx_hash und explorer_url
page = paymos.withdrawals.list(status=["completed"], limit=20)
for item in page["items"]:
    print(item["withdrawal_id"], item.get("tx_hash"), item.get("explorer_url"))
```

Mit `max_fee` lehnt der Server eine Auszahlung per `409 withdrawal_fee_exceeded` (`err.actual_fee`, `err.max_fee`) ab, sobald die aktuelle Gebühr darüber liegt. `withdrawals.create` prüft Parameter bei Wiederholungen strikt: dieselbe `external_order_id` mit identischen Parametern liefert HTTP `200` samt `Idempotent-Replayed: true`, während abweichende Parameter `ConflictError` (`409 withdrawal_idempotency_conflict`) mit `err.existing_withdrawal_id` und `err.conflicting_fields` auslösen.

API-Fehler lösen typisierte Unterklassen von `ApiError` aus und bewahren HTTP-Status, Problem-Details, Feldnamen, Fehlercode, Header und den `Retry-After`-Wert. Der Standard-Transport folgt keinen Weiterleitungen: Eine signierte Anfrage geht ausschließlich an `base_url`, und eine `3xx`-Antwort löst `ApiError` mit diesem Status aus. `timeout` (Sekunden, Standard 30) begrenzt jede einzelne blockierende Socket-Operation — Verbindungsaufbau und jeden Lesevorgang —, nicht die gesamte Anfrage: Ein langsam sendender Server kann einen einzelnen Versuch länger als `timeout` dauern lassen. Wiederholungsversuche bringen jeweils eigene Versuche mit.

Verifizieren Sie Webhooks stets gegen den exakten Raw-Request-Body vor dem Parsen:

```python
from paymos import WebhookVerifier

event = WebhookVerifier(os.environ["PAYMOS_WEBHOOK_SECRET"]).construct_event(
    request.headers["X-Webhook-Signature"], request.get_data()
)
```

Alle drei `payment_channel.deposit.*`-Events enthalten in `data` eine vollständige Payment-Channel-Einzahlung. `construct_event` liefert sie untypisiert zurück; binden Sie sie daher selbst an `PaymentChannelDeposit`:

```python
from typing import cast

from paymos import PaymentChannelDeposit

if event["event_type"] == "payment_channel.deposit.confirmed":
    deposit = cast(PaymentChannelDeposit, event["data"])
    if deposit["is_final"]:
        credit_deposit(deposit)  # once per deposit["id"], shared with the feed
```

`event["event_id"]` identifiziert eine einzelne Zustellung, nicht eine Zahlung. Paymos erzeugt für jeden abonnierten Webhook-Endpunkt ein eigenes Event mit eigener `event_id`, und jedes spätere Event zu derselben Rechnung oder Einzahlung erhält ebenfalls seine eigene `event_id`. Speichern Sie `event_id`, um erneute Zustellungen zu überspringen, verknüpfen Sie Geldflüsse und Bestellerfüllung jedoch mit der fachlichen Identität: Rechnung/Bestellung (`data["invoice_id"]`, `data["order"]["external_id"]`) bei Rechnungs-Events, Einzahlungs-`id` bei Einzahlungs-Events. Schreiben Sie diesen Schlüssel in derselben Datenbanktransaktion wie die Bestell- oder Guthabenänderung.

`confirming` und `reorged` sind rein hinweisend und können außerhalb der Reihenfolge eintreffen — ein `confirming` kann nach dem `confirmed` derselben Einzahlung landen, und ein `reorged` kann durch ein späteres `confirmed` überholt werden. Schreiben Sie ausschließlich bei `payment_channel.deposit.confirmed` mit `is_final` gleich `True` gut und lassen Sie niemals ein hinweisendes Event eine bereits bestätigte Einzahlung zurückstufen: Eine Gutschrift auf `confirming` gibt Ware gegen Guthaben frei, das ein Reorg noch zurücknehmen kann.

Verwenden Sie das API-Secret niemals in Browser- oder Mobile-Code. Vollständige Dokumentation:
https://paymos.io/de/docs/server-sdks

## 401 und 403 sind unterschiedliche Probleme

Ein **401** bedeutet, dass die Zugangsdaten fehlen, fehlerhaft formatiert sind oder nicht verifiziert werden können — korrigieren Sie den Schlüssel oder die Signatur-Uhrzeit und stoppen Sie Wiederholungsversuche.

Ein **403** bedeutet, dass die Zugangsdaten akzeptiert wurden, aber etwas anderes abgelehnt hat. Er deckt zwei sehr unterschiedliche Fälle ab:

- **der Schlüssel passt nicht zu diesem Aufruf** — `payout_key_required`, `payment_key_required`, `forbidden`;
- **der Schlüssel ist korrekt, aber Konto- oder Projektstatus lehnen ab** — `whitelist_required`, `merchant_suspended`, `widget_inactive`, `terminal_not_enabled`, `not_sandbox`.

Gibt ein Kunde eine Auszahlungsadresse ein, die noch nicht auf der Whitelist steht, liegt der zweite Fall vor: An Ihren Zugangsdaten stimmt alles, und die Rufbereitschaft deshalb zu alarmieren ist falsch. Werten Sie stets das Fehlerfeld `code` aus, bevor Sie entscheiden.

`PermissionError` erbt von `AuthenticationError`, sodass ein vor dieser Aufteilung geschriebenes `except AuthenticationError` weiterhin 403 abfängt.
