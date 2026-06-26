import asyncio
import re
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
LIVEWIRE_TIMEOUT = 60_000
NAVIGATION_TIMEOUT = 60_000
SELECTOR_TIMEOUT = 60_000


async def _is_login_page(page) -> bool:
    if (await page.title()).strip() == LOGIN_TITLE:
        return True
    return await page.locator(LOGIN_FORM_SELECTOR).count() > 0


async def _login(page, username: str, password: str) -> None:
    await page.click(LOGIN_PASSWORD_TAB_SELECTOR)
    await page.wait_for_selector(LOGIN_FORM_VISIBLE_SELECTOR, state="attached", timeout=10_000)
    await page.fill(LOGIN_EMAIL_SELECTOR, username)
    await page.fill(LOGIN_PASSWORD_SELECTOR, password)
    await page.click(LOGIN_SUBMIT_SELECTOR, no_wait_after=True)
    try:
        await page.wait_for_url("**/inicio*", timeout=NAVIGATION_TIMEOUT)
    except PlaywrightTimeoutError:
        pass
    await page.wait_for_timeout(2000)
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


async def _parse_search_results_full(rows) -> list[dict]:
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
                "fecha_nacimiento": (await cells[4].inner_text()).strip() if len(cells) > 4 else "",
                "ultimo_hecho": (await cells[5].inner_text()).strip() if len(cells) > 5 else "",
                "curp": (await cells[6].inner_text()).strip() if len(cells) > 6 else "",
            }
        )
    return results


async def _get_total_pages(page) -> int:
    try:
        text = await page.locator("p.legendtxt").first.inner_text()
        match = re.search(r"total de (\d+)\s+registros", text)
        if match:
            total = int(match.group(1))
            return (total + 14) // 15
    except Exception:
        pass
    return 1


async def _collect_all_pages(page) -> list[dict]:
    all_results = []
    seen_euvs = set()

    async def _read_page():
        rows = await page.query_selector_all("table.table tbody tr")
        return await _parse_search_results_full(rows)

    def _add_new(results):
        new_count = 0
        for r in results:
            if r["euv"] not in seen_euvs:
                seen_euvs.add(r["euv"])
                all_results.append(r)
                new_count += 1
        return new_count

    first_page = await _read_page()
    _add_new(first_page)

    total_pages = await _get_total_pages(page)
    print(f"Paginating: {total_pages} pages total, starting with {len(first_page)} results")

    for page_num in range(2, total_pages + 1):
        next_btn = page.locator('button[dusk="nextPage"]').first
        if await next_btn.count() == 0:
            break

        for _ in range(30):
            if await next_btn.evaluate("el => !el.disabled"):
                break
            await page.wait_for_timeout(2000)
        else:
            try:
                await page.reload(wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT)
                await page.wait_for_selector("table.table tbody tr", timeout=SELECTOR_TIMEOUT)
                next_btn = page.locator('button[dusk="nextPage"]').first
                if await next_btn.evaluate("el => el.disabled"):
                    break
            except Exception:
                break

        prev_euvs_page = {r["euv"] for r in (await _read_page())}

        for attempt in range(3):
            box = await next_btn.bounding_box()
            if box:
                await page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            else:
                print(f"DEBUG page {page_num}: no bounding box")
            await page.wait_for_timeout(5000)

            got_new = False
            for _ in range(10):
                await page.wait_for_timeout(2000)
                current = await _read_page()
                if current and {r["euv"] for r in current} != prev_euvs_page:
                    got_new = True
                    break

            if got_new:
                break
        else:
            break

        _add_new(current)
        print(f"Page {page_num}: {len(current)} rows, {len(all_results)} total")

    return all_results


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
            await page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT)

            if await _is_login_page(page):
                if not username or not password:
                    raise RuntimeError("Login required but USER/PASSWORD not provided.")
                await _login(page, username, password)
                await page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT)

            await page.wait_for_selector("#name", state="attached", timeout=SELECTOR_TIMEOUT)

            for field_id, value in [("#name", nombre), ("#primer_apellido", apellido_paterno), ("#segundo_apellido", apellido_materno)]:
                await page.fill(field_id, value or "")

            try:
                async with page.expect_response(
                    lambda r: "/livewire/update" in r.url and r.request.method == "POST",
                    timeout=LIVEWIRE_TIMEOUT,
                ):
                    await page.click("button.btn.btn-primary.pull-right")
            except PlaywrightTimeoutError:
                raise RuntimeError("Search request timed out waiting for Livewire response.")

            await page.wait_for_timeout(2000)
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


async def search_by_euv(
    euv_prefix: str,
    all_pages: bool = False,
    username: str | None = None,
    password: str | None = None,
) -> list[dict]:
    if not euv_prefix:
        raise ValueError("EUV prefix must be provided")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        try:
            await page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT)

            if await _is_login_page(page):
                if not username or not password:
                    raise RuntimeError("Login required but USER/PASSWORD not provided.")
                await _login(page, username, password)
                await page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT)

            await page.wait_for_selector("#name", state="attached", timeout=SELECTOR_TIMEOUT)

            await page.fill("#folio_euv", euv_prefix)

            try:
                async with page.expect_response(
                    lambda r: "/livewire/update" in r.url and r.request.method == "POST",
                    timeout=30_000,
                ):
                    await page.click("button.btn.btn-primary.pull-right")
            except PlaywrightTimeoutError:
                pass

            await page.wait_for_timeout(5000)
            try:
                await page.wait_for_selector("table.table tbody tr", timeout=LIVEWIRE_TIMEOUT)
            except PlaywrightTimeoutError:
                pass

            await page.wait_for_timeout(2000)

            if all_pages:
                return await _collect_all_pages(page)
            else:
                rows = await page.query_selector_all("table.table tbody tr")
                return await _parse_search_results_full(rows)

        finally:
            await browser.close()


class BANAVIMSearcher:
    def __init__(self):
        self._playwright = None
        self._browser = None
        self._page = None

    async def start(self, username: str, password: str) -> None:
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)
        self._page = await self._browser.new_page()

        await self._page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT)

        if await _is_login_page(self._page):
            await _login(self._page, username, password)
            await self._page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded", timeout=NAVIGATION_TIMEOUT)

        await self._page.wait_for_selector("#name", state="attached", timeout=SELECTOR_TIMEOUT)

    async def _clear_all_fields(self) -> None:
        for field_id in ("#name", "#primer_apellido", "#segundo_apellido", "#folio_euv", "#curp"):
            try:
                await self._page.fill(field_id, "")
            except Exception:
                pass

    async def _click_search(self) -> None:
        try:
            async with self._page.expect_response(
                lambda r: "/livewire/update" in r.url and r.request.method == "POST",
                timeout=LIVEWIRE_TIMEOUT,
            ):
                await self._page.click("button.btn.btn-primary.pull-right")
        except PlaywrightTimeoutError:
            raise RuntimeError("Search request timed out waiting for Livewire response.")

    async def search_by_name(
        self,
        nombre: str | None = None,
        apellido_paterno: str | None = None,
        apellido_materno: str | None = None,
    ) -> list[dict]:
        if not any([nombre, apellido_paterno, apellido_materno]):
            raise ValueError("At least one name component must be provided")

        await self._clear_all_fields()

        for field_id, value in [("#name", nombre), ("#primer_apellido", apellido_paterno), ("#segundo_apellido", apellido_materno)]:
            await self._page.fill(field_id, value or "")

        await self._click_search()
        await self._page.wait_for_timeout(2000)
        rows = await self._page.query_selector_all("table.table tbody tr")
        return await _parse_search_results(rows)

    async def search_by_euv(self, euv_prefix: str) -> list[dict]:
        await self._clear_all_fields()
        await self._page.fill("#folio_euv", euv_prefix)
        await self._click_search()
        await self._page.wait_for_timeout(2000)
        rows = await self._page.query_selector_all("table.table tbody tr")
        return await _parse_search_results_full(rows)

    async def search_by_euv_all_pages(self, euv_prefix: str) -> list[dict]:
        await self._clear_all_fields()
        await self._page.fill("#folio_euv", euv_prefix)
        await self._click_search()
        await self._page.wait_for_timeout(2000)
        return await _collect_all_pages(self._page)

    async def close(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
