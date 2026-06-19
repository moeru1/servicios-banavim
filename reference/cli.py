"""
BANAVIM CLI Interface using Typer

This CLI provides a command-line interface for interacting with the BANAVIM system
(National Bank of Data and Information on Cases of Violence against Women).
"""
import os
import sys
import time
import random
import csv
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple, Annotated
from enum import Enum
from datetime import datetime

import typer
from rich.console import Console
from rich.table import Table
from rich import print as rich_print

from banavim import BANAVIMSearcher
from banavim_extractor import BANAVIMExtractor, ServiceData
from banavim_models import init_db, Victim, ViolenceCase, Service, Aggressor
from sqlalchemy import text


class SearchType(str, Enum):
    """Supported search types for BANAVIM"""
    EUV = "euv"
    NAME = "name"
    CURP = "curp"


# Create the Typer app with a rich help display
app = typer.Typer(
    help="BANAVIM - Command line interface for the National Bank of Data and Information on Cases of Violence against Women",
    rich_markup_mode="rich",
)

# Create consoles for output
console = Console()
error_console = Console(stderr=True)


# Shared command options
class CommonOptions:
    """Class to hold common command options"""
    def __init__(
        self,
        db_path: str = "sqlite:///banavim.db",
        output: str = "banavim_data.csv",
        no_db: bool = False,
        no_csv: bool = False,
        headless: bool = False,
    ):
        self.db_path = db_path
        self.output = output
        self.no_db = no_db
        self.no_csv = no_csv
        self.headless = headless

    def __repr__(self) -> str:
        return f"CommonOptions(db_path={self.db_path}, output={self.output}, no_db={self.no_db}, no_csv={self.no_csv}, headless={self.headless})"


def parse_common_options(
    db_path: str = typer.Option(
        "sqlite:///banavim.db",
        "--db",
        "-d",
        help="Database connection string"
    ),
    output: str = typer.Option(
        "banavim_data.csv",
        "--output",
        "-o",
        help="Output CSV file"
    ),
    no_db: bool = typer.Option(
        False,
        "--no-db",
        help="Do not save to database"
    ),
    no_csv: bool = typer.Option(
        False,
        "--no-csv",
        help="Do not save to CSV"
    ),
    headless: bool = typer.Option(
        False,
        "--headless",
        help="Run in headless mode (no browser UI)"
    ),
) -> CommonOptions:
    """Parse common options into a CommonOptions object"""
    return CommonOptions(
        db_path=db_path,
        output=output,
        no_db=no_db,
        no_csv=no_csv,
        headless=headless
    )


@app.command()
def search(
    # Search parameters (at least one required)
    euv: str = typer.Option(
        None,
        "--euv",
        "-e",
        help="EUV identifier to search for"
    ),
    name: str = typer.Option(
        None,
        "--name",
        "-n",
        help="First name to search for"
    ),
    first_surname: str = typer.Option(
        None,
        "--first-surname",
        "-f",
        help="First surname to search for"
    ),
    second_surname: str = typer.Option(
        None,
        "--second-surname",
        "-s",
        help="Second surname to search for"
    ),
    curp: str = typer.Option(
        None,
        "--curp",
        "-c",
        help="CURP to search for"
    ),
    # Other options
    max_pages: int = typer.Option(
        1,
        "--max-pages",
        "-p",
        help="Maximum number of pages to retrieve (0 means all pages)"
    ),
    save_all: bool = typer.Option(
        False,
        "--save-all",
        "-s",
        help="Save all results from pagination to a CSV file"
    ),    
    details: bool = typer.Option(
        False, 
        "--details", 
        "-D", 
        help="Display detailed information for the first search result"
    ),
    extract_all_detail: bool = typer.Option(
        False, 
        "--extract-all-detail", 
        "-E", 
        help="Extract detailed information for all search results and save to database/CSV"
    ),
    # Common options
    common: Annotated[CommonOptions, typer.Option(parser=parse_common_options)] = None,
):
    """
    Search for victims in the BANAVIM system.
    """
    # Ensure at least one search parameter is provided
    if not any([euv, name, first_surname, second_surname, curp]):
        error_console.print("[bold red]Error:[/] At least one search parameter must be provided")
        raise typer.Exit(code=1)
    
    # Initialize searcher
    common = common or CommonOptions()
    searcher = BANAVIMSearcher(headless=common.headless)
    
    try:
        with console.status("[bold green]Starting browser...[/]"):
            searcher.start()
        
        # Login to the system
        with console.status("[bold green]Logging in to BANAVIM...[/]"):
            if not searcher.login():
                error_console.print("[bold red]Error:[/] Failed to log in. Please check your credentials.")
                raise typer.Exit(code=1)
        
        # Navigate to search page
        with console.status("[bold green]Navigating to search page...[/]"):
            searcher.navigate_to_search_page()
        
        # Determine which search method to use based on provided arguments
        search_success = False
        
        with console.status("[bold green]Searching...[/]"):
            # Show a message if searching all pages
            if max_pages == 0:
                console.print("[bold blue]Searching all available pages...[/]")
                
            # Search using the provided parameters and max_pages value
            if euv:
                search_success = searcher.search_by_euv(euv, max_pages=max_pages)
            elif curp:
                search_success = searcher.search_by_curp(curp, max_pages=max_pages)
            elif any([name, first_surname, second_surname]):
                search_success = searcher.search_by_name(
                    nombre=name,
                    primer_apellido=first_surname,
                    segundo_apellido=second_surname,
                    max_pages=max_pages
                )
        
        if not search_success:
            error_console.print("[bold red]Error:[/] Search failed or no results found")
            raise typer.Exit(code=1)
        
        # Extract search results from the page
        page = searcher.page
        
        # Extract search results from the current page and collect results from all pages
        all_results = []
        with console.status("[bold green]Extracting search results...[/]") as status:
            # Use the improved get_all_search_results method to collect results from all pages
            if save_all:
                # Set the appropriate max_pages value
                pages_to_collect = max_pages
                console.print(f"[blue]Collecting data from up to {pages_to_collect if pages_to_collect > 0 else 'all available'} pages...[/]")
                # Create a callback function to print status messages to the rich console
                def status_callback(message):
                    console.print(f"[green]{message}[/]")
                    
                all_results = searcher.get_all_search_results(max_pages=pages_to_collect, status_callback=status_callback)
            else:
                # If not saving all, just get current page results with the same callback
                def status_callback(message):
                    console.print(f"[green]{message}[/]")
                    
                all_results = searcher.get_all_search_results(max_pages=1, status_callback=status_callback)
            
            if not all_results:
                console.print("[yellow]No search results found[/]")
                return

        # Display results in a table (showing only the first 15 results to keep display manageable)
        table = Table(show_header=True, header_style="bold")
        table.add_column("#", style="dim", width=4)
        table.add_column("EUV", style="cyan")
        table.add_column("Name")
        table.add_column("First Surname")
        table.add_column("Second Surname")
        table.add_column("Birth Date", width=12)
        table.add_column("CURP", width=18)
        
        display_results = all_results[:15]  # Show only first 15 for display clarity
        
        for i, result in enumerate(display_results, 1):
            table.add_row(
                str(i),
                result.get('euv', ''),
                result.get('name', ''),
                result.get('primer_apellido', ''),
                result.get('segundo_apellido', ''),
                result.get('birth_date', ''),
                result.get('curp', '')
            )
        
        console.print(f"[green]Found a total of {len(all_results)} results across all processed pages[/]")
        if len(all_results) > 15:
            console.print("[yellow]Displaying only the first 15 results for readability[/]")
        console.print(table)
        
        # Save all results to CSV if requested
        if save_all: 
            # Use the common output path or a default
            output_file = common.output if common else "banavim_search_results.csv"
            
            with console.status(f"[bold green]Saving {len(all_results)} results to {output_file}...[/]"): 
                # Save all collected results to CSV
                with open(output_file, 'w', newline='', encoding='utf-8') as csvfile:
                    fieldnames = [
                        "euv", "name", "primer_apellido", "segundo_apellido", 
                        "birth_date", "curp"
                    ]
                    writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                    writer.writeheader()
                    
                    for result in all_results:
                        writer.writerow({
                            "euv": result.get('euv', ''),
                            "name": result.get('name', ''),
                            "primer_apellido": result.get('primer_apellido', ''),
                            "segundo_apellido": result.get('segundo_apellido', ''),
                            "birth_date": result.get('birth_date', ''),
                            "curp": result.get('curp', '')
                        })
                
                console.print(f"[green]✓ Saved {len(all_results)} results to {output_file}[/]")
        
        # Display detailed information if requested
        if details and all_results:
            # Click on the first result to see details
            # First we need to ensure we're back on page 1 if we were paginating
            try:
                # Find page 1 button if we're not already there
                active_elements = page.query_selector_all("li.page-item.active")
                current_page = 1
                
                for active_element in active_elements:
                    try:
                        button = active_element.query_selector("button.page-link")
                        if button:
                            current_page_text = button.inner_text().strip()
                            if current_page_text.isdigit():
                                current_page = int(current_page_text)
                                break
                    except Exception:
                        pass
                
                # Navigate back to page 1 if needed
                if current_page > 1:
                    first_page_button = page.query_selector("li.page-item:not(.disabled) > button.page-link:text-is('1')")
                    if first_page_button:
                        with page.expect_response(
                            lambda response: (
                                "/livewire/update" in response.url and 
                                response.request.method == "POST"
                            ),
                            timeout=20000
                        ):
                            first_page_button.click(force=True, delay=100)
                        
                        page.wait_for_timeout(1500)
                        console.print("[yellow]Navigated back to page 1 to view details[/]")
            except Exception as e:
                console.print(f"[yellow]Warning when preparing to view details: {e}[/]")
            
            with console.status("[bold green]Getting details for first result...[/]"):
                # Now try to click on the first result
                if searcher.click_first_result():
                    # Create an extractor to get the details
                    extractor = BANAVIMExtractor(searcher=searcher)
                    
                    # Extract victim information
                    victim_info = extractor.extract_victim_info()
                    
                    # Extract services
                    services = extractor.extract_victim_services()
                    
                    # Extract aggressors
                    aggressors = extractor.extract_aggressor_info()
                    
                    # Display the details
                    _display_victim_details({
                        'victim_info': victim_info,
                        'services': services,
                        'aggressors': aggressors
                    })
                else:
                    console.print("[yellow]Could not retrieve detailed information[/]")
        
        # Extract detailed information for all results if requested
        if extract_all_detail and all_results:
            # Initialize database connection if we need to save
            db_initialized = False
            if not common.no_db:
                try:
                    from banavim_models import init_db
                    engine, session = init_db(common.db_path)
                    db_initialized = True
                except Exception as e:
                    error_console.print(f"[bold red]Error initializing database:[/] {e}")
                    error_console.print("[yellow]Will continue without saving to database[/]")
                    
            # Create an extractor reusing the existing searcher
            extractor = BANAVIMExtractor(searcher=searcher, db_path=common.db_path)
            
            # Make sure the extractor's database session is initialized
            if not common.no_db:
                try:
                    # Manually start the extractor to initialize the DB session
                    # but don't restart the browser since we're reusing the searcher
                    extractor.engine, extractor.session = engine, session
                    extractor.logged_in = True  # Inherit login state from searcher
                except Exception as e:
                    error_console.print(f"[bold red]Error initializing extractor database session:[/] {e}")
                    db_initialized = False
            
            # Statistics for extraction results
            total_results = len(all_results)
            successful_extractions = 0
            failed_extractions = 0
            
            console.print(f"\n[bold green]Starting detailed extraction for {total_results} results...[/]")
            
            # Create a CSV file for extracted data if requested
            csv_file = None
            if not common.no_csv:
                import csv
                csv_file = open(common.output, 'w', newline='', encoding='utf-8')
                fieldnames = ["euv", "victim_name", "subservice", "date", "time", "type", "case_id", "detail_url"]
                csv_writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
                csv_writer.writeheader()
                console.print(f"[green]Created output CSV file: {common.output}[/]")
            
            # Process each result
            for i, result in enumerate(all_results, 1):
                euv = result.get('euv', '')
                detail_url = result.get('detail_url', '')
                name = f"{result.get('name', '')} {result.get('primer_apellido', '')} {result.get('segundo_apellido', '')}".strip()
                
                with console.status(f"[bold green][{i}/{total_results}] Processing {euv} - {name}...[/]"):
                    try:
                        # Navigate to the detail page
                        if detail_url:
                            searcher.page.goto(detail_url)
                        else:
                            # If no detail URL, navigate back to search and click on the result
                            searcher.navigate_to_search_page()
                            if euv:
                                searcher.search_by_euv(euv, max_pages=1)
                            else:
                                # Try searching by name
                                searcher.search_by_name(
                                    nombre=result.get('name', ''),
                                    primer_apellido=result.get('primer_apellido', ''),
                                    segundo_apellido=result.get('segundo_apellido', ''),
                                    max_pages=1
                                )
                            searcher.click_first_result()
                        
                        # Extract the data
                        victim_info = extractor.extract_victim_info()
                        services = extractor.extract_victim_services()
                        aggressors = extractor.extract_aggressor_info()
                        
                        # Create a data package
                        data_package = {
                            'victim_info': victim_info,
                            'services': services,
                            'aggressors': aggressors
                        }
                        
                        # Save to database if requested
                        if not common.no_db and db_initialized:
                            success, message = extractor.save_to_db(data_package)
                            if success:
                                console.print(f"  [green]✓ Database: {message}[/]")
                            else:
                                console.print(f"  [red]✗ Database: {message}[/]")
                        
                        # Save to CSV if requested
                        if not common.no_csv and csv_file:
                            # Write service data for this victim
                            for service in services:
                                if isinstance(service, dict):
                                    csv_writer.writerow({
                                        "euv": victim_info.get("euv", ""),
                                        "victim_name": victim_info.get("name", ""),
                                        "subservice": service.get('subservice', ''),
                                        "date": service.get('date', ''),
                                        "time": service.get('time', ''),
                                        "type": service.get('service_type', ''),
                                        "case_id": service.get('case_id_str', ''),
                                        "detail_url": service.get('detail_url', '')
                                    })
                                else:  # ServiceData object
                                    csv_writer.writerow({
                                        "euv": victim_info.get("euv", ""),
                                        "victim_name": victim_info.get("name", ""),
                                        "subservice": service.subservice,
                                        "date": service.date or '',
                                        "time": service.time or '',
                                        "type": service.service_type,
                                        "case_id": service.case_id_str,
                                        "detail_url": service.detail_url or ''
                                    })
                                    
                            console.print(f"  [green]✓ CSV: Added {len(services)} services[/]")
                            
                        successful_extractions += 1
                    except Exception as e:
                        console.print(f"  [red]✗ Error extracting data for {euv}: {e}[/]")
                        failed_extractions += 1
                        
                    # Add a small delay between requests to avoid overwhelming the server
                    if i < total_results:  # Don't delay after the last item
                        import random
                        delay = random.uniform(1.0, 3.0)  # Random delay between 1-3 seconds
                        time.sleep(delay)
            
            # Close the CSV file if opened
            if csv_file:
                csv_file.close()
                console.print(f"[green]✓ CSV file {common.output} completed[/]")
            
            # Print summary statistics
            console.print("\n[bold green]Extract All Details Summary:[/]")
            console.print(f"Total results processed: [cyan]{total_results}[/]")
            console.print(f"Successful extractions: [green]{successful_extractions}[/]")
            console.print(f"Failed extractions: [yellow]{failed_extractions}[/]")
        
    except Exception as e:
        error_console.print(f"[bold red]Error:[/] {e}")
        import traceback
        error_console.print(traceback.format_exc())
        raise typer.Exit(code=1)
    
    finally:
        # Close the browser
        searcher.close()


@app.command()
def extract(
    # Search parameters (at least one required)
    euv: str = typer.Option(
        None,
        "--euv",
        "-e",
        help="EUV identifier to search for"
    ),
    name: str = typer.Option(
        None,
        "--name",
        "-n",
        help="First name to search for"
    ),
    first_surname: str = typer.Option(
        None,
        "--first-surname",
        "-f",
        help="First surname to search for"
    ),
    second_surname: str = typer.Option(
        None,
        "--second-surname",
        "-s",
        help="Second surname to search for"
    ),
    curp: str = typer.Option(
        None,
        "--curp",
        "-c",
        help="CURP to search for"
    ),
    # Common options
    common: Annotated[CommonOptions, typer.Option(parser=parse_common_options)] = None,
):
    """
    Extract data for a single victim from BANAVIM.
    """
    # Ensure at least one search parameter is provided
    if not any([euv, name, first_surname, second_surname, curp]):
        error_console.print("[bold red]Error:[/] At least one search parameter must be provided")
        raise typer.Exit(code=1)
    
    # Initialize the extractor
    common = common or CommonOptions()
    extractor = BANAVIMExtractor(headless=common.headless, db_path=common.db_path)
    
    try:
        with console.status("[bold green]Initializing extractor...[/]"):
            extractor.start()
        
        # Determine which search method to use based on provided arguments
        data = None
        
        with console.status("[bold green]Searching and extracting data...[/]"):
            if euv:
                data = extractor.search_and_extract('search_by_euv', euv=euv)
            elif curp:
                data = extractor.search_and_extract('search_by_curp', curp=curp)
            elif any([name, first_surname, second_surname]):
                data = extractor.search_and_extract(
                    'search_by_name',
                    nombre=name,
                    primer_apellido=first_surname,
                    segundo_apellido=second_surname
                )
        
        # Save data to database if requested
        if not common.no_db:
            with console.status("[bold green]Saving to database...[/]"):
                success, message = extractor.save_to_db(data)
                
            if success:
                console.print(f"[green]✓ {message}[/]")
            else:
                error_console.print(f"[red]✗ {message}[/]")
        
        # Save data to CSV if requested
        if not common.no_csv:
            with console.status(f"[bold green]Saving to CSV ({common.output})...[/]"):
                extractor.save_to_csv(data, common.output)
                
            console.print(f"[green]✓ Data saved to CSV: {common.output}[/]")
        
        # Print summary
        victim_name = data["victim_info"].get("name", "Unknown")
        services_count = len(data["services"])
        aggressors_count = len(data["aggressors"])
        
        console.print("\
[bold green]Summary:[/]")
        console.print(f"Extracted data for victim: [cyan]{victim_name}[/]")
        console.print(f"Total services: [cyan]{services_count}[/]")
        console.print(f"Total aggressors: [cyan]{aggressors_count}[/]")
        
        # Display the details
        _display_victim_details(data)
        
    except Exception as e:
        error_console.print(f"[bold red]Error:[/] {e}")
        import traceback
        error_console.print(traceback.format_exc())
        raise typer.Exit(code=1)
    
    finally:
        # Close the extractor
        extractor.close()


def _display_victim_details(details_data: Dict[str, Any]) -> None:
    """Display detailed victim information."""
    # Victim information
    console.print("\
[bold green]Victim Information:[/]")
    victim_info = details_data.get('victim_info', {})
    
    info_table = Table(show_header=True, header_style="bold")
    info_table.add_column("Field", style="cyan")
    info_table.add_column("Value")
    
    for key, value in victim_info.items():
        info_table.add_row(key, str(value) if value else "")
    
    console.print(info_table)
    
    # Services
    services = details_data.get('services', [])
    console.print(f"\
[bold green]Services ({len(services)}):[/]")
    
    if services:
        services_table = Table(show_header=True, header_style="bold")
        services_table.add_column("Subservice", style="cyan")
        services_table.add_column("Date")
        services_table.add_column("Time")
        services_table.add_column("Type")
        services_table.add_column("Case ID")
        
        for service in services:
            # Handle both dict and ServiceData objects
            if isinstance(service, dict):
                services_table.add_row(
                    service.get('subservice', ''),
                    service.get('date', ''),
                    service.get('time', ''),
                    service.get('service_type', ''),
                    service.get('case_id', '')
                )
            else:  # ServiceData object
                services_table.add_row(
                    service.subservice,
                    service.date or '',
                    service.time or '',
                    service.service_type,
                    service.case_id_str
                )
        
        console.print(services_table)
    
    # Aggressors
    aggressors = details_data.get('aggressors', [])
    console.print(f"\
[bold green]Aggressors ({len(aggressors)}):[/]")
    
    if aggressors:
        aggressors_table = Table(show_header=True, header_style="bold")
        aggressors_table.add_column("Name", style="cyan")
        aggressors_table.add_column("Age")
        aggressors_table.add_column("Relationship")
        aggressors_table.add_column("Case ID")
        
        for aggressor in aggressors:
            aggressors_table.add_row(
                aggressor.get('name', ''),
                str(aggressor.get('age', '')),
                aggressor.get('relationship', ''),
                aggressor.get('case_id', '')
            )
        
        console.print(aggressors_table)


@app.command()
def batch_extract(
    input_file: Path = typer.Argument(
        ...,
        help="File containing list of EUVs (one per line or CSV)"
    ),
    common: Annotated[CommonOptions, typer.Option(parser=parse_common_options)] = None,
    min_delay: float = typer.Option(
        1.0,
        "--min-delay",
        "-m",
        help="Minimum delay between requests in seconds"
    ),
    max_delay: float = typer.Option(
        3.0,
        "--max-delay",
        "-M",
        help="Maximum delay between requests in seconds"
    )
):
    """
    Extract data for multiple EUVs from a file.
    """
    # Check that the input file exists
    if not input_file.exists():
        error_console.print(f"[bold red]Error:[/] Input file '{input_file}' does not exist")
        raise typer.Exit(code=1)
    
    # Load the list of EUVs
    euv_list = _load_euv_list(input_file)
    
    if not euv_list:
        error_console.print("[yellow]No valid EUVs found in the input file[/]")
        raise typer.Exit(code=1)
    
    console.print(f"[green]Loaded {len(euv_list)} EUVs from {input_file}[/]")
    
    # Initialize the database
    common = common or CommonOptions()
    try:
        with console.status("[bold green]Initializing database...[/]"):
            engine, session = init_db(common.db_path)
    except Exception as e:
        error_console.print(f"[bold red]Error initializing database:[/] {e}")
        raise typer.Exit(code=1)
    
    # Initialize the extractor
    extractor = BANAVIMExtractor(headless=common.headless, db_path=common.db_path)
    
    try:
        # Start the extractor
        with console.status("[bold green]Initializing extractor...[/]"):
            extractor.start()
        
        total = len(euv_list)
        successful = 0
        failed = 0
        
        console.print(f"[bold green]Starting batch extraction of {total} EUVs...[/]")
        
        for i, euv in enumerate(euv_list, 1):
            try:
                console.print(f"[{i}/{total}] Processing EUV: [cyan]{euv}[/]")
                
                # Search and extract data for the current EUV
                with console.status(f"[bold green]Extracting data for {euv}...[/]"):
                    data = extractor.search_and_extract('search_by_euv', euv=euv)
                
                # Save to database
                with console.status(f"[bold green]Saving data for {euv} to database...[/]"):
                    success, message = extractor.save_to_db(data)
                
                if success:
                    console.print(f"  [green]✓ Success: {message}[/]")
                    successful += 1
                else:
                    error_console.print(f"  [red]✗ Failed to save to database: {message}[/]")
                    failed += 1
                
                # Random delay to avoid overloading the server
                if i < total:
                    delay = random.uniform(min_delay, max_delay)
                    with console.status(f"[bold green]Waiting {delay:.1f} seconds before next request...[/]"):
                        time.sleep(delay)
                
            except Exception as e:
                error_console.print(f"  [red]✗ Error processing EUV {euv}: {e}[/]")
                failed += 1
                
                # If we had a session error, create a new session
                try:
                    # Restart the browser session for the extractor
                    extractor.close()
                    extractor.start()
                except Exception as session_error:
                    error_console.print(f"  [red]Error creating new session: {session_error}[/]")
        
        console.print("\
[bold green]Batch extraction completed![/]")
        console.print(f"Total EUVs: [cyan]{total}[/]")
        console.print(f"Successful: [green]{successful}[/]")
        console.print(f"Failed: [yellow]{failed}[/]")
        
    except Exception as e:
        error_console.print(f"[bold red]An error occurred during batch extraction:[/] {e}")
        import traceback
        error_console.print(traceback.format_exc())
        raise typer.Exit(code=1)
    
    finally:
        # Close the extractor and database connection
        extractor.close()


def _load_euv_list(input_file: Path) -> List[str]:
    """Load a list of EUVs from a file."""
    euv_list = []
    
    with open(input_file, 'r', encoding='utf-8') as f:
        if str(input_file).endswith('.csv'):
            reader = csv.reader(f)
            for row in reader:
                if row and row[0]:
                    euv = row[0].strip()
                    if euv.startswith('EUV'):
                        euv_list.append(euv)
        else:
            # Assume it's a plain text file with one EUV per line
            for line in f:
                euv = line.strip()
                if euv.startswith('EUV'):
                    euv_list.append(euv)
    
    return euv_list


@app.command()
def setup_db(
    common: Annotated[CommonOptions, typer.Option(parser=parse_common_options)] = None,
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Force recreation of database tables (WARNING: This will delete all data!)"
    )
):
    """
    Set up or recreate the database schema.
    """
    try:
        common = common or CommonOptions()
        if force:
            confirmation = typer.confirm(
                "WARNING: This will delete all existing data in the database. Continue?",
                abort=True
            )
        
        with console.status(f"[bold green]Setting up database at {common.db_path}...[/]"):
            # Drop tables if force flag is set
            if force:
                from sqlalchemy import create_engine
                engine = create_engine(common.db_path, echo=False)
                
                from banavim_models import Base
                Base.metadata.drop_all(engine)
                console.print("[yellow]Dropped all existing tables[/]")
            
            # Create tables
            engine, session = init_db(common.db_path)
        
        console.print("[green]✓ Database setup complete[/]")
        
    except Exception as e:
        error_console.print(f"[bold red]Error setting up database:[/] {e}")
        import traceback
        error_console.print(traceback.format_exc())
        raise typer.Exit(code=1)


@app.command()
def export_victims(
    output_file: Path = typer.Argument(
        ...,
        help="Output CSV file"
    ),
    common: Annotated[CommonOptions, typer.Option(parser=parse_common_options)] = None,
):
    """
    Export victims from the database to a CSV file.
    """
    try:
        # Connect to the database
        common = common or CommonOptions()
        with console.status("[bold green]Connecting to database...[/]"):
            engine, session = init_db(common.db_path)
        
        # Query all victims
        with console.status("[bold green]Querying victims from database...[/]"):
            victims = session.query(Victim).all()
        
        if not victims:
            console.print("[yellow]No victims found in the database[/]")
            return
        
        # Write to CSV
        with console.status(f"[bold green]Exporting {len(victims)} victims to {output_file}...[/]"):
            with open(output_file, 'w', newline='', encoding='utf-8') as csvfile:
                fieldnames = ["id", "euv", "name", "curp", "sex", "nationality", "entity", "birth_date"]
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                
                for victim in victims:
                    writer.writerow({
                        "id": victim.id,
                        "euv": victim.euv,
                        "name": victim.name,
                        "curp": victim.curp,
                        "sex": victim.sex,
                        "nationality": victim.nationality,
                        "entity": victim.entity,
                        "birth_date": victim.birth_date.isoformat() if victim.birth_date else ""
                    })
        
        console.print(f"[green]✓ Exported {len(victims)} victims to {output_file}[/]")
        
    except Exception as e:
        error_console.print(f"[bold red]Error exporting victims:[/] {e}")
        import traceback
        error_console.print(traceback.format_exc())
        raise typer.Exit(code=1)


@app.command()
def export_services(
    output_file: Path = typer.Argument(
        ...,
        help="Output CSV file"
    ),
    common: Annotated[CommonOptions, typer.Option(parser=parse_common_options)] = None,
):
    """
    Export services from the database to a CSV file.
    """
    try:
        # Connect to the database
        common = common or CommonOptions()
        with console.status("[bold green]Connecting to database...[/]"):
            engine, session = init_db(common.db_path)
        
        # Query all services with case and victim information
        with console.status("[bold green]Querying services from database...[/]"):
            # Use a join to get case and victim information
            services_query = (
                session.query(
                    Service, 
                    ViolenceCase.case_id, 
                    Victim.euv,
                    Victim.name
                )
                .join(ViolenceCase, Service.case_id == ViolenceCase.id)
                .join(Victim, ViolenceCase.victim_id == Victim.id)
            )
            
            results = services_query.all()
        
        if not results:
            console.print("[yellow]No services found in the database[/]")
            return
        
        # Write to CSV
        with console.status(f"[bold green]Exporting {len(results)} services to {output_file}...[/]"):
            with open(output_file, 'w', newline='', encoding='utf-8') as csvfile:
                fieldnames = [
                    "service_id", "euv", "victim_name", "case_id", 
                    "subservice", "date", "time", "service_type", "detail_url"
                ]
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                
                for service, case_id, euv, victim_name in results:
                    writer.writerow({
                        "service_id": service.id,
                        "euv": euv,
                        "victim_name": victim_name,
                        "case_id": case_id,
                        "subservice": service.subservice,
                        "date": service.date.isoformat() if service.date else "",
                        "time": service.time.isoformat() if service.time else "",
                        "service_type": service.service_type,
                        "detail_url": service.detail_url or ""
                    })
        
        console.print(f"[green]✓ Exported {len(results)} services to {output_file}[/]")
        
    except Exception as e:
        error_console.print(f"[bold red]Error exporting services:[/] {e}")
        import traceback
        error_console.print(traceback.format_exc())
        raise typer.Exit(code=1)


@app.command()
def export_aggressors(
    output_file: Path = typer.Argument(
        ...,
        help="Output CSV file"
    ),
    common: Annotated[CommonOptions, typer.Option(parser=parse_common_options)] = None,
):
    """
    Export aggressors from the database to a CSV file.
    """
    try:
        # Connect to the database
        common = common or CommonOptions()
        with console.status("[bold green]Connecting to database...[/]"):
            engine, session = init_db(common.db_path)
        
        # Query all aggressors with case and victim information
        with console.status("[bold green]Querying aggressors from database...[/]"):
            # Use a join to get case and victim information
            aggressors_query = (
                session.query(
                    Aggressor, 
                    ViolenceCase.case_id, 
                    Victim.euv,
                    Victim.name
                )
                .join(ViolenceCase, Aggressor.case_id == ViolenceCase.id)
                .join(Victim, ViolenceCase.victim_id == Victim.id)
            )
            
            results = aggressors_query.all()
        
        if not results:
            console.print("[yellow]No aggressors found in the database[/]")
            return
        
        # Write to CSV
        with console.status(f"[bold green]Exporting {len(results)} aggressors to {output_file}...[/]"):
            with open(output_file, 'w', newline='', encoding='utf-8') as csvfile:
                fieldnames = [
                    "aggressor_id", "euv", "victim_name", "case_id", 
                    "name", "age", "relationship", "detail_url"
                ]
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                
                for aggressor, case_id, euv, victim_name in results:
                    writer.writerow({
                        "aggressor_id": aggressor.id,
                        "euv": euv,
                        "victim_name": victim_name,
                        "case_id": case_id,
                        "name": aggressor.name,
                        "age": aggressor.age if aggressor.age else "",
                        "relationship": aggressor.relationship_,
                        "detail_url": aggressor.detail_url or ""
                    })
        
        console.print(f"[green]✓ Exported {len(results)} aggressors to {output_file}[/]")
        
    except Exception as e:
        error_console.print(f"[bold red]Error exporting aggressors:[/] {e}")
        import traceback
        error_console.print(traceback.format_exc())
        raise typer.Exit(code=1)


@app.command()
def analyze(
    common: Annotated[CommonOptions, typer.Option(parser=parse_common_options)] = None,
):
    """
    Analyze victim data in the database and display statistics.
    """
    try:
        # Connect to the database
        common = common or CommonOptions()
        with console.status("[bold green]Connecting to database...[/]"):
            engine, session = init_db(common.db_path)
        
        # Get total counts
        with console.status("[bold green]Analyzing database...[/]"):
            victim_count = session.query(Victim).count()
            case_count = session.query(ViolenceCase).count()
            service_count = session.query(Service).count()
            aggressor_count = session.query(Aggressor).count()
        
        # Display basic statistics
        console.print("\n[bold green]Database Statistics:[/]")
        
        # Create a summary table
        summary_table = Table(show_header=True, header_style="bold")
        summary_table.add_column("Entity", style="cyan")
        summary_table.add_column("Count")
        
        summary_table.add_row("Victims", str(victim_count))
        summary_table.add_row("Violence Cases", str(case_count))
        summary_table.add_row("Services", str(service_count))
        summary_table.add_row("Aggressors", str(aggressor_count))
        
        console.print(summary_table)
        
        # If we have victims, display more detailed statistics
        if victim_count > 0:
            # Get statistics by nationality
            nationalities = session.query(
                Victim.nationality, 
                Victim.sex,
                Victim.entity,
                )
            
            # Group victims by nationality
            nationality_counts = {}
            sex_counts = {}
            entity_counts = {}
            
            for nationality, sex, entity in nationalities:
                # Count nationalities
                if nationality:
                    nationality_counts[nationality] = nationality_counts.get(nationality, 0) + 1
                
                # Count sexes
                if sex:
                    sex_counts[sex] = sex_counts.get(sex, 0) + 1
                    
                # Count entities (states)
                if entity:
                    entity_counts[entity] = entity_counts.get(entity, 0) + 1
            
            # Display nationality statistics
            if nationality_counts:
                console.print("\n[bold green]Victims by Nationality:[/]")
                nat_table = Table(show_header=True, header_style="bold")
                nat_table.add_column("Nationality", style="cyan")
                nat_table.add_column("Count")
                nat_table.add_column("Percentage")
                
                for nationality, count in sorted(nationality_counts.items(), key=lambda x: x[1], reverse=True):
                    percentage = (count / victim_count) * 100
                    nat_table.add_row(
                        nationality,
                        str(count),
                        f"{percentage:.1f}%"
                    )
                
                console.print(nat_table)
            
            # Display sex statistics
            if sex_counts:
                console.print("\n[bold green]Victims by Sex:[/]")
                sex_table = Table(show_header=True, header_style="bold")
                sex_table.add_column("Sex", style="cyan")
                sex_table.add_column("Count")
                sex_table.add_column("Percentage")
                
                for sex, count in sorted(sex_counts.items(), key=lambda x: x[1], reverse=True):
                    percentage = (count / victim_count) * 100
                    sex_table.add_row(
                        sex,
                        str(count),
                        f"{percentage:.1f}%"
                    )
                
                console.print(sex_table)
            
            # Display entity statistics (top 10)
            if entity_counts:
                console.print("\n[bold green]Top 10 Entities (States):[/]")
                entity_table = Table(show_header=True, header_style="bold")
                entity_table.add_column("Entity", style="cyan")
                entity_table.add_column("Count")
                entity_table.add_column("Percentage")
                
                # Sort by count and take top 10
                top_entities = sorted(entity_counts.items(), key=lambda x: x[1], reverse=True)[:10]
                
                for entity, count in top_entities:
                    percentage = (count / victim_count) * 100
                    entity_table.add_row(
                        entity,
                        str(count),
                        f"{percentage:.1f}%"
                    )
                
                console.print(entity_table)
            
        else:
            console.print("[yellow]No victims found in the database for detailed analysis[/]")
    
    except Exception as e:
        error_console.print(f"[bold red]Error analyzing database:[/] {e}")
        import traceback
        error_console.print(traceback.format_exc())
        raise typer.Exit(code=1)


@app.command()
def check_environment():
    """
    Check if the environment is set up correctly for BANAVIM extraction.
    """
    # Create a table for the checks
    checks_table = Table(title="Environment Checks")
    checks_table.add_column("Check", style="cyan")
    checks_table.add_column("Status", style="green")
    checks_table.add_column("Details")
    
    # Check if the required environment variables are set
    banavim_email = os.environ.get("BANAVIM_EMAIL")
    banavim_password = os.environ.get("BANAVIM_PASSWORD")
    
    if banavim_email:
        checks_table.add_row("BANAVIM_EMAIL", "✓ Set", f"{banavim_email[:3]}...")
    else:
        checks_table.add_row("BANAVIM_EMAIL", "[red]✗ Missing[/]", "Set this environment variable with your BANAVIM email")
    
    if banavim_password:
        checks_table.add_row("BANAVIM_PASSWORD", "✓ Set", "Password is set (masked)")
    else:
        checks_table.add_row("BANAVIM_PASSWORD", "[red]✗ Missing[/]", "Set this environment variable with your BANAVIM password")
    
    # Check if Playwright is installed
    try:
        import playwright
        checks_table.add_row("Playwright", "✓ Installed")
        
        # Try to import the sync_api to check if browsers are installed
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                try:
                    browser = p.chromium.launch(headless=True)
                    browser.close()
                    checks_table.add_row("Chromium", "✓ Installed", "Browser launches successfully")
                except Exception as e:
                    checks_table.add_row("Chromium", "[red]✗ Error[/]", f"Error launching browser: {str(e)}")
        except Exception as e:
            checks_table.add_row("Playwright browsers", "[red]✗ Error[/]", f"Error: {str(e)}. Run 'playwright install'")
    except ImportError:
        checks_table.add_row("Playwright", "[red]✗ Missing[/]", "Install with 'pip install playwright'")
    
    # Check if the database can be initialized
    try:
        engine, session = init_db()
        session.execute(text("SELECT 1"))
        checks_table.add_row("Database", "✓ Connected", "SQLite database is accessible")
        session.close()
    except Exception as e:
        checks_table.add_row("Database", "[red]✗ Error[/]", f"Database initialization error: {str(e)}")
    
    # Print the results
    console.print(checks_table)
    
    # Check if there are any errors and give overall status
    if "[red]✗" in checks_table.__str__():
        console.print("\n[bold red]Environment check failed![/] Please fix the issues above before running BANAVIM commands.")
        return False
    else:
        console.print("\n[bold green]Environment check passed! All systems ready.[/]")
        return True


if __name__ == "__main__":
    app()
