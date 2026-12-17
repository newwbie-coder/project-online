# WordPress / WooCommerce site package

The public site is a WooCommerce block-theme site (theme: `ipsum`) with one custom plugin.

## What lives where

| Piece | Where | Notes |
|---|---|---|
| Enquire-on-WhatsApp, cart/checkout block, floating WhatsApp button | `wordpress/bunty-catalogue/` | Copy to `wp-content/plugins/bunty-catalogue`, activate. Block-theme aware. |
| Look and feel (palette, fonts, cards, hero, header, footer) | WordPress **Site Editor > Styles** (Global Styles + custom CSS) | Stored in the site database, not in this repo. |
| Pages: Home, Shop, Contact | WordPress Pages | Home uses the "No title" template. |
| Products, photos, prices, stock | Tally -> shop desk app -> WooCommerce | Staff only add photos, descriptions, catalogues, tags. |

## Private, link-only access (no logins)

The site is private by default. Visitors without an access link see a "this catalogue is private"
page (HTTP 403, `noindex`, `robots.txt` disallows everything). A link such as
`https://buntyballoonhouse.in/?access=<code>` first asks for a shop name and mobile number.
Submitting that sets a 180-day cookie, after which that phone can browse. Customers never create accounts.
Each registration is stored on the site so the shop desk can see who opened which link.

Create and revoke links from the shop desk (**Links**), or in **Settings > Bunty Catalogue > Access links**,
one per line as `Name|code` (code at least 8 letters/numbers). Add a third part, `Name|code|slug1,slug2`,
to limit a link to those catalogues (WooCommerce category slugs): product lists, product pages and category
names outside them are hidden from that link. Delete a line to revoke that link.
Logged-in WordPress users and the app's authenticated API calls are never blocked.
The WooCommerce Store API and the WordPress REST API are closed to people without a link.

## Plugin settings

**Settings > Bunty Catalogue**: WhatsApp number (digits with country code), enquiry email,
private mode, access links, "Lock the cart" (off = customers can add to cart) and "Lock checkout"
(on = checkout redirects to the cart). Settings are also exposed to the WP REST API.

With the cart open, the cart page shows a **Send my cart on WhatsApp** button (`cart-whatsapp.js`).
It reads the live cart and opens WhatsApp with item names, quantities and totals. Coupons are hidden.

After changing caching or access settings, clear the Hostinger cache (the CDN may keep old pages).

## Staff photo uploads

Use the shop desk app (Catalogue page), or WordPress **Products > Edit product > Product image**.
Tally sync keeps website photos by default (`overwrite_images = false`).

## Not included on purpose

Contact-form plugin, SEO suite, blog, reviews, wishlist, payment gateways, extra themes.
