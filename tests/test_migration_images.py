from openpyxl import Workbook

from app.images.service import match_images_to_skus
from app.migration.quicksell import import_quicksell_catalogue
from app.models import Product


def test_image_exact_match(db_session, tmp_images, monkeypatch):
    db_session.add(
        Product(sku="BTG00001", sku_normalized="BTG00001", name="BTG00001", qty=1)
    )
    db_session.flush()
    monkeypatch.setenv("IMAGE_ROOT", str(tmp_images))
    from app.core import settings as settings_mod

    settings_mod.clear_settings_cache()
    report = match_images_to_skus(db_session, image_root=str(tmp_images))
    assert any(m["sku"] == "BTG00001" for m in report.matched)
    assert any("ORPHAN" in p for p in report.orphan_files)


def test_quicksell_import_dry_run(db_session, tmp_path):
    path = tmp_path / "qs.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Sku", "Product Name", "Product Price", "Available quantity"])
    ws.append(["BTG00001", "BTG00001", 10, 2])
    ws.append(["BTG00001", "dup", 10, 2])
    ws.append(["BTG00002", "BTG00002", 5, 1])
    wb.save(path)

    report = import_quicksell_catalogue(db_session, path, dry_run=True)
    assert report.valid_skus == 2
    assert report.skipped_duplicates == 1
    assert report.created == 2
    assert db_session.query(Product).count() == 0

    report2 = import_quicksell_catalogue(db_session, path, dry_run=False)
    assert report2.created == 2
    assert db_session.query(Product).count() == 2
