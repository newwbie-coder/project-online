from pathlib import Path
import re

from app.identity.sku import normalize_sku
from app.tally.parse import parse_qty_collection

text = Path("data/probe_prices.xml").read_text(encoding="utf-8", errors="replace")
wholesale_names: list[str] = []
for m in re.finditer(r'<STOCKITEM NAME="(.*?)"[\s\S]*?</STOCKITEM>', text):
    name = m.group(1)
    chunk = m.group(0)
    if "<PRICELEVEL>WHOLESALE</PRICELEVEL>" in chunk and re.search(r"<RATE>[^<]+</RATE>", chunk):
        wholesale_names.append(name)

print("raw wholesale with rate", len(wholesale_names), "unique", len({normalize_sku(n) for n in wholesale_names}))
rows = parse_qty_collection(text, price_level="WHOLESALE")
print("parsed", len(rows), "priced", sum(1 for r in rows if r.price is not None))
parsed_priced = {normalize_sku(r.name) for r in rows if r.price is not None}
missing = [n for n in wholesale_names if normalize_sku(n) not in parsed_priced]
print("missing count", len(missing), "sample", missing[:10])
