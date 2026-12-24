"""FastAPI admin application for cats, messages, settings, and stats."""

from __future__ import annotations

from pathlib import Path
from zoneinfo import available_timezones

from fastapi import FastAPI, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.datastructures import FormData
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.db import (
    BUILTIN_STATS,
    STAT_CUSTOM_1,
    STAT_CUSTOM_2,
    STAT_LUCK,
    STAT_MOOD,
    STAT_SANITY,
    CardStat,
    CatCard,
    get_db,
)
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
from app.web.uploads import save_card_upload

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

    async def save_upload(upload: StarletteUploadFile | None) -> str | None:
        if upload is None or not upload.filename:
            return None
        data = await upload.read()
        if not data:
            return None
        return save_card_upload(data, settings.upload_dir)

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
        return render(
            request,
            "cat_form.html",
            cat=None,
            form=_blank_card_form(),
        )

    @app.post("/cats/new")
    async def cat_create(request: Request):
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
        parsed, error = _parse_card_form(form)
        if error:
            return render(
                request,
                "cat_form.html",
                cat=None,
                form=_form_values(form),
                flash={"message": error, "error": True},
            )
        image = _upload_from_form(form)
        try:
            image_path = await save_upload(image)
        except ValueError as exc:
            return render(
                request,
                "cat_form.html",
                cat=None,
                form=_form_values(form),
                flash={"message": str(exc), "error": True},
            )
        await get_db().save_cat_card(
            cat_id=None,
            name=parsed["name"],
            character=parsed["character"],
            main_phrase=parsed["main_phrase"],
            extra_phrases=parsed["extra_phrases"],
            forecast=parsed["forecast"],
            stats=parsed["stats"],
            weight=parsed["weight"],
            image_path=image_path,
            enabled=parsed["enabled"],
            sort_order=parsed["sort_order"],
        )
        flash(request, _saved_cat_message("Кот добавлен.", image_path))
        return RedirectResponse("/cats", status_code=303)

    @app.get("/cats/{cat_id}", response_class=HTMLResponse)
    async def cat_edit(request: Request, cat_id: int):
        redirect = require_login(request)
        if redirect:
            return redirect
        card = await get_db().get_cat_card(cat_id)
        if card is None:
            flash(request, "Такого кота нет.", error=True)
            return RedirectResponse("/cats", status_code=303)
        return render(
            request,
            "cat_form.html",
            cat=card.cat,
            form=_card_form_from_saved(card),
        )

    @app.post("/cats/{cat_id}")
    async def cat_update(request: Request, cat_id: int):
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
        card = await db.get_cat_card(cat_id)
        if card is None:
            flash(request, "Такого кота нет.", error=True)
            return RedirectResponse("/cats", status_code=303)
        parsed, error = _parse_card_form(form)
        if error:
            return render(
                request,
                "cat_form.html",
                cat=card.cat,
                form=_form_values(form),
                flash={"message": error, "error": True},
            )
        image_path = card.cat.image_path
        if str(form.get("remove_image") or "") == "on":
            image_path = None
        try:
            uploaded = await save_upload(_upload_from_form(form))
        except ValueError as exc:
            return render(
                request,
                "cat_form.html",
                cat=card.cat,
                form=_form_values(form),
                flash={"message": str(exc), "error": True},
            )
        if uploaded:
            image_path = uploaded
        await db.save_cat_card(
            cat_id=cat_id,
            name=parsed["name"],
            character=parsed["character"],
            main_phrase=parsed["main_phrase"],
            extra_phrases=parsed["extra_phrases"],
            forecast=parsed["forecast"],
            stats=parsed["stats"],
            weight=parsed["weight"],
            image_path=image_path,
            enabled=parsed["enabled"],
            sort_order=parsed["sort_order"],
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
    return (
        f"{prefix} Картинка сохранена как WEBP с исходными пропорциями, {size_kb} КБ."
    )


def _blank_card_form() -> dict:
    """Return empty values for a new cat card form."""
    return {
        "name": "",
        "character": "",
        "main_phrase": "",
        "extra_phrases": ["", ""],
        "forecast": "",
        "mood_min": "",
        "mood_max": "",
        "luck_min": "",
        "luck_max": "",
        "sanity_min": "",
        "sanity_max": "",
        "custom1_key": "",
        "custom1_emoji": "",
        "custom1_label": "",
        "custom1_min": "",
        "custom1_max": "",
        "custom2_key": "",
        "custom2_emoji": "",
        "custom2_label": "",
        "custom2_min": "",
        "custom2_max": "",
        "weight": "1",
        "sort_order": "0",
        "enabled": True,
        "remove_image": False,
    }


def _card_form_from_saved(card: CatCard) -> dict:
    """Fill the editor from a stored cat card."""
    stats = {stat.stat_key: stat for stat in card.stats}
    extras = list(card.extra_phrases) or ["", ""]
    form = _blank_card_form()
    form.update(
        {
            "name": card.cat.name,
            "character": card.cat.character,
            "main_phrase": card.main_phrase,
            "extra_phrases": extras,
            "forecast": card.forecast,
            "weight": str(card.cat.weight),
            "sort_order": str(card.cat.sort_order),
            "enabled": card.cat.enabled,
        }
    )
    mood = stats.get(BUILTIN_STATS[0][0])
    luck = stats.get(BUILTIN_STATS[1][0])
    sanity = stats.get(BUILTIN_STATS[2][0])
    custom_stats = [
        stat
        for stat in card.stats
        if stat.stat_key not in {STAT_MOOD, STAT_LUCK, STAT_SANITY}
    ]
    custom1 = custom_stats[0] if custom_stats else stats.get(STAT_CUSTOM_1)
    custom2 = custom_stats[1] if len(custom_stats) > 1 else stats.get(STAT_CUSTOM_2)
    if mood is not None:
        form["mood_min"] = str(mood.min_percent)
        form["mood_max"] = str(mood.max_percent)
    if luck is not None:
        form["luck_min"] = str(luck.min_percent)
        form["luck_max"] = str(luck.max_percent)
    if sanity is not None:
        form["sanity_min"] = str(sanity.min_percent)
        form["sanity_max"] = str(sanity.max_percent)
    if custom1 is not None:
        form["custom1_key"] = custom1.stat_key
        form["custom1_emoji"] = custom1.emoji
        form["custom1_label"] = custom1.label
        form["custom1_min"] = str(custom1.min_percent)
        form["custom1_max"] = str(custom1.max_percent)
    if custom2 is not None:
        form["custom2_key"] = custom2.stat_key
        form["custom2_emoji"] = custom2.emoji
        form["custom2_label"] = custom2.label
        form["custom2_min"] = str(custom2.min_percent)
        form["custom2_max"] = str(custom2.max_percent)
    return form


def _form_values(form: FormData) -> dict:
    """Copy submitted card fields so a failed save can redisplay the form."""
    extras = [str(value) for value in form.getlist("extra_phrases")]
    values = _blank_card_form()
    for key in values:
        if key in {"extra_phrases", "enabled", "remove_image"}:
            continue
        values[key] = str(form.get(key) or "")
    values["extra_phrases"] = extras or ["", ""]
    values["enabled"] = str(form.get("enabled") or "") == "on"
    values["remove_image"] = str(form.get("remove_image") or "") == "on"
    return values


def _upload_from_form(form: FormData) -> StarletteUploadFile | None:
    upload = form.get("image")
    if isinstance(upload, StarletteUploadFile):
        return upload
    return None


def _parse_card_form(form: FormData) -> tuple[dict | None, str | None]:
    """Validate required card fields and percent ranges."""
    name = str(form.get("name") or "").strip()
    character = str(form.get("character") or "").strip()
    main_phrase = str(form.get("main_phrase") or "").strip()
    forecast = str(form.get("forecast") or "").strip()
    extra_phrases = [
        str(value).strip()
        for value in form.getlist("extra_phrases")
        if str(value).strip()
    ]
    if not name:
        return None, "Укажите имя кота."
    if not character:
        return None, "Укажите характер кота."
    if not main_phrase:
        return None, "Укажите главную фразу."
    if not forecast:
        return None, "Укажите прогноз."
    try:
        stats = _parse_stats(form)
        weight = _parse_int(str(form.get("weight") or ""), "вес", minimum=1)
        sort_order = _parse_int(
            str(form.get("sort_order") or "0"),
            "порядок",
            minimum=None,
        )
    except ValueError as exc:
        return None, str(exc)
    return (
        {
            "name": name,
            "character": character,
            "main_phrase": main_phrase,
            "extra_phrases": extra_phrases,
            "forecast": forecast,
            "stats": stats,
            "weight": weight,
            "sort_order": sort_order,
            "enabled": str(form.get("enabled") or "") == "on",
        },
        None,
    )


def _parse_stats(form: FormData) -> list[CardStat]:
    stats: list[CardStat] = []
    prefixes = {
        STAT_MOOD: "mood",
        STAT_LUCK: "luck",
        STAT_SANITY: "sanity",
    }
    for stat_key, emoji, label, sort_order in BUILTIN_STATS:
        prefix = prefixes[stat_key]
        min_percent, max_percent = _parse_range(
            str(form.get(f"{prefix}_min") or ""),
            str(form.get(f"{prefix}_max") or ""),
            label,
        )
        stats.append(
            CardStat(
                stat_key=stat_key,
                label=label,
                emoji=emoji,
                min_percent=min_percent,
                max_percent=max_percent,
                sort_order=sort_order,
            )
        )
    for default_key, prefix, title, sort_order in (
        (STAT_CUSTOM_1, "custom1", "первой своей характеристики", 40),
        (STAT_CUSTOM_2, "custom2", "второй своей характеристики", 50),
    ):
        emoji = str(form.get(f"{prefix}_emoji") or "").strip()
        label = str(form.get(f"{prefix}_label") or "").strip()
        stat_key = str(form.get(f"{prefix}_key") or "").strip() or default_key
        if not emoji:
            raise ValueError(f"Укажите эмодзи {title}.")
        if not label:
            raise ValueError(f"Укажите название {title}.")
        min_percent, max_percent = _parse_range(
            str(form.get(f"{prefix}_min") or ""),
            str(form.get(f"{prefix}_max") or ""),
            label,
        )
        stats.append(
            CardStat(
                stat_key=stat_key,
                label=label,
                emoji=emoji,
                min_percent=min_percent,
                max_percent=max_percent,
                sort_order=sort_order,
            )
        )
    return stats


def _parse_range(min_raw: str, max_raw: str, label: str) -> tuple[int, int]:
    if not min_raw.strip() or not max_raw.strip():
        raise ValueError(f"Укажите диапазон процентов для «{label}».")
    min_percent = _parse_int(min_raw, f"минимум «{label}»", minimum=0, maximum=100)
    max_percent = _parse_int(max_raw, f"максимум «{label}»", minimum=0, maximum=100)
    if min_percent > max_percent:
        raise ValueError(f"Минимум «{label}» не может быть больше максимума.")
    return min_percent, max_percent


def _parse_int(
    raw: str,
    label: str,
    *,
    minimum: int | None,
    maximum: int | None = None,
) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"Поле «{label}» должно быть целым числом.") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"Поле «{label}» не может быть меньше {minimum}.")
    if maximum is not None and value > maximum:
        raise ValueError(f"Поле «{label}» не может быть больше {maximum}.")
    return value


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False
