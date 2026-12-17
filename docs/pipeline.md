# The pipeline (one path, four steps)

```mermaid
flowchart LR
  Tally[TallyPrime] -->|"1 Pull: SKU, name, price, stock"| Local[(Local catalogue)]
  Staff[Staff] -->|"2 Photo + description"| Local
  Local -->|"3 Publish: only items marked ready"| Woo[WooCommerce site]
  Woo -->|"4 Enquiry"| Desk[Shop desk]
  Desk -->|"Staff confirm"| Voucher[Tally sales voucher]
```

## Who owns what

| Field | Owner | Can Tally sync overwrite it? |
| --- | --- | --- |
| SKU, name, price, stock, stock group | Tally | Yes (that is the point) |
| Photo | Staff | No |
| Description | Staff | No |
| Live / not live | Staff (`Mark ready` + publish) | No |
| Sales voucher | Staff confirmation only | Never automatic |

## Step 1 — Pull from Tally

`POST /api/sync/pull` or **Today → Pull latest from Tally**

- Reads stock + the configured price level (`price_level`, currently `WHOLESALE`).
- Writes only to the local catalogue. The website is not touched.
- Hash-incremental: unchanged items are skipped.
- If a published item changes in Tally, it moves back to `ready` so the next publish refreshes it.

## Step 2 — Add photo & details (staff)

**Catalogue → Need photo**

- One card per item: photo button, description box, category box.
- Photo saves to `IMAGE_ROOT` and, when `WP_USERNAME` + `WP_APP_PASSWORD` are set, uploads straight into WordPress media.
- Press **Mark ready** to queue the item for publishing.

## Step 3 — Publish to website

`POST /api/sync/publish` or **Today → Publish ready items**

- Publishes only `listed = true` and state `ready` / `failed`.
- Sends name, SKU, price, stock, description, category, image.
- Failures are recorded per item and show under **Catalogue → Problems**.

## Step 4 — Enquiry → Tally voucher

- WooCommerce webhook → `POST /api/webhooks/woocommerce` → stored as `enquiry`.
- Staff confirm on **Enquiries** with the customer's Tally ledger name.
- Voucher posts once; the idempotency key prevents duplicates.

## States an item can be in

| State | Meaning |
| --- | --- |
| `draft` | From Tally, not approved for the website |
| `ready` | Staff approved; waiting for the next publish |
| `published` | Live on the website |
| `failed` | Publish attempt failed; see the error on the card |
