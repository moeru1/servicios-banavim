import asyncio
import os
from playwright.async_api import TimeoutError as PlaywrightTimeoutError, async_playwright
from domain.models import ExecutionMode, FormDefinition, FormPayload, LoginCredentials, SubmissionResult
from automation.interceptor import FormInterceptor
from automation.filler import FormFiller

LOGIN_TITLE = "Iniciar sesión | Banavim"
LOGIN_PASSWORD_TAB_SELECTOR = "#usuario_contrasena"
LOGIN_FORM_SELECTOR = "#iniciar-usuario form[action$='/login']"
LOGIN_FORM_VISIBLE_SELECTOR = "#iniciar-usuario:not(.d-none)"
LOGIN_EMAIL_SELECTOR = "#email"
LOGIN_PASSWORD_SELECTOR = "#password"
LOGIN_SUBMIT_SELECTOR = "#iniciar-usuario button[type='submit']"
LOGIN_ERROR_SELECTORS = (
    ".alerta-error",
    ".invalid-feedback",
    ".ui-messages-error-summary",
    ".ui-messages-error-detail",
)


async def _is_login_page(page) -> bool:
    if (await page.title()).strip() == LOGIN_TITLE:
        return True

    return await page.locator(LOGIN_FORM_SELECTOR).count() > 0


async def _read_login_error(page) -> str | None:
    for selector in LOGIN_ERROR_SELECTORS:
        locator = page.locator(selector)
        if await locator.count():
            message = await locator.first.text_content()
            if message:
                return " ".join(message.split())
    return None


async def _wait_for_form_selector(page, selector: str, timeout: int = 30_000) -> None:
    try:
        await page.wait_for_selector(selector, state="attached", timeout=timeout)
    except PlaywrightTimeoutError as e:
        title = await page.title()
        detail = ""
        if await _is_login_page(page):
            login_error = await _read_login_error(page)
            if login_error:
                detail = f" BANAVIM is still showing the login page: {login_error}"
            else:
                detail = " BANAVIM is still showing the login page."

        raise RuntimeError(
            f"Expected form selector '{selector}' was not found. Loaded title='{title}', url='{page.url}'.{detail}"
        ) from e


async def _perform_login(page, credentials: LoginCredentials, target_selector: str) -> None:
    print("[runner] login page detected; attempting USER/PASSWORD login")
    await page.click(LOGIN_PASSWORD_TAB_SELECTOR)
    await page.wait_for_selector(LOGIN_FORM_VISIBLE_SELECTOR, state="attached", timeout=10_000)
    await page.fill(LOGIN_EMAIL_SELECTOR, credentials.username)
    await page.fill(LOGIN_PASSWORD_SELECTOR, credentials.password)

    try:
        async with page.expect_navigation(wait_until="domcontentloaded", timeout=15_000):
            await page.click(LOGIN_SUBMIT_SELECTOR)
    except PlaywrightTimeoutError:
        print("[runner] login submit did not trigger a full navigation; checking resulting page state")

    if await _is_login_page(page):
        login_error = await _read_login_error(page)
        if login_error:
            raise RuntimeError(f"BANAVIM login failed using USER/PASSWORD: {login_error}")
        raise RuntimeError("BANAVIM login failed using USER/PASSWORD: still on the login page after submit.")

    await _wait_for_form_selector(page, target_selector)


async def run_submission(
    definition: FormDefinition,
    payload: FormPayload,
    mode: ExecutionMode,
    url_params: dict[str, str] | None = None,
    credentials: LoginCredentials | None = None,
) -> SubmissionResult:
    url = definition.url.format(**(url_params or {}))
    interceptor = FormInterceptor(mode, definition.intercept_pattern)

    async with async_playwright() as p:
        # Visible in DRY_RUN so you can watch; headless in REAL for automation
        headless_flag = (mode == ExecutionMode.REAL) or os.getenv("FORCE_HEADLESS") == "1"
        print(f"[runner] launching browser (headless={headless_flag})")
        browser = await p.chromium.launch(headless=headless_flag)
        print("[runner] browser launched")
        page = await browser.new_page()
        print("[runner] new page created")

        # Wire up interception BEFORE navigation — catches any early POST
        print(f"[runner] setting route pattern={definition.intercept_pattern}")
        await page.route(definition.intercept_pattern, interceptor.handler)
        print("[runner] route set")

        # Attach a dialog handler to avoid blocking on unexpected alerts/prompts
        async def _handle_dialog(dialog):
            try:
                print(f"[runner] dialog detected: type={dialog.type}, message={dialog.message}")
                await dialog.dismiss()
                print("[runner] dialog dismissed")
            except Exception as _e:
                print(f"[runner] failed to dismiss dialog: {_e}")

        page.on("dialog", lambda d: asyncio.create_task(_handle_dialog(d)))

        # Attach console and network listeners for debugging
        def _on_console(msg):
            try:
                print(f"[browser console] {msg.type}: {msg.text}")
            except Exception:
                pass

        page.on("console", _on_console)
        page.on("response", lambda r: print(f"[response] {r.status} {r.url}"))
        page.on("requestfailed", lambda req: print(f"[requestfailed] {req.url}"))

        try:
            # Use domcontentloaded + asyncio.wait_for to ensure we don't hang indefinitely
            print(f"[runner] navigating to {url} (wait_until=domcontentloaded, wrapped timeout=30s)")
            try:
                await asyncio.wait_for(page.goto(url, wait_until="domcontentloaded"), timeout=30)
                print("[runner] page.goto completed (domcontentloaded)")
            except asyncio.TimeoutError:
                print("[runner] page.goto timed out — capturing debug artifacts (html)")
                try:
                    html = await page.evaluate("document.documentElement.outerHTML")
                    with open("debug_navigation_timeout.html", "w", encoding="utf-8") as f:
                        f.write(html)
                    print("[runner] saved debug_navigation_timeout.html")
                except Exception as capture_e:
                    print(f"[runner] failed to capture debug artifacts: {capture_e}")
                raise

            first_field = next(iter(definition.fields.values()))
            first_selector = first_field.selector

            if await _is_login_page(page):
                if credentials is None:
                    raise RuntimeError("BANAVIM returned the login page, but no USER/PASSWORD credentials were provided.")
                await _perform_login(page, credentials, first_selector)

            print(f"[runner] waiting for first field selector: {first_selector}")
            await _wait_for_form_selector(page, first_selector)
            print("[runner] first field selector found")

            filler = FormFiller(page, definition)
            print("[runner] starting filler.fill")
            await filler.fill(payload)
            print("[runner] filler.fill done")

            print(f"[runner] clicking submit selector={definition.submit_selector}")
            await page.click(definition.submit_selector)
            print("[runner] clicked submit")

            # Wait for the intercepted POST (or real redirect) to settle
            print("[runner] waiting for networkidle after submit")
            await page.wait_for_load_state("networkidle")
            print("[runner] post-submit networkidle reached")

        except Exception as e:
            print(f"[runner] caught exception: {e}")
            return SubmissionResult(mode=mode, payload=payload, error=str(e))
        finally:
            print("[runner] closing browser")
            await browser.close()

    return SubmissionResult(
        mode=mode,
        payload=payload,
        intercepted_request=interceptor.captured,
        response_status=200 if interceptor.captured else None,
    )
