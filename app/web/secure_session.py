"""Session middleware with per-request Secure cookies on HTTPS."""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class SecureSessionCookieMiddleware:
    """Adds the Secure attribute to session cookies when the request used HTTPS."""

    def __init__(self, app: ASGIApp, session_cookie_name: str = "session") -> None:
        self.app = app
        self.session_cookie_name = session_cookie_name

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        secure = _scope_is_https(scope)

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start" and secure:
                headers = list(message.get("headers", []))
                new_headers: list[tuple[bytes, bytes]] = []
                prefix = f"{self.session_cookie_name}=".encode()
                for name, value in headers:
                    if (
                        name.lower() == b"set-cookie"
                        and value.startswith(prefix)
                        and b"; Secure" not in value
                        and b"; secure" not in value
                    ):
                        value = value + b"; Secure"
                    new_headers.append((name, value))
                message = {**message, "headers": new_headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)


def _scope_is_https(scope: Scope) -> bool:
    scheme = scope.get("scheme", "http")
    if scheme == "https":
        return True
    headers = dict(scope.get("headers") or [])
    proto_raw = headers.get(b"x-forwarded-proto", b"")
    proto = proto_raw.decode("latin-1").split(",")[0].strip().lower()
    return proto == "https"
