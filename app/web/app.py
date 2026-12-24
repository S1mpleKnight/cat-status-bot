"""FastAPI admin application for cats, messages, settings, and stats."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated
from zoneinfo import available_timezones

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.db import get_db
from app.messages import validate_template
from app.security import (
    client_ip,
    csrf_valid,
    ensure_csrf_token,
    is_loopback_client,
    passwords_match,
)
from app.web.login_limit import (
    check_login_allowed,
    record_failed_login,
    reset_login_attempts,
)
from app.web.secure_session import SecureSessionCookieMiddleware
from app.web.uploads import save_sticker_upload

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"

TEMPLATE_LABELS = {
    "first_roll": "Первое выпадение за день",
    "repeat_roll": "Повторный запрос в тот же день",
    "chat_board_header": "Заголовок списка котов чата",
    "chat_board_line": "Строка списка котов чата",
    "chat_board_empty": "Пустой список котов чата",
    "no_cats": "Нет включённых котов",
    "stats_header": "Заголовок статистики",
    "stats_line": "Строка статистики",
    "stats_empty": "Пустая статистика",
    "help": "Справка /help",
}


def create_web_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Cat of the day admin",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        same_site="lax",
        https_only=False,
    )
    app.add_middleware(SecureSessionCookieMiddleware)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    def is_logged_in(request: Request) -> bool:
        return bool(request.session.get("admin"))

    def require_login(request: Request) -> RedirectResponse | None:
        if is_logged_in(request):
            return None
        return RedirectResponse("/login", status_code=303)

    def reject_cross_site(request: Request) -> HTMLResponse | None:
        site = request.headers.get("sec-fetch-site")
        if site is not None and site not in {"same-origin", "none"}:
            return HTMLResponse("Forbidden", status_code=403)
        return None

    def reject_bad_csrf(
        request: Request, form_token: str | None
    ) -> HTMLResponse | None:
        if not csrf_valid(request, form_token):
            return HTMLResponse("Forbidden", status_code=403)
        return None

    def flash(request: Request, message: str, error: bool = False) -> None:
        request.session["flash"] = {"message": message, "error": error}

    def pop_flash(request: Request) -> dict | None:
        return request.session.pop("flash", None)

    def render(request: Request, name: str, **context) -> HTMLResponse:
        context.setdefault("flash", pop_flash(request))
        context.setdefault("logged_in", is_logged_in(request))
        context.setdefault("csrf_token", ensure_csrf_token(request.session))
        return templates.TemplateResponse(request, name, context)

    async def save_upload(upload: UploadFile | None) -> str | None:
        if upload is None or not upload.filename:
            return None
        data = await upload.read()
        if not data:
            return None
        return save_sticker_upload(data, settings.upload_dir)

    @app.get("/login", response_class=HTMLResponse)
    async def login_form(request: Request) -> HTMLResponse:
        if is_logged_in(request):
            return RedirectResponse("/", status_code=303)
        return render(request, "login.html")

    @app.post("/login")
    async def login(
        request: Request,
        password: str = Form(...),
        csrf_token: str = Form(""),
    ):
        blocked = reject_cross_site(request)
        if blocked:
            return blocked
        csrf_block = reject_bad_csrf(request, csrf_token)
        if csrf_block:
            return csrf_block
        db = get_db()
        ip = client_ip(request)
        limit = await check_login_allowed(db, ip)
        if not limit.allowed:
            flash(
                request,
                "Слишком много попыток входа. Подождите и попробуйте снова.",
                error=True,
            )
            return RedirectResponse("/login", status_code=303)
        if passwords_match(password, settings.admin_password):
            await reset_login_attempts(db, ip)
            request.session["admin"] = True
            return RedirectResponse("/", status_code=303)
        await record_failed_login(db, ip)
        flash(request, "Неверный пароль.", error=True)
        return RedirectResponse("/login", status_code=303)

    @app.post("/logout")
    async def logout(request: Request, csrf_token: str = Form("")):
        blocked = reject_cross_site(request)
        if blocked:
            return blocked
        csrf_block = reject_bad_csrf(request, csrf_token)
        if csrf_block:
            return csrf_block
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request):
        redirect = require_login(request)
        if redirect:
            return redirect
        db = get_db()
        overview = await db.stats_overview()
        cats = await db.list_cats()
        tz_name = await db.get_setting("timezone")
        return render(
            request,
            "dashboard.html",
            overview=overview,
            cats=cats,
            timezone=tz_name,
            bot_configured=bool(settings.bot_token),
        )

    @app.get("/cats", response_class=HTMLResponse)
    async def cats_page(request: Request):
        redirect = require_login(request)
        if redirect:
            return redirect
        cats = await get_db().list_cats()
        return render(request, "cats.html", cats=cats)

    @app.get("/cats/new", response_class=HTMLResponse)
    async def cat_new(request: Request):
        redirect = require_login(request)
        if redirect:
            return redirect
        return render(request, "cat_form.html", cat=None)

    @app.post("/cats/new")
    async def cat_create(
        request: Request,
        name: str = Form(...),
        description: str = Form(""),
        weight: int = Form(1),
        sort_order: int = Form(0),
        enabled: str | None = Form(None),
        image: Annotated[UploadFile | None, File()] = None,
        csrf_token: str = Form(""),
    ):
        blocked = reject_cross_site(request)
        if blocked:
            return blocked
        csrf_block = reject_bad_csrf(request, csrf_token)
        if csrf_block:
            return csrf_block
        redirect = require_login(request)
        if redirect:
            return redirect
        try:
            image_path = await save_upload(image)
        except ValueError as exc:
            flash(request, str(exc), error=True)
            return RedirectResponse("/cats/new", status_code=303)
        await get_db().create_cat(
            name=name.strip(),
            description=description.strip(),
            weight=weight,
            image_path=image_path,
            enabled=enabled == "on",
            sort_order=sort_order,
        )
        flash(request, _saved_cat_message("Кот добавлен.", image_path))
        return RedirectResponse("/cats", status_code=303)

    @app.get("/cats/{cat_id}", response_class=HTMLResponse)
    async def cat_edit(request: Request, cat_id: int):
        redirect = require_login(request)
        if redirect:
            return redirect
        cat = await get_db().get_cat(cat_id)
        if cat is None:
            flash(request, "Такого кота нет.", error=True)
            return RedirectResponse("/cats", status_code=303)
        return render(request, "cat_form.html", cat=cat)

    @app.post("/cats/{cat_id}")
    async def cat_update(
        request: Request,
        cat_id: int,
        name: str = Form(...),
        description: str = Form(""),
        weight: int = Form(1),
        sort_order: int = Form(0),
        enabled: str | None = Form(None),
        image: Annotated[UploadFile | None, File()] = None,
        remove_image: str | None = Form(None),
        csrf_token: str = Form(""),
    ):
        blocked = reject_cross_site(request)
        if blocked:
            return blocked
        csrf_block = reject_bad_csrf(request, csrf_token)
        if csrf_block:
            return csrf_block
        redirect = require_login(request)
        if redirect:
            return redirect
        db = get_db()
        cat = await db.get_cat(cat_id)
        if cat is None:
            flash(request, "Такого кота нет.", error=True)
            return RedirectResponse("/cats", status_code=303)
        image_path = cat.image_path
        if remove_image == "on":
            image_path = None
        try:
            uploaded = await save_upload(image)
        except ValueError as exc:
            flash(request, str(exc), error=True)
            return RedirectResponse(f"/cats/{cat_id}", status_code=303)
        if uploaded:
            image_path = uploaded
        await db.update_cat(
            cat_id=cat_id,
            name=name.strip(),
            description=description.strip(),
            weight=weight,
            image_path=image_path,
            enabled=enabled == "on",
            sort_order=sort_order,
        )
        flash(
            request,
            _saved_cat_message(
                "Изменения сохранены. Бот подхватит их сразу.",
                uploaded,
            ),
        )
        return RedirectResponse("/cats", status_code=303)

    @app.post("/cats/{cat_id}/delete")
    async def cat_delete(
        request: Request,
        cat_id: int,
        csrf_token: str = Form(""),
    ):
        blocked = reject_cross_site(request)
        if blocked:
            return blocked
        csrf_block = reject_bad_csrf(request, csrf_token)
        if csrf_block:
            return csrf_block
        redirect = require_login(request)
        if redirect:
            return redirect
        await get_db().delete_cat(cat_id)
        flash(request, "Кот удалён вместе со связанными выпадениями.")
        return RedirectResponse("/cats", status_code=303)

    @app.get("/messages", response_class=HTMLResponse)
    async def messages_page(request: Request):
        redirect = require_login(request)
        if redirect:
            return redirect
        stored = await get_db().get_all_templates()
        return render(
            request,
            "messages.html",
            templates_map=stored,
            labels=TEMPLATE_LABELS,
        )

    @app.post("/messages")
    async def messages_save(request: Request):
        blocked = reject_cross_site(request)
        if blocked:
            return blocked
        form = await request.form()
        token = form.get("csrf_token")
        csrf_block = reject_bad_csrf(request, str(token) if token is not None else None)
        if csrf_block:
            return csrf_block
        redirect = require_login(request)
        if redirect:
            return redirect
        db = get_db()
        for key in TEMPLATE_LABELS:
            body = str(form.get(key, "")).strip()
            unknown = validate_template(body)
            if unknown:
                flash(
                    request,
                    (
                        f"В шаблоне «{TEMPLATE_LABELS[key]}» неизвестные "
                        f"поля: {', '.join(unknown)}."
                    ),
                    error=True,
                )
                return RedirectResponse("/messages", status_code=303)
            await db.set_template(key, body)
        flash(request, "Сообщения сохранены.")
        return RedirectResponse("/messages", status_code=303)

    @app.get("/settings", response_class=HTMLResponse)
    async def settings_page(request: Request):
        redirect = require_login(request)
        if redirect:
            return redirect
        db = get_db()
        zones = sorted(available_timezones())
        return render(
            request,
            "settings.html",
            timezone=await db.get_setting("timezone"),
            bot_title=await db.get_setting("bot_title"),
            zones=zones,
        )

    @app.post("/settings")
    async def settings_save(
        request: Request,
        timezone: str = Form(...),
        bot_title: str = Form(...),
        csrf_token: str = Form(""),
    ):
        blocked = reject_cross_site(request)
        if blocked:
            return blocked
        csrf_block = reject_bad_csrf(request, csrf_token)
        if csrf_block:
            return csrf_block
        redirect = require_login(request)
        if redirect:
            return redirect
        if timezone not in available_timezones():
            flash(request, "Неизвестный часовой пояс.", error=True)
            return RedirectResponse("/settings", status_code=303)
        db = get_db()
        await db.set_setting("timezone", timezone)
        await db.set_setting("bot_title", bot_title.strip() or "Какой ты сегодня кот")
        flash(request, "Настройки сохранены.")
        return RedirectResponse("/settings", status_code=303)

    @app.get("/stats", response_class=HTMLResponse)
    async def stats_page(request: Request, chat_id: int | None = None):
        redirect = require_login(request)
        if redirect:
            return redirect
        db = get_db()
        overview = await db.stats_overview()
        rows = await db.stats_by_cat(chat_id=chat_id)
        total = sum(int(row["count"]) for row in rows)
        return render(
            request,
            "stats.html",
            overview=overview,
            rows=rows,
            total=total,
            chat_id=chat_id,
        )

    @app.get("/media")
    async def media(request: Request, path: str):
        redirect = require_login(request)
        if redirect:
            return redirect
        resolved = Path(path).resolve()
        allowed_roots = [
            settings.upload_dir.resolve(),
            settings.seed_image_dir.resolve(),
        ]
        if not any(_is_relative_to(resolved, root) for root in allowed_roots):
            return HTMLResponse("Not found", status_code=404)
        if not resolved.is_file():
            return HTMLResponse("Not found", status_code=404)
        return FileResponse(resolved)

    @app.get("/health")
    async def health(request: Request):
        if not is_loopback_client(request):
            return HTMLResponse("Not found", status_code=404)
        return {"status": "ok"}

    return app


def _saved_cat_message(prefix: str, image_path: str | None) -> str:
    if image_path is None:
        return prefix
    size_kb = max(1, round(Path(image_path).stat().st_size / 1024))
    return f"{prefix} Картинка подготовлена как стикер 512×512, {size_kb} КБ."


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False
