import asyncio
import json
import os
import sys
import time
from pathlib import Path

import typer
from openpyxl import load_workbook

from config import FORM_REGISTRY
from domain.models import ExecutionMode, FormPayload, LoginCredentials
from domain.db import Victim, init_db
from automation.runner import run_submission
from automation.searcher import search_by_name, search_by_euv, BANAVIMSearcher, pick_result
from automation.extractor import BANAVIMExtractor

app = typer.Typer(
    name="banavim",
    help="Automation tool for BANAVIM form submissions.",
    no_args_is_help=True,
)


@app.command()
def submit(
    form: str = typer.Argument(..., help="Form name from registry (e.g. agregar-servicio)"),
    data: Path = typer.Argument(..., help="Path to JSON file with field values"),
    euv: str = typer.Option(..., "--euv", help="Expediente EUV code (e.g. EUV05038491898012025)"),
    hecho_id: str = typer.Option(..., "--hecho-id", help="Caso de violencia ID (e.g. 1706)"),
    dry_run: bool = typer.Option(False, "--dry-run", "-n", help="Intercept and print POST without submitting"),
):
    """Fill and submit a BANAVIM form from a JSON payload file."""

    if form not in FORM_REGISTRY:
        typer.secho(f"Unknown form '{form}'. Available: {list(FORM_REGISTRY)}", fg=typer.colors.RED)
        raise typer.Exit(1)

    if not data.exists():
        typer.secho(f"Data file not found: {data}", fg=typer.colors.RED)
        raise typer.Exit(1)

    try:
        values = json.loads(data.read_text())
    except json.JSONDecodeError as e:
        typer.secho(f"Invalid JSON in {data}: {e}", fg=typer.colors.RED)
        raise typer.Exit(1)

    mode = ExecutionMode.DRY_RUN if dry_run else ExecutionMode.REAL
    definition = FORM_REGISTRY[form]
    payload = FormPayload(values=values)
    username = os.getenv("USER")
    password = os.getenv("PASSWORD")

    if not username or not password:
        typer.secho(
            "Missing USER/PASSWORD environment variables. Set them before running submit.",
            fg=typer.colors.RED,
        )
        raise typer.Exit(1)

    if dry_run:
        typer.secho("Running in DRY RUN mode — browser will open, POST will be intercepted.", fg=typer.colors.YELLOW)
    else:
        typer.secho("⚠  REAL submission — this action is non-reversible.", fg=typer.colors.RED, bold=True)
        typer.confirm("Continue?", abort=True)

    result = asyncio.run(
        run_submission(
            definition,
            payload,
            mode,
            url_params={"euv": euv, "hecho_id": hecho_id},
            credentials=LoginCredentials(username=username, password=password),
        )
    )

    if not result.success:
        typer.secho(f"\nError: {result.error}", fg=typer.colors.RED)
        raise typer.Exit(1)

    if dry_run:
        typer.secho("\n[DRY RUN] Intercepted POST request:", fg=typer.colors.YELLOW)
        typer.echo(json.dumps(result.intercepted_request, indent=2))
    else:
        typer.secho("\nSubmitted successfully.", fg=typer.colors.GREEN)


@app.command()
def list_forms():
    """List all available forms in the registry."""
    for name, definition in FORM_REGISTRY.items():
        typer.echo(f"  {typer.style(name, fg=typer.colors.CYAN)}  →  {definition.name}")


@app.command()
def lookup(
    nombre: str = typer.Option(None, "--nombre", "-n", help="Nombre (first name)"),
    apellido_paterno: str = typer.Option(None, "--apellido-paterno", "-a", help="Apellido paterno"),
    apellido_materno: str = typer.Option(None, "--apellido-materno", "-m", help="Apellido materno"),
    db_path: str = typer.Option("sqlite:///banavim.db", "--db", help="SQLite database path"),
):
    """Search BANAVIM by name and save the EUV to the local database."""
    if not any([nombre, apellido_paterno, apellido_materno]):
        typer.secho("Provide at least one of: --nombre, --apellido-paterno, --apellido-materno", fg=typer.colors.RED)
        raise typer.Exit(1)

    username = os.getenv("USER")
    password = os.getenv("PASSWORD")
    if not username or not password:
        typer.secho("Missing USER/PASSWORD environment variables.", fg=typer.colors.RED)
        raise typer.Exit(1)

    typer.secho(f"Searching BANAVIM for: nombre={nombre}, paterno={apellido_paterno}, materno={apellido_materno}", fg=typer.colors.CYAN)

    results = asyncio.run(
        search_by_name(
            nombre=nombre,
            apellido_paterno=apellido_paterno,
            apellido_materno=apellido_materno,
            username=username,
            password=password,
        )
    )

    if not results:
        typer.secho("No results found.", fg=typer.colors.YELLOW)
        raise typer.Exit(0)

    typer.secho(f"Found {len(results)} result(s):", fg=typer.colors.GREEN)
    for r in results:
        typer.echo(f"  EUV: {r['euv']}  |  {r['nombre']} {r['apellido_paterno']} {r['apellido_materno']}")

    _, session = init_db(db_path)
    try:
        saved = 0
        for r in results:
            existing = session.query(Victim).filter_by(euv=r["euv"]).first()
            if existing:
                continue
            victim = Victim(
                euv=r["euv"],
                nombre=r["nombre"],
                apellido_paterno=r["apellido_paterno"],
                apellido_materno=r["apellido_materno"],
            )
            session.add(victim)
            saved += 1
        session.commit()
        typer.secho(f"Saved {saved} new record(s) to {db_path}.", fg=typer.colors.GREEN)
    finally:
        session.close()


@app.command()
def batch_search(
    file: Path = typer.Argument(..., help="Path to xlsx file with victim names"),
    sheet: str = typer.Option("NOMBRE UNIDAD", "--sheet", "-s", help="Sheet name to read"),
    db_path: str = typer.Option("sqlite:///banavim.db", "--db", help="SQLite database path"),
):
    """Batch search BANAVIM from an Excel file and fill in EUV column."""
    if not file.exists():
        typer.secho(f"File not found: {file}", fg=typer.colors.RED)
        raise typer.Exit(1)

    username = os.getenv("USER")
    password = os.getenv("PASSWORD")
    if not username or not password:
        typer.secho("Missing USER/PASSWORD environment variables.", fg=typer.colors.RED)
        raise typer.Exit(1)

    wb = load_workbook(str(file))
    if sheet not in wb.sheetnames:
        typer.secho(f"Sheet '{sheet}' not found. Available: {wb.sheetnames}", fg=typer.colors.RED)
        raise typer.Exit(1)
    ws = wb[sheet]

    COL_EUV = 6
    COL_APE_PAT = 7
    COL_APE_MAT = 8
    COL_NOMBRE = 9
    DATA_START_ROW = 4

    total = 0
    skipped = 0
    found = 0
    not_found = 0
    errors = 0

    async def _run():
        nonlocal total, skipped, found, not_found, errors
        searcher = BANAVIMSearcher()
        await searcher.start(username, password)
        try:
            for row_idx in range(DATA_START_ROW, ws.max_row + 1):
                nombre = ws.cell(row=row_idx, column=COL_NOMBRE).value
                ape_pat = ws.cell(row=row_idx, column=COL_APE_PAT).value
                ape_mat = ws.cell(row=row_idx, column=COL_APE_MAT).value
                euv_cell = ws.cell(row=row_idx, column=COL_EUV)

                nombre_str = str(nombre).strip() if nombre else None
                ape_pat_str = str(ape_pat).strip() if ape_pat else None
                ape_mat_str = str(ape_mat).strip() if ape_mat else None

                if not any([nombre_str, ape_pat_str, ape_mat_str]):
                    continue

                total += 1

                if euv_cell.value and str(euv_cell.value).strip():
                    skipped += 1
                    typer.echo(f"  [{total}] {nombre_str} {ape_pat_str} {ape_mat_str} → SKIP (already has EUV)")
                    continue

                label = " ".join(filter(None, [nombre_str, ape_pat_str, ape_mat_str]))
                try:
                    results = await searcher.search_by_name(
                        nombre=nombre_str,
                        apellido_paterno=ape_pat_str,
                        apellido_materno=ape_mat_str,
                    )
                    best = pick_result(results)
                    if best:
                        euv_cell.value = best["euv"]
                        found += 1
                        typer.secho(f"  [{total}] {label} → {best['euv']}", fg=typer.colors.GREEN)
                    else:
                        not_found += 1
                        typer.echo(f"  [{total}] {label} → not found")
                except Exception as e:
                    errors += 1
                    typer.secho(f"  [{total}] {label} → ERROR: {e}", fg=typer.colors.RED)

                time.sleep(2)
        finally:
            await searcher.close()

    typer.secho(f"Starting batch search from {file} (sheet: {sheet})", fg=typer.colors.CYAN)
    asyncio.run(_run())

    wb.save(str(file))
    typer.echo("")
    typer.secho("Batch search complete:", fg=typer.colors.CYAN, bold=True)
    typer.echo(f"  Total processed: {total}")
    typer.echo(f"  Skipped (already had EUV): {skipped}")
    typer.secho(f"  Found: {found}", fg=typer.colors.GREEN)
    typer.echo(f"  Not found: {not_found}")
    if errors:
        typer.secho(f"  Errors: {errors}", fg=typer.colors.RED)


@app.command()
def search_euv(
    prefix: str = typer.Option(..., "--prefix", "-p", help="EUV prefix to search for (e.g. EUV140145)"),
    all_pages: bool = typer.Option(True, "--all-pages / --page-only", "-a", help="Collect results from all pages (default) or only first page"),
    db_path: str = typer.Option("sqlite:///banavim.db", "--db", help="SQLite database path"),
):
    """Search BANAVIM by EUV prefix and save results to the database."""
    username = os.getenv("USER")
    password = os.getenv("PASSWORD")
    if not username or not password:
        typer.secho("Missing USER/PASSWORD environment variables.", fg=typer.colors.RED)
        raise typer.Exit(1)

    typer.secho(f"Searching BANAVIM for EUV prefix: {prefix}", fg=typer.colors.CYAN)

    results = asyncio.run(
        search_by_euv(
            euv_prefix=prefix,
            all_pages=all_pages,
            username=username,
            password=password,
        )
    )

    if not results:
        typer.secho("No results found.", fg=typer.colors.YELLOW)
        raise typer.Exit(0)

    typer.secho(f"Found {len(results)} result(s):", fg=typer.colors.GREEN)
    for r in results:
        typer.echo(f"  EUV: {r['euv']}  |  {r['nombre']} {r['apellido_paterno']} {r['apellido_materno']}  |  CURP: {r.get('curp', '')}")

    _, session = init_db(db_path)
    try:
        saved = 0
        updated = 0
        for r in results:
            existing = session.query(Victim).filter_by(euv=r["euv"]).first()
            if existing:
                for field in ("fecha_nacimiento", "ultimo_hecho", "curp"):
                    val = r.get(field, "")
                    if val and getattr(existing, field, None) != val:
                        setattr(existing, field, val)
                        updated += 1
                continue
            victim = Victim(
                euv=r["euv"],
                nombre=r["nombre"],
                apellido_paterno=r["apellido_paterno"],
                apellido_materno=r["apellido_materno"],
                fecha_nacimiento=r.get("fecha_nacimiento", ""),
                ultimo_hecho=r.get("ultimo_hecho", ""),
                curp=r.get("curp", ""),
            )
            session.add(victim)
            saved += 1
        session.commit()
        typer.secho(f"Saved {saved} new record(s), updated {updated} existing record(s) in {db_path}.", fg=typer.colors.GREEN)
    finally:
        session.close()


@app.command()
def extract(
    euv: str = typer.Option(..., "--euv", help="EUV identifier (e.g. EUV05038491898012025)"),
    snapshot: Path = typer.Option(None, "--snapshot", "-s", help="Save page HTML to this path for debugging"),
):
    """Extract all information for a single usuaria from BANAVIM."""
    username = os.getenv("USER")
    password = os.getenv("PASSWORD")
    if not username or not password:
        typer.secho("Missing USER/PASSWORD environment variables.", fg=typer.colors.RED)
        raise typer.Exit(1)

    typer.secho(f"Extracting data for EUV: {euv}", fg=typer.colors.CYAN)

    async def _run():
        extractor = BANAVIMExtractor()
        await extractor.start(username, password)
        try:
            snap = str(snapshot) if snapshot else None
            data = await extractor.extract(euv, snapshot_path=snap)
            return data
        finally:
            await extractor.close()

    try:
        data = asyncio.run(_run())
    except Exception as e:
        typer.secho(f"Error: {e}", fg=typer.colors.RED)
        raise typer.Exit(1)

    typer.echo(json.dumps(data, indent=2, ensure_ascii=False))

    if snapshot:
        typer.secho(f"\nPage snapshot saved to: {snapshot}", fg=typer.colors.GREEN)


if __name__ == "__main__":
    app()
