import re
from pathlib import Path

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

# BANAVIM tipo_id -> name mapping (from the agregar-servicio form)
TIPO_ID_MAP = {
    "1": "Servicios de Psicología",
    "2": "Servicios de Sector Salud",
    "3": "Alojamiento de Emergencia",
    "4": "Servicios Jurídicos y/o Legales",
    "5": "Servicios de Trabajo Social",
    "6": "Servicios Educativos",
    "7": "Programas de Inclusión Social",
    "8": "Servicios de Orientación",
    "9": "Seguimiento a Medida y/u Orden de Protección",
    "10": "Servicios de los Cuerpos Policiales",
}

MODALIDAD_ID_MAP = {
    "1": "Presencial",
    "2": "Digital",
}


def _extract_id_from_url(url: str, segment: str) -> str | None:
    """Extract a numeric ID from a URL path segment like /seguimiento/12381."""
    match = re.search(rf"/{segment}/(\d+)", url)
    return match.group(1) if match else None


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


def _slugify(label: str) -> str:
    return (
        label.lower()
        .replace(" ", "_")
        .replace("á", "a").replace("é", "e").replace("í", "i")
        .replace("ó", "o").replace("ú", "u").replace("ñ", "n")
        .replace("?", "").replace("¿", "").replace("¡", "").replace("!", "")
        .replace(":", "").replace("/", "_").replace(".", "")
    )


async def _extract_table_rows(table_locator) -> list[dict]:
    """Extract table rows, skipping rows that are part of nested subtables."""
    headers = []
    ths = table_locator.locator("> thead th")
    th_count = await ths.count()
    for j in range(th_count):
        headers.append((await ths.nth(j).inner_text()).strip())

    rows = table_locator.locator("> tbody > tr")
    row_count = await rows.count()
    result = []

    for r in range(row_count):
        row = rows.nth(r)
        cells = row.locator("> td")
        cell_count = await cells.count()
        if cell_count == 0:
            continue

        row_dict = {}
        for c in range(cell_count):
            key = headers[c] if c < len(headers) else f"col_{c}"
            link = cells.nth(c).locator("a[href]").first
            text = (await cells.nth(c).inner_text()).strip()
            if await link.count() > 0:
                href = await link.get_attribute("href")
                row_dict[key] = text
                if href:
                    row_dict[f"{key}_url"] = href
            else:
                row_dict[key] = text
        result.append(row_dict)

    return result


async def _extract_h6_p_pairs(page) -> dict:
    result = {}
    h6s = page.locator("h6")
    count = await h6s.count()
    for i in range(count):
        h6 = h6s.nth(i)
        label = (await h6.inner_text()).strip()
        p = h6.locator("+ p").first
        if await p.count() > 0:
            value = (await p.inner_text()).strip()
            if value:
                result[_slugify(label)] = value
    return result


async def _extract_violence_case_detail(page, url: str) -> dict:
    await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    await page.wait_for_timeout(2000)

    detail = {}

    # Collect all h4 headings and their strong values
    h4s = page.locator("h4")
    count = await h4s.count()
    for i in range(count):
        h4 = h4s.nth(i)
        label = (await h4.inner_text()).strip()
        if not label:
            continue

        # Get strong values following this h4 (until next h4/h2)
        values = []
        strongs = h4.locator("~ strong")
        s_count = await strongs.count()
        for j in range(min(s_count, 10)):
            val = (await strongs.nth(j).inner_text()).strip()
            if val:
                values.append(val)

        slug = _slugify(label)
        if len(values) == 1:
            detail[slug] = values[0]
        elif len(values) > 1:
            detail[slug] = values

    # Narración de los hechos (in a sibling div/p)
    narr = page.locator("h4:text('Narración') ~ div, h4:text('Narración') + div, h4:text('Narración') + p").first
    if await narr.count() > 0:
        text = (await narr.inner_text()).strip()
        if text and len(text) > 10:
            detail["narracion"] = text

    # Ubicación: use row-based selectors to avoid matching parent containers
    ubic = {}
    row_pairs = page.locator("div.row")
    row_count = await row_pairs.count()
    for i in range(row_count):
        row = row_pairs.nth(i)
        label_el = row.locator("p").first
        strong_el = row.locator("strong").first
        if await label_el.count() > 0 and await strong_el.count() > 0:
            label_text = (await label_el.inner_text()).strip().rstrip(":")
            val_text = (await strong_el.inner_text()).strip()
            if label_text and val_text and len(label_text) < 50:
                ubic[_slugify(label_text)] = val_text
    if ubic:
        detail["ubicacion"] = ubic

    return detail


async def _extract_h5_strong_pairs(page) -> dict:
    """Extract h5 labels paired with strong values by position.

    On some BANAVIM pages, h5 and strong are in separate containers (not siblings).
    This function collects all content h5s and strongs, filters out footer/header noise,
    and maps them by position. For multi-value fields like "Fracciones", all subsequent
    strongs until the next h5 are collected as a list.
    """
    FOOTER_LABELS = {"enlaces", "qué es gob.mx", "que es gob.mx", "denuncia contra servidores públicos"}

    # Collect h5 labels (skip footer), noting their DOM index
    h5_indices = []  # (index_in_all_els, label)
    all_els = page.locator("h5, strong")
    el_count = await all_els.count()

    labels = []
    for i in range(el_count):
        tag = await all_els.nth(i).evaluate("el => el.tagName")
        if tag == "H5":
            text = (await all_els.nth(i).inner_text()).strip()
            if text.lower() not in FOOTER_LABELS and text:
                labels.append(text)
                h5_indices.append(i)

    # Collect all strong values
    strong_values = []
    for i in range(el_count):
        tag = await all_els.nth(i).evaluate("el => el.tagName")
        if tag == "STRONG":
            strong_values.append((await all_els.nth(i).inner_text()).strip())

    # Skip the first strong if it's the victim name (h3 header)
    h3_name = page.locator("h3:text('Nombre de la víctima'), h3:text('Nombre de la victima')").first
    if await h3_name.count() > 0 and strong_values:
        strong_values = strong_values[1:]

    # Map labels to values.
    # "Fracciones" is a multi-value field — collect all strongs until the next h5's strong position.
    result = {}
    val_idx = 0
    for label_i, label in enumerate(labels):
        if val_idx >= len(strong_values):
            break

        slug = _slugify(label)
        if slug == "fracciones":
            # Collect all remaining strongs up to the next section
            fracciones = []
            while val_idx < len(strong_values):
                v = strong_values[val_idx]
                if not v:
                    val_idx += 1
                    continue
                # Stop if we've gone past the expected number of fracciones
                # (heuristic: stop at the next non-Roman-numeral or after 10)
                if len(fracciones) >= 10:
                    break
                fracciones.append(v)
                val_idx += 1
            result[slug] = fracciones
        else:
            result[slug] = strong_values[val_idx]
            val_idx += 1

    return result


async def _extract_service_detail(page, url: str) -> dict:
    await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    await page.wait_for_timeout(2000)

    return await _extract_h5_strong_pairs(page)


async def _extract_aggressor_detail(page, url: str) -> dict:
    await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    await page.wait_for_timeout(2000)

    detail = {}

    # The aggressor page has h4 headings and strong values alternating in the DOM.
    # Pattern: h4 question -> strong answer(s) -> h4 question -> strong answer(s) ...
    # The first h4 ("¿Conoces a la persona...?") has 6 strongs before the next h4.

    # Collect all h3, h4, strong in DOM order
    els = page.locator("h3, h4, strong")
    count = await els.count()

    current_section = None
    section_values = []

    SECTION_MAP = {
        0: ["nombre", "edad", "sexo", "vinculo", "orientacion_sexual", "identidad_genero"],
    }
    DOMICILIO_LABELS = [
        "calle", "no_exterior", "no_interior",
        "codigo_postal", "colonia", "municipio", "entidad",
    ]

    h4_index = -1
    for i in range(count):
        tag = await els.nth(i).evaluate("el => el.tagName")
        text = (await els.nth(i).inner_text()).strip()

        if tag == "H4":
            # Save previous section's values
            if current_section is not None and section_values:
                _map_aggressor_section(detail, current_section, section_values, h4_index, DOMICILIO_LABELS)
            h4_index += 1
            current_section = text
            section_values = []
        elif tag == "STRONG":
            section_values.append(text)
        elif tag == "H3":
            # Save previous section before h3
            if current_section is not None and section_values:
                _map_aggressor_section(detail, current_section, section_values, h4_index, DOMICILIO_LABELS)
            current_section = None
            section_values = []

    # Save last section
    if current_section is not None and section_values:
        _map_aggressor_section(detail, current_section, section_values, h4_index, DOMICILIO_LABELS)

    return detail


def _map_aggressor_section(detail: dict, section: str, values: list[str], h4_index: int, domicilio_labels: list[str]) -> None:
    """Map collected strong values to the appropriate fields based on the h4 section."""
    section_lower = section.lower()

    if h4_index == 0:
        # First section: person details (nombre, edad, sexo, vinculo, orientacion, identidad)
        fields = ["nombre", "edad", "sexo", "vinculo", "orientacion_sexual", "identidad_genero"]
        for j, field in enumerate(fields):
            if j < len(values):
                detail[field] = values[j]

    elif "mismo domicilio" in section_lower:
        if values:
            detail["vive_en_el_mismo_domicilio"] = values[0]

    elif "extranjero" in section_lower:
        if values:
            detail["vive_en_el_extranjero"] = values[0]

    elif "conoce el domicilio" in section_lower:
        if values:
            detail["conoce_domicilio_agresor"] = values[0]

    elif "domicilio de la persona agresora" in section_lower:
        # Filter out empty values for positional mapping (empty strongs like "no interior" shift alignment)
        non_empty = [v for v in values if v]
        domicilio = {}
        for j, label in enumerate(domicilio_labels):
            if j < len(non_empty):
                domicilio[label] = non_empty[j]
        if domicilio:
            detail["domicilio"] = domicilio
        # Remaining non-empty values after domicilio
        remaining_labels = ["escolaridad", "ocupacion", "sabe_rfc_curp"]
        for j, label in enumerate(remaining_labels):
            idx = len(domicilio_labels) + j
            if idx < len(non_empty):
                detail[label] = non_empty[idx]

    elif "medios digitales" in section_lower:
        if values:
            detail["medios_digitales"] = values[0] if len(values) == 1 else values


async def _extract_orden_detail(page, url: str) -> dict:
    await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    await page.wait_for_timeout(2000)

    return await _extract_h5_strong_pairs(page)


class BANAVIMExtractor:
    def __init__(self):
        self._playwright = None
        self._browser = None
        self._page = None

    async def start(self, username: str, password: str) -> None:
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)
        self._page = await self._browser.new_page()

        await self._page.goto(f"{BANAVIM_BASE_URL}/expedientes", wait_until="domcontentloaded", timeout=60_000)

        if await _is_login_page(self._page):
            await _login(self._page, username, password)

    async def extract(self, euv: str, snapshot_path: str | None = None) -> dict:
        page = self._page
        url = f"{BANAVIM_BASE_URL}/expedientes/{euv}"
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        await page.wait_for_timeout(3000)

        if await _is_login_page(page):
            raise RuntimeError(f"Navigated to login page instead of expediente for {euv}.")

        if snapshot_path:
            await self.save_snapshot(snapshot_path)

        victim_info = await _extract_h6_p_pairs(page)

        # Find tables by matching their headers precisely
        all_tables = page.locator("table")
        table_count = await all_tables.count()

        cases_table = None
        aggressors_table = None
        services_table = None
        orders_table = None

        for t in range(table_count):
            table = all_tables.nth(t)
            ths = table.locator("> thead th")
            th_count = await ths.count()
            if th_count == 0:
                continue

            headers = []
            for j in range(th_count):
                headers.append((await ths.nth(j).inner_text()).strip().lower())

            joined = " ".join(headers)

            # Match tables precisely
            if "modalidad de violencia" in joined and "fecha" in joined and th_count >= 4:
                cases_table = table
            elif "vínculo" in joined or "vinculo" in joined:
                if "edad" in joined:
                    aggressors_table = table
            elif "subservicio" in joined and "tipo" in joined:
                services_table = table
            elif "tipo de orden" in joined or "autoridad emisora" in joined:
                orders_table = table

        # Extract summary data
        cases_raw = await _extract_table_rows(cases_table) if cases_table else []
        aggressors = await _extract_table_rows(aggressors_table) if aggressors_table else []
        services = await _extract_table_rows(services_table) if services_table else []
        orders = await _extract_table_rows(orders_table) if orders_table else []

        # Filter violence_cases: only keep rows that have a caso-violencia URL
        violence_cases = []
        for row in cases_raw:
            has_case_url = any(
                "/caso-violencia/" in str(v) for k, v in row.items() if k.endswith("_url")
            )
            if has_case_url:
                violence_cases.append(row)

        # Follow links for violence case details
        for case in violence_cases:
            case_url = None
            for k, v in case.items():
                if k.endswith("_url") and "/caso-violencia/" in str(v) and "/agregar-" not in str(v):
                    case_url = v
                    break
            if case_url:
                case["hecho_id"] = _extract_id_from_url(case_url, "caso-violencia")
                case["detail"] = await _extract_violence_case_detail(page, case_url)

        # Extract hecho_id from the first violence case for linking
        hecho_id = violence_cases[0].get("hecho_id") if violence_cases else None

        # Follow links for aggressor details
        for agg in aggressors:
            agg_url = agg.get("Nombre_url") or agg.get("col_0_url")
            if agg_url and "/datos-agresor/" in agg_url:
                agg["agresor_id"] = _extract_id_from_url(agg_url, "datos-agresor")
                if hecho_id:
                    agg["hecho_id"] = hecho_id
                agg["detail"] = await _extract_aggressor_detail(page, agg_url)

        # Follow links for service details
        for svc in services:
            svc_url = None
            for k, v in svc.items():
                if k.endswith("_url") and "/seguimiento/" in str(v):
                    svc_url = v
                    break
            if svc_url:
                svc["seguimiento_id"] = _extract_id_from_url(svc_url, "seguimiento")
                if hecho_id:
                    svc["hecho_id"] = hecho_id
                svc["detail"] = await _extract_service_detail(page, svc_url)

            # Map tipo name to tipo_id
            tipo_name = svc.get("Tipo", "")
            for tid, tname in TIPO_ID_MAP.items():
                if tname.lower() in tipo_name.lower() or tipo_name.lower() in tname.lower():
                    svc["tipo_id"] = tid
                    break

            # Map modalidad from detail if available
            modalidad = svc.get("detail", {}).get("modalidad_de_servicio", "")
            for mid, mname in MODALIDAD_ID_MAP.items():
                if mname.lower() in modalidad.lower():
                    svc["modalidad_servicio_id"] = mid
                    break

        # Follow links for protection order details
        for orden in orders:
            orden_url = None
            for k, v in orden.items():
                if k.endswith("_url") and "/orden-proteccion/" in str(v) and "/agregar-" not in str(v):
                    orden_url = v
                    break
            if orden_url:
                orden["orden_id"] = _extract_id_from_url(orden_url, "orden-proteccion")
                if hecho_id:
                    orden["hecho_id"] = hecho_id
                orden["detail"] = await _extract_orden_detail(page, orden_url)

        return {
            "euv": euv,
            "victim_info": victim_info,
            "violence_cases": violence_cases,
            "aggressors": aggressors,
            "services": services,
            "protection_orders": orders,
        }

    async def save_snapshot(self, path: str) -> None:
        html = await self._page.evaluate("document.documentElement.outerHTML")
        Path(path).write_text(html, encoding="utf-8")

    async def close(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
