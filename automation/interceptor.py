from playwright.async_api import Route, Request
from domain.models import ExecutionMode


class FormInterceptor:
    def __init__(self, mode: ExecutionMode, pattern: str):
        self.mode = mode
        self.pattern = pattern
        self._captured: dict | None = None

    async def handler(self, route: Route) -> None:
        request: Request = route.request

        if request.method.upper() != "POST":
            await route.continue_()
            return

        self._captured = {
            "url": request.url,
            "method": request.method,
            "headers": await request.all_headers(),
            "post_data": request.post_data,
        }

        if self.mode == ExecutionMode.DRY_RUN:
            # Return a fake 200 — request never reaches the server
            await route.fulfill(
                status=200,
                content_type="text/html",
                body="<html><body>dry_run_ok</body></html>",
            )
        else:
            await route.continue_()

    @property
    def captured(self) -> dict | None:
        return self._captured
