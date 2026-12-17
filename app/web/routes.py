from __future__ import annotations

from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.catalogue.access_links import (
    AccessLinkError,
    create_link,
    list_access,
    revoke_link,
    update_link_catalogues,
    visitors_csv,
)
from app.catalogue.pipeline import (
    PIPELINE_STAGES,
    pipeline_status,
    publish_to_woocommerce,
    pull_from_tally,
)
from app.catalogue.service import save_photo, update_product_content
from app.catalogue.taxonomies import (
    add_products_to_catalogue,
    catalogue_share,
    create_catalogue,
    product_catalogue_ids,
    selected_products_share,
    set_product_catalogues,
)
from app.catalogue.staff_tools import (
    FLAG_KEYS,
    FLAGS,
    HIDDEN,
    SORT_KEYS,
    SORTS,
    apply_flag,
    apply_sort,
    attention_items,
    change_tags,
    clean_names,
    hide_products,
    hidden_count,
    match_photos,
    remove_from_catalogue,
    show_products,
)
from app.core.db import get_db
from app.core.security import authenticate_admin, create_access_token, decode_token, write_audit
from app.core.settings import get_settings
from app.models import Catalogue, Order, Product, ProductCatalogue, SyncRun
from app.orders.service import confirm_order, post_order_voucher
from app.tally.client import create_tally_connector

router = APIRouter(prefix="/ops", tags=["ops-ui"])
TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
COOKIE = "ops_token"
PAGE_SIZE = 48


def _actor(request: Request) -> Optional[str]:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        data = decode_token(token)
        if data.get("instance") != get_settings().instance_id:
            return None
        return str(data.get("sub") or "")
    except Exception:  # noqa: BLE001
        return None


def _render(request: Request, name: str, *, actor: Optional[str] = None, flash=None, **ctx):
    s = get_settings()
    return TEMPLATES.TemplateResponse(
        request,
        name,
        {
            "request": request,
            "actor": actor,
            "flash": flash,
            "business_name": s.business_name,
            "instance_id": s.instance_id,
            "wc_configured": s.wc_configured,
            "wp_media_configured": s.wp_media_configured,
            **ctx,
        },
    )


def _login_redirect() -> RedirectResponse:
    return RedirectResponse("/ops/login", status_code=303)


def _redirect_catalogue(
    view: str,
    q: str,
    page: int,
    message: str,
    kind: str,
    *,
    catalogue_id: str = "",
    flag: str = "",
    sort: str = "",
):
    qs = urlencode(
        {
            "view": view,
            "q": q,
            "page": page,
            "catalogue_id": catalogue_id or "",
            "flag": flag or "",
            "sort": sort or "",
            "msg": message,
            "kind": kind,
        }
    )
    return RedirectResponse(f"/ops/catalogue?{qs}", status_code=303)


def _parse_id_list(raw: list[str] | str | None) -> list[int]:
    if raw is None:
        return []
    values = raw if isinstance(raw, list) else [raw]
    out: list[int] = []
    for item in values:
        for part in str(item).split(","):
            part = part.strip()
            if not part:
                continue
            try:
                out.append(int(part))
            except ValueError:
                continue
    return out


# ------------------------------------------------------------------ auth


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if _actor(request):
        return RedirectResponse("/ops/", status_code=303)
    return _render(request, "login.html")


@router.post("/login")
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    if not authenticate_admin(username, password):
        return _render(
            request, "login.html", flash={"kind": "err", "message": "Wrong username or password."}
        )
    base = str(request.base_url).rstrip("/")
    resp = RedirectResponse(url=f"{base}/ops/", status_code=303)
    resp.set_cookie(
        COOKIE,
        create_access_token(username),
        httponly=True,
        samesite="lax",
        path="/",
    )
    return resp


@router.get("/logout")
def logout():
    resp = _login_redirect()
    resp.delete_cookie(COOKIE)
    return resp


# ------------------------------------------------------------- dashboard


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    status = pipeline_status(db)
    tally = create_tally_connector().test_connection()
    settings = get_settings()
    attention = attention_items(
        db,
        tally_reachable=bool(tally.reachable),
        tally_message=str(tally.message or ""),
        wc_configured=settings.wc_configured,
        wp_media_configured=settings.wp_media_configured,
    )
    return _render(
        request,
        "dashboard.html",
        actor=actor,
        stages=PIPELINE_STAGES,
        status=status,
        attention=attention,
        tally=tally,
    )


# ------------------------------------------------------------- catalogue


@router.get("/catalogue", response_class=HTMLResponse)
def catalogue(
    request: Request,
    view: str = "needs_photo",
    q: Optional[str] = None,
    page: int = 1,
    catalogue_id: Optional[str] = None,
    flag: str = "",
    sort: str = "sku",
    db: Session = Depends(get_db),
):
    actor = _actor(request)
    if not actor:
        return _login_redirect()

    flag = flag if flag in FLAG_KEYS else ""
    sort = sort if sort in SORT_KEYS else "sku"

    catalogues = db.query(Catalogue).order_by(Catalogue.name.asc()).all()
    selected_catalogue: Optional[Catalogue] = None
    if catalogue_id and str(catalogue_id).isdigit():
        selected_catalogue = db.get(Catalogue, int(catalogue_id))

    query = (
        db.query(Product)
        .options(joinedload(Product.catalogue_links).joinedload(ProductCatalogue.catalogue))
        .filter(Product.active.is_(True))
    )
    if view == "needs_photo":
        query = query.filter(Product.primary_image_path.is_(None), Product.publish_state != HIDDEN)
    elif view == "ready":
        query = query.filter(Product.publish_state == "ready")
    elif view == "published":
        query = query.filter(Product.publish_state == "published")
    elif view == "failed":
        query = query.filter(Product.publish_state == "failed")
    elif view == "has_photo":
        query = query.filter(Product.primary_image_path.isnot(None))
    elif view == "hidden":
        query = query.filter(Product.publish_state == HIDDEN)
    elif view != "all":
        view = "all"

    query = apply_flag(query, flag)

    if selected_catalogue is not None:
        query = query.filter(
            Product.catalogue_links.any(ProductCatalogue.catalogue_id == selected_catalogue.id)
        )

    if q:
        like = f"%{q.strip()}%"
        query = query.filter(or_(Product.sku.ilike(like), Product.name.ilike(like)))

    total = query.count()
    page = max(1, page)
    products = (
        apply_sort(query, sort).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
    )

    share = catalogue_share(selected_catalogue) if selected_catalogue else None
    msg = request.query_params.get("msg")
    kind = request.query_params.get("kind") or "ok"
    flash = {"kind": kind, "message": msg} if msg else None

    return _render(
        request,
        "catalogue.html",
        actor=actor,
        products=products,
        catalogues=catalogues,
        selected_catalogue=selected_catalogue,
        catalogue_id=str(selected_catalogue.id) if selected_catalogue else "",
        product_catalogue_ids=product_catalogue_ids,
        share=share,
        view=view,
        flag=flag,
        sort=sort,
        flags=FLAGS,
        sorts=SORTS,
        hidden_total=hidden_count(db),
        q=q or "",
        page=page,
        pages=max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE),
        total=total,
        status=pipeline_status(db),
        flash=flash,
    )


@router.post("/catalogue/new")
def catalogue_create(
    request: Request,
    name: str = Form(...),
    note: str = Form(""),
    view: str = Form("needs_photo"),
    q: str = Form(""),
    page: int = Form(1),
    catalogue_id: str = Form(""),
    db: Session = Depends(get_db),
):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    try:
        row = create_catalogue(db, name, note=note)
        write_audit(
            db,
            actor=actor,
            action="catalogue.create",
            entity_type="catalogues",
            entity_id=str(row.id),
            after={"name": row.name, "slug": row.slug},
        )
        db.commit()
        return _redirect_catalogue(
            view, q, page, f"Catalogue '{row.name}' created.", "ok", catalogue_id=str(row.id)
        )
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _redirect_catalogue(view, q, page, str(exc), "err", catalogue_id=catalogue_id)


@router.post("/catalogue/bulk")
async def catalogue_bulk(
    request: Request,
    db: Session = Depends(get_db),
):
    actor = _actor(request)
    if not actor:
        return _login_redirect()

    form = await request.form()
    action = str(form.get("action") or "")
    target_catalogue_id = str(form.get("target_catalogue_id") or "")
    tags_text = str(form.get("tags_text") or "")
    view = str(form.get("view") or "needs_photo")
    q = str(form.get("q") or "")
    page_raw = str(form.get("page") or "1")
    catalogue_id = str(form.get("catalogue_id") or "")
    flag = str(form.get("flag") or "")
    sort = str(form.get("sort") or "")
    try:
        page = max(1, int(page_raw))
    except ValueError:
        page = 1

    def back(message: str, kind: str, *, cid: Optional[str] = None):
        return _redirect_catalogue(
            view, q, page, message, kind,
            catalogue_id=catalogue_id if cid is None else cid, flag=flag, sort=sort,
        )

    ids = _parse_id_list(form.getlist("product_ids"))
    if not ids:
        return back("Select at least one product.", "warn")

    def audit(name: str, **after):
        write_audit(
            db,
            actor=actor,
            action=f"catalogue.{name}",
            entity_type="products",
            entity_id=",".join(str(i) for i in ids)[:120],
            after={"count": len(ids), **after},
        )

    try:
        if action == "add_to_catalogue":
            if not target_catalogue_id.isdigit():
                return back("Pick a catalogue to add to.", "warn")
            added = add_products_to_catalogue(db, int(target_catalogue_id), ids)
            audit("bulk_assign", catalogue_id=target_catalogue_id, added=added)
            db.commit()
            return back(f"Added {added} product(s) to the catalogue.", "ok", cid=catalogue_id or target_catalogue_id)

        if action == "remove_from_catalogue":
            if not target_catalogue_id.isdigit():
                return back("Pick the catalogue to remove them from.", "warn")
            removed = remove_from_catalogue(db, int(target_catalogue_id), ids)
            audit("bulk_unassign", catalogue_id=target_catalogue_id, removed=removed)
            db.commit()
            return back(f"Removed {removed} product(s) from the catalogue.", "ok")

        if action in {"add_tags", "remove_tags"}:
            if not tags_text.strip():
                return back("Type the tags first, for example: red, latex.", "warn")
            changed = change_tags(
                db,
                ids,
                add=tags_text if action == "add_tags" else "",
                remove=tags_text if action == "remove_tags" else "",
            )
            audit(action, tags=tags_text, changed=changed)
            db.commit()
            verb = "Added tags to" if action == "add_tags" else "Removed tags from"
            return back(f"{verb} {changed} product(s).", "ok")

        if action == "mark_ready":
            count = 0
            for pid in ids:
                product = db.get(Product, pid)
                if product is None:
                    continue
                update_product_content(db, product, mark_ready=True)
                count += 1
            audit("bulk_ready", ready=count)
            db.commit()
            return back(f"Marked {count} product(s) ready.", "ok")

        if action == "unmark_ready":
            count = 0
            for pid in ids:
                product = db.get(Product, pid)
                if product is not None and product.publish_state in {"ready", "failed"}:
                    update_product_content(db, product, mark_ready=False)
                    count += 1
            audit("bulk_unready", count_changed=count)
            db.commit()
            return back(f"Took {count} product(s) off the publish list.", "ok")

        if action == "hide":
            result = hide_products(db, ids)
            audit("bulk_hide", hidden=result.hidden, failed=result.failed[:5])
            db.commit()
            if result.failed:
                return back(
                    f"Hid {result.hidden}. Could not hide {len(result.failed)}: {result.failed[0]}", "warn"
                )
            return back(f"Hid {result.hidden} product(s) from the website.", "ok")

        if action == "show":
            count = show_products(db, ids)
            audit("bulk_show", shown=count)
            db.commit()
            return back(f"{count} product(s) are ready to go live. Press Publish to put them back.", "ok")

        if action == "publish_selected":
            result = publish_to_woocommerce(db, product_ids=ids)
            audit("bulk_publish", message=result.message)
            db.commit()
            return back(result.message, "ok" if result.ok else "warn")

        if action == "share_selected":
            products = (
                db.query(Product)
                .filter(Product.id.in_(ids))
                .order_by(Product.sku.asc())
                .all()
            )
            share = selected_products_share(products)
            audit("share_selected")
            db.commit()
            catalogues = db.query(Catalogue).order_by(Catalogue.name.asc()).all()
            return _render(
                request,
                "share.html",
                actor=actor,
                share=share,
                back_qs=urlencode(
                    {
                        "view": view, "q": q, "page": page,
                        "catalogue_id": catalogue_id or "", "flag": flag, "sort": sort,
                    }
                ),
                catalogues=catalogues,
            )

        return back("Unknown bulk action.", "err")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return back(str(exc), "err")


@router.get("/catalogue/{catalogue_id}/share", response_class=HTMLResponse)
def share_catalogue_page(
    catalogue_id: int,
    request: Request,
    view: str = "needs_photo",
    q: str = "",
    page: int = 1,
    db: Session = Depends(get_db),
):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    row = db.get(Catalogue, catalogue_id)
    if row is None:
        return _redirect_catalogue(view, q, page, "Catalogue not found.", "err")
    share = catalogue_share(row)
    return _render(
        request,
        "share.html",
        actor=actor,
        share=share,
        back_qs=urlencode({"view": view, "q": q, "page": page, "catalogue_id": catalogue_id}),
    )


@router.post("/catalogue/{product_id}/photo")
async def upload_photo(
    product_id: int,
    request: Request,
    photo: UploadFile = File(...),
    view: str = Form("needs_photo"),
    q: str = Form(""),
    page: int = Form(1),
    catalogue_id: str = Form(""),
    flag: str = Form(""),
    sort: str = Form(""),
    db: Session = Depends(get_db),
):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    product = db.get(Product, product_id)
    if product is None:
        return RedirectResponse("/ops/catalogue", status_code=303)
    try:
        result = save_photo(db, product, filename=photo.filename or "photo.jpg", stream=photo.file)
        write_audit(
            db,
            actor=actor,
            action="catalogue.photo",
            entity_type="products",
            entity_id=str(product_id),
            after={"path": result.saved_path},
        )
        db.commit()
        msg = f"Photo saved for {product.sku}."
        if result.uploaded:
            msg += " Uploaded to the website."
        elif result.note:
            msg += f" {result.note}"
        kind = "ok" if result.uploaded or not result.note else "warn"
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        msg, kind = f"Could not save photo: {exc}", "err"

    return _redirect_catalogue(view, q, page, msg, kind, catalogue_id=catalogue_id, flag=flag, sort=sort)


@router.post("/catalogue/{product_id}/save")
async def save_details(
    product_id: int,
    request: Request,
    description: str = Form(""),
    tags: str = Form(""),
    action: str = Form("save"),
    view: str = Form("needs_photo"),
    q: str = Form(""),
    page: int = Form(1),
    catalogue_id: str = Form(""),
    flag: str = Form(""),
    sort: str = Form(""),
    db: Session = Depends(get_db),
):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    product = db.get(Product, product_id)
    if product is None:
        return RedirectResponse("/ops/catalogue", status_code=303)

    form = await request.form()
    membership = _parse_id_list(form.getlist("catalogue_ids"))

    hide_note = ""
    update_product_content(
        db,
        product,
        description=description,
        tags=tags,
        mark_ready=True if action == "ready" else (False if action == "unlist" else None),
    )
    set_product_catalogues(db, product, membership)
    if action == "hide":
        outcome = hide_products(db, [product.id])
        if outcome.failed:
            hide_note = outcome.failed[0]
    write_audit(
        db,
        actor=actor,
        action=f"catalogue.{action}",
        entity_type="products",
        entity_id=str(product_id),
        after={"publish_state": product.publish_state, "catalogue_ids": membership, "tags": product.tags},
    )
    db.commit()

    label = {
        "ready": f"{product.sku} marked ready to publish.",
        "unlist": f"{product.sku} removed from the publish list.",
        "hide": f"{product.sku} hidden from the website." if not hide_note else f"Could not hide {hide_note}",
    }.get(action, f"{product.sku} saved.")
    return _redirect_catalogue(
        view, q, page, label, "warn" if hide_note else "ok",
        catalogue_id=catalogue_id, flag=flag, sort=sort,
    )


@router.get("/media/{product_id}")
def product_media(product_id: int, db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if product is None or not product.primary_image_path:
        return RedirectResponse("/static/placeholder.svg", status_code=302)
    path = Path(product.primary_image_path)
    if not path.exists():
        return RedirectResponse("/static/placeholder.svg", status_code=302)
    return FileResponse(path)


# --------------------------------------------------------------- pipeline


@router.post("/pipeline/pull")
def run_pull(request: Request, db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    try:
        result = pull_from_tally(db, mode="manual")
        write_audit(
            db,
            actor=actor,
            action="pipeline.pull",
            entity_type="sync_runs",
            entity_id=str(result.run_id),
            after=result.counts,
        )
        db.commit()
        kind = "ok" if result.ok else "err"
        msg = result.message
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        kind, msg = "err", f"Tally pull failed: {exc}"
    return _redirect_home(msg, kind)


@router.post("/pipeline/publish")
def run_publish(request: Request, dry_run: str = Form(""), db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    try:
        result = publish_to_woocommerce(db, dry_run=dry_run == "1")
        write_audit(
            db,
            actor=actor,
            action="pipeline.publish",
            entity_type="sync_runs",
            entity_id=str(result.run_id),
            after=result.counts,
        )
        db.commit()
        kind = "ok" if result.ok else "warn"
        msg = result.message
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        kind, msg = "err", f"Publish failed: {exc}"
    return _redirect_home(msg, kind)


def _redirect_home(message: str, kind: str) -> RedirectResponse:
    return RedirectResponse("/ops/?" + urlencode({"msg": message, "kind": kind}), status_code=303)


@router.post("/pipeline/sync")
def run_sync(request: Request, db: Session = Depends(get_db)):
    """One button: pull from Tally, then publish everything that is ready."""
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    try:
        pulled = pull_from_tally(db, mode="manual")
        write_audit(
            db, actor=actor, action="pipeline.pull", entity_type="sync_runs",
            entity_id=str(pulled.run_id), after=pulled.counts,
        )
        db.commit()
        if not pulled.ok:
            return _redirect_home(f"Tally pull failed, nothing published. {pulled.message}", "err")
        published = publish_to_woocommerce(db)
        write_audit(
            db, actor=actor, action="pipeline.publish", entity_type="sync_runs",
            entity_id=str(published.run_id), after=published.counts,
        )
        db.commit()
        kind = "ok" if published.ok else "warn"
        return _redirect_home(f"Pulled: {pulled.message}. Publish: {published.message}.", kind)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _redirect_home(f"Pull and publish failed: {exc}", "err")


@router.post("/pipeline/clean-names")
def run_clean_names(request: Request, db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    try:
        count = clean_names(db)
        write_audit(db, actor=actor, action="catalogue.clean_names", after={"count": count})
        db.commit()
        return _redirect_home(f"Cleaned {count} name(s). SKUs are unchanged.", "ok")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _redirect_home(f"Could not clean names: {exc}", "err")


@router.get("/photos", response_class=HTMLResponse)
def photos_page(request: Request, db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    return _render(request, "photos.html", actor=actor, report=None)


@router.post("/photos/upload", response_class=HTMLResponse)
async def photos_upload(
    request: Request,
    photos: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    files = [(item.filename or "", item.file) for item in photos if item.filename]
    if not files:
        return _render(
            request, "photos.html", actor=actor, report=None,
            flash={"kind": "warn", "message": "Choose at least one picture."},
        )
    report = match_photos(db, files)
    write_audit(
        db, actor=actor, action="catalogue.bulk_photos",
        after={"saved": len(report.saved), "not_found": len(report.not_found)},
    )
    db.commit()
    return _render(request, "photos.html", actor=actor, report=report)


@router.get("/activity", response_class=HTMLResponse)
def activity(request: Request, db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    runs = db.query(SyncRun).order_by(SyncRun.id.desc()).limit(30).all()
    return _render(request, "activity.html", actor=actor, runs=runs)


# ----------------------------------------------------------------- orders


@router.get("/orders", response_class=HTMLResponse)
def orders_page(request: Request, db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    orders = db.query(Order).order_by(Order.id.desc()).limit(50).all()
    return _render(request, "orders.html", actor=actor, orders=orders)


@router.post("/orders/{order_id}/confirm")
def orders_confirm(
    order_id: int,
    request: Request,
    tally_ledger_name: str = Form(...),
    db: Session = Depends(get_db),
):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    try:
        confirm_order(db, order_id, actor=actor, tally_ledger_name=tally_ledger_name.strip())
        voucher = post_order_voucher(db, order_id, update_wc_status=False)
        write_audit(
            db,
            actor=actor,
            action="orders.confirm",
            entity_type="orders",
            entity_id=str(order_id),
            after={"voucher": voucher.post_status},
        )
        db.commit()
        flash = {
            "kind": "ok",
            "message": f"Order {order_id} confirmed · voucher {voucher.post_status}.",
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        flash = {"kind": "err", "message": str(exc)}
    orders = db.query(Order).order_by(Order.id.desc()).limit(50).all()
    return _render(request, "orders.html", actor=actor, orders=orders, flash=flash)


# ------------------------------------------------------------- access links


def _redirect_links(message: str, kind: str) -> RedirectResponse:
    return RedirectResponse("/ops/links?" + urlencode({"msg": message, "kind": kind}), status_code=303)


@router.get("/links", response_class=HTMLResponse)
def links_page(request: Request, db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    error = None
    links: list[dict] = []
    try:
        links = list_access()
    except AccessLinkError as exc:
        error = str(exc)
    catalogues = db.query(Catalogue).order_by(Catalogue.name.asc()).all()
    names = {c.slug: c.name for c in catalogues}
    for link in links:
        link["catalogue_names"] = [names.get(s, s) for s in link["slugs"]]
        link["slug_set"] = set(link["slugs"])
    return _render(
        request, "links.html", actor=actor, links=links, error=error, catalogues=catalogues
    )


def _slugs_from_form(form, db: Session) -> list[str]:
    ids = _parse_id_list(form.getlist("catalogue_ids"))
    if not ids:
        return []
    rows = db.query(Catalogue).filter(Catalogue.id.in_(ids)).all()
    return [row.slug for row in rows]


@router.post("/links/catalogues")
async def links_catalogues(request: Request, db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    form = await request.form()
    try:
        name = update_link_catalogues(str(form.get("token") or ""), _slugs_from_form(form, db))
        write_audit(db, actor=actor, action="links.catalogues", entity_type="access_links", entity_id=name)
        db.commit()
        return _redirect_links(f"Updated what '{name}' can see.", "ok")
    except AccessLinkError as exc:
        db.rollback()
        return _redirect_links(str(exc), "err")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _redirect_links(f"Could not update the link: {exc}", "err")


@router.get("/links/visitors.csv")
def links_visitors_csv(request: Request):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    try:
        body = visitors_csv()
    except AccessLinkError as exc:
        return _redirect_links(str(exc), "err")
    return Response(
        content=body,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="catalogue-visitors.csv"'},
    )


@router.post("/links/new")
async def links_new(request: Request, db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    form = await request.form()
    try:
        row = create_link(str(form.get("label") or ""), _slugs_from_form(form, db))
        write_audit(
            db,
            actor=actor,
            action="links.create",
            entity_type="access_links",
            entity_id=row["label"],
            after={"label": row["label"]},
        )
        db.commit()
        return _redirect_links(f"Link '{row['label']}' is ready to send.", "ok")
    except AccessLinkError as exc:
        db.rollback()
        return _redirect_links(str(exc), "err")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _redirect_links(f"Could not create the link: {exc}", "err")


@router.post("/links/revoke")
def links_revoke(request: Request, token: str = Form(...), db: Session = Depends(get_db)):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    try:
        removed = revoke_link(token)
        write_audit(
            db,
            actor=actor,
            action="links.revoke",
            entity_type="access_links",
            entity_id=removed,
        )
        db.commit()
        return _redirect_links(f"Link '{removed}' is switched off.", "ok")
    except AccessLinkError as exc:
        db.rollback()
        return _redirect_links(str(exc), "err")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return _redirect_links(f"Could not switch the link off: {exc}", "err")


# ------------------------------------------------------------------ help


@router.get("/guide", response_class=HTMLResponse)
def guide_page(request: Request):
    actor = _actor(request)
    if not actor:
        return _login_redirect()
    return _render(request, "guide.html", actor=actor)
