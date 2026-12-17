# TDL + stock/price sync

## Status (verified live)

Stock sync works **now** without waiting on a new TDL:

- **2969** stock items  
- **152** WHOLESALE prices  
- Method: gateway collection + each item’s **FullPriceList**

## Optional: install TDL v2

File already copied to:

`C:\TallyTDL\integration-hub-v2.tdl`

In TallyPrime:

1. F1 → Settings → TDLs & Add-Ons  
2. Load TDLs on startup = Yes  
3. Set list path to `C:\TallyTDL\integration-hub-v2.tdl` (replace old v1 line)  
4. Ctrl+A → restart Tally → reopen company  

Reports: `Integration Hub Stock Qty`, `Integration Hub Stock Price`.

If v2 is not loaded, the app still syncs via FullPriceList (fallback).

## Price level

```env
DEFAULT_PRICE_LEVEL=WHOLESALE
```

This POPTA company has WHOLESALE / BAZAAR / SVPR (no CASH SALES).
