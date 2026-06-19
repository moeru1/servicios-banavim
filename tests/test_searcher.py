import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from automation.searcher import _parse_search_results, search_by_name, pick_result, BANAVIMSearcher


def _make_mock_cell(text: str):
    cell = AsyncMock()
    cell.inner_text = AsyncMock(return_value=text)
    return cell


def _make_mock_row(cell_texts: list[str]):
    row = AsyncMock()
    cells = [_make_mock_cell(t) for t in cell_texts]
    row.query_selector_all = AsyncMock(return_value=cells)

    first_cell = cells[0] if cells else None
    if first_cell and cell_texts:
        euv_link = AsyncMock()
        euv_link.inner_text = AsyncMock(return_value=cell_texts[0])
        first_cell.query_selector = AsyncMock(return_value=euv_link)
    else:
        first_cell.query_selector = AsyncMock(return_value=None)

    return row


@pytest.mark.asyncio
async def test_parse_search_results_single_row():
    row = _make_mock_row(["EUV001", "WENDOLY", "JIMENEZ", "TORRES"])
    results = await _parse_search_results([row])
    assert len(results) == 1
    assert results[0] == {
        "euv": "EUV001",
        "nombre": "WENDOLY",
        "apellido_paterno": "JIMENEZ",
        "apellido_materno": "TORRES",
    }


@pytest.mark.asyncio
async def test_parse_search_results_multiple_rows():
    rows = [
        _make_mock_row(["EUV001", "WENDOLY", "JIMENEZ", "TORRES"]),
        _make_mock_row(["EUV002", "MARIA", "LOPEZ", "GARCIA"]),
    ]
    results = await _parse_search_results(rows)
    assert len(results) == 2
    assert results[0]["euv"] == "EUV001"
    assert results[1]["euv"] == "EUV002"


@pytest.mark.asyncio
async def test_parse_search_results_skips_short_rows():
    row = _make_mock_row(["EUV001", "WENDOLY"])
    results = await _parse_search_results([row])
    assert results == []


@pytest.mark.asyncio
async def test_parse_search_results_skips_empty_euv():
    row = _make_mock_row(["", "WENDOLY", "JIMENEZ", "TORRES"])
    results = await _parse_search_results([row])
    assert results == []


@pytest.mark.asyncio
async def test_parse_search_results_skips_no_euv_link():
    row = AsyncMock()
    cells = [_make_mock_cell(""), _make_mock_cell("WENDOLY"), _make_mock_cell("JIMENEZ"), _make_mock_cell("TORRES")]
    row.query_selector_all = AsyncMock(return_value=cells)
    cells[0].query_selector = AsyncMock(return_value=None)
    results = await _parse_search_results([row])
    assert results == []


@pytest.mark.asyncio
async def test_parse_search_results_empty_list():
    results = await _parse_search_results([])
    assert results == []


@pytest.mark.asyncio
async def test_search_by_name_raises_without_params():
    with pytest.raises(ValueError, match="At least one name component"):
        await search_by_name()


@pytest.mark.asyncio
async def test_search_by_name_raises_without_credentials():
    with pytest.raises(RuntimeError, match="Login required"):
        await search_by_name(nombre="TEST", username=None, password=None)


# --- pick_result tests ---

def test_pick_result_empty():
    assert pick_result([]) is None


def test_pick_result_single():
    results = [{"euv": "EUV999", "nombre": "A", "apellido_paterno": "B", "apellido_materno": "C"}]
    assert pick_result(results)["euv"] == "EUV999"


def test_pick_result_prefers_euv050384():
    results = [
        {"euv": "EUV999001", "nombre": "A", "apellido_paterno": "B", "apellido_materno": "C"},
        {"euv": "euv05038412345", "nombre": "D", "apellido_paterno": "E", "apellido_materno": "F"},
    ]
    assert pick_result(results)["euv"] == "euv05038412345"


def test_pick_result_prefers_euv050384_case_insensitive():
    results = [
        {"euv": "EUV050384ABC", "nombre": "A", "apellido_paterno": "B", "apellido_materno": "C"},
        {"euv": "EUV999001", "nombre": "D", "apellido_paterno": "E", "apellido_materno": "F"},
    ]
    assert pick_result(results)["euv"] == "EUV050384ABC"


def test_pick_result_no_prefix_match_returns_first():
    results = [
        {"euv": "EUV111", "nombre": "A", "apellido_paterno": "B", "apellido_materno": "C"},
        {"euv": "EUV222", "nombre": "D", "apellido_paterno": "E", "apellido_materno": "F"},
    ]
    assert pick_result(results)["euv"] == "EUV111"


# --- BANAVIMSearcher class tests ---

@pytest.mark.asyncio
async def test_searcher_search_by_name_raises_without_params():
    searcher = BANAVIMSearcher()
    searcher._page = AsyncMock()
    with pytest.raises(ValueError, match="At least one name component"):
        await searcher.search_by_name()


@pytest.mark.asyncio
async def test_searcher_search_by_name_clears_fields_before_search():
    page = AsyncMock()
    page.expect_response = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(), __aexit__=AsyncMock()))
    page.query_selector_all = AsyncMock(return_value=[])

    searcher = BANAVIMSearcher()
    searcher._page = page

    await searcher.search_by_name(nombre="TEST")

    fill_calls = page.fill.call_args_list
    # First 3 calls are clears (all empty strings)
    assert fill_calls[0] == (("#name", ""),)
    assert fill_calls[1] == (("#primer_apellido", ""),)
    assert fill_calls[2] == (("#segundo_apellido", ""),)
    # Then the value fills
    assert fill_calls[3] == (("#name", "TEST"),)
    assert fill_calls[4] == (("#primer_apellido", ""),)
    assert fill_calls[5] == (("#segundo_apellido", ""),)


@pytest.mark.asyncio
async def test_searcher_close():
    browser = AsyncMock()
    playwright = AsyncMock()
    searcher = BANAVIMSearcher()
    searcher._browser = browser
    searcher._playwright = playwright

    await searcher.close()

    browser.close.assert_awaited_once()
    playwright.stop.assert_awaited_once()
