# Tally TDL add-ons

## Use this file (v2)

`integration-hub-v2.tdl` → copy to `C:\TallyTDL\integration-hub-v2.tdl`

| Report | Purpose |
| --- | --- |
| `Integration Hub Stock Qty` | All items: NAME + QTY |
| `Integration Hub Stock Price` | Items with the selected price level: NAME + QTY + RATE |

Default level in the TDL is **WHOLESALE**. The app also sends `TSHPRICELEVEL`.

### Install / replace in TallyPrime

1. Copy `integration-hub-v2.tdl` to `C:\TallyTDL\`.
2. F1 → Settings → TDLs & Add-Ons → Load TDLs on startup = Yes.
3. List of TDLs: `C:\TallyTDL\integration-hub-v2.tdl`  
   (you can remove the old `integration-hub.tdl` line).
4. Ctrl+A, restart Tally, reopen company.

## App behaviour (important)

Even **without** the new TDL, stock+WHOLESALE sync already works by reading each item’s **FullPriceList** over the gateway:

- 2969 stock items  
- 152 WHOLESALE prices on the POPTA test company  

TDL v2 is an optional faster/cleaner report path; FullPriceList remains the reliable fallback.

## Legacy

`integration-hub.tdl` (v1 / Toy Hub reports) — kept for compatibility; price fields were empty on this Tally build.