import asyncio
from playwright.async_api import TimeoutError as PlaywrightTimeoutError, async_playwright

from automation.runner import (
    LOGIN_EMAIL_SELECTOR,
    LOGIN_FORM_SELECTOR,
    LOGIN_FORM_VISIBLE_SELECTOR,
    LOGIN_PASSWORD_SELECTOR,
    LOGIN_PASSWORD_TAB_SELECTOR,
    LOGIN_SUBMIT_SELECTOR,
    LOGIN_TITLE,
)

BANAVIM_BASE_URL = "https://banavim.mujeres.gob.mx"


async def _is_login_page(page) -> bool:
    if (await page.title()).strip() == LOGIN_TITLE:
        return True
    return await page.locator(LOGIN_FORM_SELECTOR).count() > 0


async def _login(page, username: str, password: str) -> None:
    await page.click(LOGIN_PASSWORD_TAB_SELECTOR)
    await page.wait_for_selector(LOGIN_FORM_VISIBLE_SELECTOR, state="attached", timeout=10_000)
    await page.fill(LOGIN_EMAIL_SELECTOR, username)
    await page.fill(LOGIN_PASSWORD_SELECTOR, password)
    try:
        async with page.expect_navigation(wait_until="domcontentloaded", timeout=15_000):
            await page.click(LOGIN_SUBMIT_SELECTOR)
    except PlaywrightTimeoutError:
        pass
    if await _is_login_page(page):
        raise RuntimeError("BANAVIM login failed: still on the login page after submit.")


async def _parse_search_results(rows) -> list[dict]:
    results = []
    for row in rows:
        cells = await row.query_selector_all("td")
        if len(cells) < 4:
            continue
        euv_cell = await cells[0].query_selector("a")
        euv_id = (await euv_cell.inner_text()).strip() if euv_cell else ""
        if not euv_id:
            continue
        results.append(
            {
                "euv": euv_id,
                "nombre": (await cells[1].inner_text()).strip(),
                "apellido_paterno": (await cells[2].inner_text()).strip(),
                "apellido_materno": (await cells[3].inner_text()).strip(),
            }
        )
    return results


async def search_by_name(
    nombre: str | None = None,
    apellido_paterno: str | None = None,
    apellido_materno: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> list[dict]:
    if not any([nombre, apellido_paterno, apellido_materno]):
        raise ValueError("At least one name component must be provided")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        try:
            await page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded")

            if await _is_login_page(page):
                if not username or not password:
                    raise RuntimeError("Login required but USER/PASSWORD not provided.")
                await _login(page, username, password)
                await page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded")

            await page.wait_for_selector("#name", state="attached", timeout=15_000)

            for field_id, value in [("#name", nombre), ("#primer_apellido", apellido_paterno), ("#segundo_apellido", apellido_materno)]:
                await page.fill(field_id, value or "")

            try:
                async with page.expect_response(
                    lambda r: "/livewire/update" in r.url and r.request.method == "POST",
                    timeout=15_000,
                ):
                    await page.click("button.btn.btn-primary.pull-right")
            except PlaywrightTimeoutError:
                raise RuntimeError("Search request timed out waiting for Livewire response.")

            await page.wait_for_timeout(1000)
            rows = await page.query_selector_all("table.table tbody tr")
            return await _parse_search_results(rows)

        finally:
            await browser.close()


PREFERRED_EUV_PREFIX = "euv050384"


def pick_result(results: list[dict]) -> dict | None:
    if not results:
        return None
    for r in results:
        if r["euv"].lower().startswith(PREFERRED_EUV_PREFIX):
            return r
    return results[0]


class BANAVIMSearcher:
    def __init__(self):
        self._playwright = None
        self._browser = None
        self._page = None

    async def start(self, username: str, password: str) -> None:
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)
        self._page = await self._browser.new_page()

        await self._page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded")

        if await _is_login_page(self._page):
            await _login(self._page, username, password)
            await self._page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded")

        await self._page.wait_for_selector("#name", state="attached", timeout=15_000)

    async def search_by_name(
        self,
        nombre: str | None = None,
        apellido_paterno: str | None = None,
        apellido_materno: str | None = None,
    ) -> list[dict]:
        if not any([nombre, apellido_paterno, apellido_materno]):
            raise ValueError("At least one name component must be provided")

        for field_id in ("#name", "#primer_apellido", "#segundo_apellido"):
            await self._page.fill(field_id, "")

        for field_id, value in [("#name", nombre), ("#primer_apellido", apellido_paterno), ("#segundo_apellido", apellido_materno)]:
            await self._page.fill(field_id, value or "")

        try:
            async with self._page.expect_response(
                lambda r: "/livewire/update" in r.url and r.request.method == "POST",
                timeout=15_000,
            ):
                await self._page.click("button.btn.btn-primary.pull-right")
        except PlaywrightTimeoutError:
            raise RuntimeError("Search request timed out waiting for Livewire response.")

        await self._page.wait_for_timeout(1000)
        rows = await self._page.query_selector_all("table.table tbody tr")
        return await _parse_search_results(rows)

    async def close(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
