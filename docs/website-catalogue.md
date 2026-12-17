# WordPress / WooCommerce catalogue sites

Each business has its **own** WordPress + WooCommerce install.

## Required behaviour

- Catalogue browsing, search, categories / subcategories
- Product photographs and descriptions (staff-editable in WP admin)
- Configurable price and stock visibility (instance settings + theme)
- Customer enquiry flow (no compulsory checkout payment)
- WhatsApp CTA (number stored in instance settings)

## Explicitly out of scope for v1 payments

- No payment gateway
- No automatic inventory deduction from unconfirmed enquiries

## Sync policy defaults

Tally sync may update: name, SKU, regular price, stock, categories.

Tally sync must **not** overwrite description or images unless
`sync_policy.overwrite_description` / `overwrite_images` is enabled in settings.

## Bunty Balloon House

Site: https://buntyballoonhouse.in — deploy as a fresh tenant with
`ENABLE_QUICKSELL_MIGRATION=false`. Staff upload photos in WordPress as the
catalogue grows.

## Bunty Toys

Migrate existing QuickSell Excel + SKU-named photographs via
`/api/migration/quicksell` and `/api/migration/images/match` (Toys deploy only).