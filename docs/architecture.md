# Architecture

## Isolation model

One shared codebase. **Two (or more) independent deployments.**

Each business (Bunty Toys, Bunty Balloon House) runs:

- Its own FastAPI process and worker
- Its own PostgreSQL database
- Its own `.env` / secrets
- Its own WooCommerce site and API keys
- Its own Tally license, company, mappings, images, logs, backups

There is no `tenant_id` and no cross-business API. Isolation is physical.

## Authoritative systems

| Data | Authority |
| --- | --- |
| Name, SKU, price, stock, stock group | Tally |
| Descriptions, presentation, photos (unless configured) | WooCommerce / staff |
| Enquiry → sales voucher | Staff confirm (v1), then Tally |

## SKU identity

`normalize(Tally name) == normalize(WC SKU) == normalize(image basename)`

Normalize = uppercase, en/em dash → hyphen, collapse whitespace. Exact match only.

## ConfirmationGate

v1: `StaffConfirmationGate` — unconfirmed enquiries never create vouchers or deduct stock.

Later retail: swap to `DirectConfirmationGate` without rewriting the voucher poster.

## Relationship to toy-shop-hub

`toy-shop-hub` remains the Bunty Toys purchase / pricing / scanner / QuickSell Excel tool.

This platform owns WooCommerce catalogue sync and confirmed order → sales voucher for both businesses.