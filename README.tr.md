# Paymos Python SDK — Resmi Python İstemcisi

[English](README.md) | [简体中文](README.zh-CN.md) | [Русский](README.ru.md) | [Español](README.es.md) | [Deutsch](README.de.md) | **Türkçe**

Paymos Merchant API için resmi Python 3.10+ istemcisi. HMAC istek imzalama, faturalar, çekimler, bakiyeler, müşteri bazlı statik cüzdanlar ve yatırım akışı, sınırlı imleç (*cursor*) yineleyicileri, yapılandırılmış hatalar, güvenli yeniden denemeler ve ham gövde webhook doğrulaması içerir.

[![İzle: 10 Dakikada Paymos API Hızlı Başlangıç — Sandbox'tan İmzalı Webhook'lara](https://i.ytimg.com/vi/aHQfHszuRBo/maxresdefault.jpg)](https://www.youtube.com/watch?v=aHQfHszuRBo)

> **Video anlatım (1:22, 6 dilde altyazılı):** [YouTube'da izle](https://www.youtube.com/watch?v=aHQfHszuRBo)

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

Parasal tutarlar için ondalıklı metin (*decimal string*) kullanın.

### Ürün satır öğeleri (`products[]`)

Barındırılan ödeme sayfasında (*hosted checkout*) satır öğelerini göstermek için `products` üzerinden isteğe bağlı bir `InvoiceProduct` sözlük dizisi (`1..50` öğe) geçin ya da uyumlu bir yalnızca tutar (`amount-only`) faturası için `products` alanını eklemeyin / `products=None` gönderin. Her öğe `title` (<= 200 Unicode skaler değeri), pozitif int32 `quantity` ve ondalıklı metin `unit_amount` (fatura para biriminde) gerektirir; `description` (düz metin, <= 2000 skaler) isteğe bağlıdır, `None` olabilir ve `None` olduğunda ağ isteğinde gönderilmez.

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

- **Yetkili `amount` değeri:** `amount` kesin sipariş toplamıdır ve hiçbir zaman `sum(quantity * unit_amount)` üzerinden yeniden hesaplanmaz.
- **İlk başarı tekrarı:** İlk başarılı oluşturma, fatura üzerindeki `order["products"]` alanını kilitler. Aynı `external_order_id` ile aynı `(amount, currency, network)` değerlerini yeniden göndermek, `products` değişmiş olsa bile orijinal fatura ve orijinal `order["products"]` ile HTTP 200 döndürür; `(amount, currency, network)` değerlerini değiştirmek `ConflictError` (`409 invoice_idempotency_conflict`) fırlatır. Eski ve `amount-only` faturalarda `order["products"]` bulunmaz.
- **Webhook'lar:** İmzalı fatura webhook'ları `products` alanını içermez.

`list()` tek bir imleç sayfası döndürür; `iterate()` imleçleri tembel (*lazy*) biçimde izler ve varsayılan olarak 100 sayfadan sonra durur.

```python
for invoice in paymos.invoices.iterate(status=["paid", "paid_over"], max_pages=10):
    print(invoice["invoice_id"])
```

Ödeme kanalı, tek bir ödeyiciye ait yeniden kullanılabilir yatırma adresleri kümesidir. Kanalı oluşturun, ağlarını okuyun, ardından onaylanmış yatırım akışını yoklayın ve imleci kalıcı olarak kaydedin:

```python
channel = paymos.payment_channels.create(project_id="prj_...", external_id="customer_42")
for rail in channel["networks"]:
    print(rail["network"], rail["status"], rail.get("address", "not provisioned yet"))

feed = paymos.payment_channel_deposits.read(cursor=saved_cursor, limit=100)
for deposit in feed["items"]:
    credit_deposit(deposit)  # one credit per deposit["id"], see below
save_cursor(feed["next_cursor"])
```

Akış (*feed*) ve yatırım webhook'u aynı yatırımları bildirir; bu nedenle her ikisi de yatırımın kendi `id` (`pcd_...`) değerini anahtar alan tek bir `credit_deposit` fonksiyonundan geçer. SQL veritabanıyla bir taslak (`credited_deposits.deposit_id` birincil anahtardır; PostgreSQL söz dizimi):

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

Tahmin yürüten geliştiricileri yanıltan dört ayrıntı. Aynı `external_id` değerini tekrarlamak **aynı** kanalı döndürür — `201` yerine `200` döner ve her iki gövde de bir kanaldır; bu yüzden her ödeme adımında çağırmak güvenlidir: tekrar bir kopya ya da hata değildir. Bir ağın `address` alanı, o ağın tahsisi tamamlanana kadar eksiktir ve bir kez göründükten sonra asla değişmez; dolayısıyla eksik olması "adres yok" değil, "henüz hazır değil" demektir. Eksik bir `minimum_deposit` asla "minimum yok" değil, "şu anda minimum fiyatlandırılamıyor" anlamına gelir — bunu sıfır olarak okumak, satıcının güncel minimumun altında kalan ve asla hesaba geçmeyecek bir yatırımı kabul etmesine neden olur. Ve `next_cursor` hiçbir öğe içermeyen bir sayfada bile asla boş değildir: değerini saklayın ve buradan devam edin; `iterate()` metodunun bir listeyi sonlandırması gibi falsy olana kadar döngü kurmayın, çünkü bu döngü ya sonsuza dek döner ya da ilk sessiz sayfada durup mutabakatı sessizce geride bırakır. `confirmed_from` yalnızca ilk yoklamanın alt sınırıdır; sonrasında devam mekanizması saklanan imleçtir.

### Katalog, kurlar ve ödeme yöntemleri

```python
# Herkese açık varlık ve ağ kataloğu — GET /v1/catalog (API anahtarı veya HMAC başlığı olmadan)
catalog = paymos.catalog.get()

# Güncel kurlar — GET /v1/rates (Payment pk_ veya Payout rk_ anahtarı)
rates = paymos.rates.get(currency=["USDT", "USDC"], fiat=["USD", "EUR"])

# Proje ödeme yöntemleri ve payment_window_seconds — GET /v1/projects/{project_id}/payment-methods (pk_ anahtarı)
methods = paymos.projects.payment_methods("prj_...")
print(methods["payment_window_seconds"], len(methods["items"]))
```

### Çekimler, komisyon tahmini ve idempotans

Çekim oluşturmadan önce bir Payout anahtarıyla (`rk_test_...` veya `rk_live_...`) uygun ağları, alt limitleri, komisyonları ve `warm`/`cold` hedef tahminini kontrol edin:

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
        max_fee="2.00",  # isteğe bağlı komisyon tavanı
    )
except ConflictError as err:
    if err.code == "withdrawal_fee_exceeded":
        print(err.actual_fee, err.max_fee)
    elif err.code == "withdrawal_idempotency_conflict":
        print(err.existing_withdrawal_id, err.conflicting_fields)
    raise

# Çekim ağa yayınlandıktan sonra liste öğelerinde tx_hash ve explorer_url yer alır
page = paymos.withdrawals.list(status=["completed"], limit=20)
for item in page["items"]:
    print(item["withdrawal_id"], item.get("tx_hash"), item.get("explorer_url"))
```

`max_fee` tanımlandığında canlı ağ komisyonu tavanı aşarsa işlem `409 withdrawal_fee_exceeded` (`err.actual_fee`, `err.max_fee`) ile reddedilir. `withdrawals.create` tekrarda parametreleri sıkı biçimde doğrular: aynı `external_order_id` ve birebir aynı parametrelerle tekrar çağrı HTTP `200` ile `Idempotent-Replayed: true` döndürür; farklı parametrelerde `ConflictError` (`409 withdrawal_idempotency_conflict`, `err.existing_withdrawal_id` ve `err.conflicting_fields`) fırlatılır.

API hataları `ApiError` sınıfının tipli alt sınıflarını fırlatır ve HTTP durumunu, sorun ayrıntılarını (*problem details*), alanı, hata kodunu, başlıkları ve `Retry-After` değerini korur. Varsayılan aktarım katmanı yönlendirmeleri takip etmez: imzalı bir istek yalnızca `base_url` adresine gönderilir ve `3xx` yanıtı bu durum koduyla `ApiError` fırlatır. `timeout` (saniye, varsayılan 30) tüm isteği değil, her bir engelleyici soket işlemini — bağlanma ve her okuma — sınırlar: yavaş veri göndermeye devam eden bir sunucu tek bir denemenin `timeout` süresinden uzun sürmesine yol açabilir. Yeniden denemeler kendi denemelerini ekler.

Webhook'ları ayrıştırmadan önce isteğin kesin ham gövdesine karşı doğrulayın:

```python
from paymos import WebhookVerifier

event = WebhookVerifier(os.environ["PAYMOS_WEBHOOK_SECRET"]).construct_event(
    request.headers["X-Webhook-Signature"], request.get_data()
)
```

Üç `payment_channel.deposit.*` olayının her biri `data` alanında tam bir ödeme kanalı yatırımı taşır. `construct_event` bunu tipsiz döndürür; kendiniz `PaymentChannelDeposit` tipine bağlayın:

```python
from typing import cast

from paymos import PaymentChannelDeposit

if event["event_type"] == "payment_channel.deposit.confirmed":
    deposit = cast(PaymentChannelDeposit, event["data"])
    if deposit["is_final"]:
        credit_deposit(deposit)  # once per deposit["id"], shared with the feed
```

`event["event_id"]` tek bir ödemeyi değil, tek bir teslimatı tanımlar. Paymos, olaya abone olan her webhook uç noktası için kendi `event_id` değerine sahip ayrı bir olay oluşturur; aynı fatura veya yatırıma ilişkin sonraki her olayın da kendi `event_id` değeri vardır. Yeniden gönderilen bir isteği atlamak için `event_id` saklayın, ancak para ve sipariş teslimini iş kimliğine bağlayın: fatura olayları için fatura/sipariş (`data["invoice_id"]`, `data["order"]["external_id"]`), yatırım olayları için yatırım `id` değeri. Bu anahtarı sipariş veya bakiye değişikliğiyle aynı veritabanı işlemi (*transaction*) içinde yazın.

`confirming` ve `reorged` bilgilendiricidir ve sıra dışı ulaşabilir — aynı yatırım için bir `confirming` olayı `confirmed` sonrasında gelebilir ve bir `reorged` olayı daha sonraki bir `confirmed` ile geçersiz kılınabilir. Yalnızca `is_final` değeri `True` olan `payment_channel.deposit.confirmed` olayında bakiye ekleyin ve bilgilendirici bir olayın onaylandığı zaten bilinen bir yatırımı geri almasına asla izin vermeyin: `confirming` aşamasında bakiye eklemek, bir zincir yeniden düzenlemesinin (*reorg*) hâlâ geri alabileceği fonlara karşı ürün teslim etmek demektir.

API gizli anahtarını asla tarayıcı veya mobil kodda kullanmayın. Tam dokümantasyon:
https://paymos.io/tr/docs/server-sdks

## 401 ve 403 farklı sorunlardır

**401**, kimlik bilgisinin eksik, bozuk veya doğrulanamaz olduğu anlamına gelir — anahtarı ya da imzalama saatini düzeltin ve yeniden denemeyi durdurun.

**403**, kimlik bilgisinin kabul edildiği ancak başka bir şeyin isteği reddettiği anlamına gelir. Çok farklı iki durumu kapsar:

- **anahtar bu çağrı için yanlıştır** — `payout_key_required`, `payment_key_required`, `forbidden`;
- **anahtar doğrudur, ancak hesap veya proje durumu reddeder** — `whitelist_required`, `merchant_suspended`, `widget_inactive`, `terminal_not_enabled`, `not_sandbox`.

Henüz beyaz listeye eklenmemiş bir çekim adresi giren müşteri ikinci türdür: kimlik bilgilerinizde bir sorun yoktur ve bunlar için nöbetçi mühendise alarm göndermek yanlış hamledir. Ne yapacağınıza karar vermeden önce her zaman hata `code` değerini kontrol edin.

`PermissionError`, `AuthenticationError` sınıfının alt sınıfıdır; bu nedenle bu ayrımdan önce yazılan `except AuthenticationError` blokları 403 hatalarını yakalamaya devam eder.
