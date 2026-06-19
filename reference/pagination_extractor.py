#!/usr/bin/env python3
"""
Script for extracting all results from BANAVIM search pages, handling pagination
"""
import argparse
import os
import sys
import time
import csv
import random
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

from banavim import BANAVIMSearcher
from banavim_extractor import BANAVIMExtractor
from banavim_models import init_db, Victim
import pandas as pd

def get_or_default(lst, idx, default=""):
    return lst[idx] if idx < len(lst) else default

class PaginationExtractor:
    """
    A class to extract all results from a BANAVIM search, navigating through all pagination pages.
    """
    
    def __init__(self, headless=False, db_path='sqlite:///banavim.db', delay_min=1, delay_max=3):
        """
        Initialize the pagination extractor.
        
        Args:
            headless (bool): Whether to run the browser in headless mode
            db_path (str): Path to SQLite database
            delay_min (float): Minimum delay between page navigations
            delay_max (float): Maximum delay between page navigations
        """
        self.headless = headless
        self.db_path = db_path
        self.delay_min = delay_min
        self.delay_max = delay_max
        self.searcher = None
        self.extractor = None
        self.engine = None
        self.session = None
        
    def start(self):
        """Start the browser session and initialize components."""
        # Initialize the searcher
        self.searcher = BANAVIMSearcher(headless=self.headless)
        self.searcher.start()
        
        # Initialize the extractor
        self.extractor = BANAVIMExtractor(searcher=self.searcher, headless=self.headless, db_path=self.db_path)
        self.extractor.start()
        
    def login(self):
        """Login to the BANAVIM system."""
        return self.searcher.login()
    
    def extract_search_results_from_page(self) -> List[Dict[str, str]]:
        """
        Extract search results from the current page.
        
        Returns:
            List[Dict[str, str]]: A list of dictionaries with EUV identifiers and other available info
        """
        page = self.searcher.page
        
        # Wait for results table to load
        page.wait_for_selector("table.table tbody tr", timeout=10000)
        
        # Find all result rows
        result_rows = page.query_selector_all("table.table tbody tr")
        
        results = []
        
        for row in result_rows:
            # Extract cells
            cells = row.query_selector_all("td")
            if not cells or len(cells) < 1:
                continue
                
            # Extract EUV link from first cell
            euv_cell = cells[0]
            euv_link = euv_cell.query_selector("a")
            
            if not euv_link:
                continue
                
            euv = euv_link.inner_text().strip()
            euv_url = euv_link.get_attribute("href")
            
            # Extract other information if available (depends on the table structure)
            data = list(map(lambda x: x.inner_text().strip(), cells[1:]))
            
            result = {
                "euv": euv,
                "euv_url": euv_url,
                "name": get_or_default(data, 0),
                "primer_apellido": get_or_default(data, 1),
                "segundo_apellido": get_or_default(data, 2),
                "fecha_nacimiento": get_or_default(data, 3),
                "fecha_ultimo_hecho": get_or_default(data, 4),
                "curp":get_or_default(data, 5)
            }
            
            results.append(result)
        
        return results
    
    def has_next_page(self) -> bool:
        """
        Check if there is a next page of results.
        
        Returns:
            bool: True if there is a next page, False otherwise
        """
        page = self.searcher.page
        
        # Look for the "Next" pagination button that is enabled
        next_button = page.query_selector("li.page-item:not(.disabled) button.page-link[wire\\:click*='nextPage']")
        
        return next_button is not None
    
    def go_to_next_page(self) -> bool:
        """
        Navigate to the next page of results.
        
        Returns:
            bool: True if navigation was successful, False otherwise
        """
        page = self.searcher.page
        
        # Find the "Next" button
        next_button = page.query_selector("li.page-item:not(.disabled) button.page-link[wire\\:click*='nextPage']")
        
        if not next_button:
            return False
        
        # Click the button and wait for navigation
        try:
            # Store current page number indicator to detect change
            current_page_indicator = page.query_selector("li.page-item.active span.page-link")
            current_page_text = current_page_indicator.inner_text().strip() if current_page_indicator else ""
            
            # Click the next button
            next_button.click()
            
            # To this:
            page.wait_for_function(
                """(expectedText) => {
                    const activePageEl = document.querySelector('li.page-item.active span.page-link');
                    return activePageEl && activePageEl.innerText.trim() !== expectedText;
                }""", 
                arg=current_page_text,
                timeout=10000
            )
             
            # Wait a moment for table to fully load
            page.wait_for_selector("table.table tbody tr", timeout=10000)
            
            return True
            
        except Exception as e:
            print(f"Error navigating to next page: {e}")
            return False
    
    def get_current_page_number(self) -> int:
        """
        Get the current page number.
        
        Returns:
            int: The current page number, or 1 if it cannot be determined
        """
        page = self.searcher.page
        
        # Find the active page indicator
        active_page = page.query_selector("li.page-item.active span.page-link")
        
        if active_page:
            try:
                return int(active_page.inner_text().strip())
            except ValueError:
                pass
                
        return 1
    
    def get_total_pages(self) -> int:
        """
        Get the total number of pages.
        
        Returns:
            int: The total number of pages, or 1 if it cannot be determined
        """
        page = self.searcher.page
        
        # Find all page number buttons
        page_buttons = page.query_selector_all("li.page-item button.page-link")
        
        max_page = 1
        
        for button in page_buttons:
            try:
                page_num = int(button.inner_text().strip())
                max_page = max(max_page, page_num)
            except ValueError:
                continue
                
        return max_page
    
    def get_total_results(self) -> int:
        """
        Get the total number of results.
        
        Returns:
            int: The total number of results, or 0 if it cannot be determined
        """
        page = self.searcher.page
        
        # Look for the results count text
        results_text = page.query_selector("p.small.text-muted span.fw-semibold:nth-child(3)")
        
        if results_text:
            try:
                return int(results_text.inner_text().strip())
            except ValueError:
                pass
                
        return 0
    
    def search_and_extract_all(self, search_method, output_file=None, **search_params):
        """
        Search for victims and extract all results across all pages.
        
        Args:
            search_method: The search method to use (e.g., 'search_by_euv', 'search_by_name')
            output_file: Optional path to save results as CSV
            **search_params: Parameters to pass to the search method
            
        Returns:
            List[Dict[str, str]]: A list of all search results
        """
        if self.searcher is None:
            self.start()
            
        # Login to the system
        if not self.login():
            raise Exception("Failed to log in")
            
        # Navigate to search page
        self.searcher.navigate_to_search_page()
        
        # Perform the search using the provided method and parameters
        search_fn = getattr(self.searcher, search_method)
        if not search_fn(**search_params):
            raise Exception(f"Search failed with method {search_method} and params {search_params}")
            
        # Initialize results list and counters
        all_results = []
        processed = 0
        failed = 0
        
        # Get information about the results
        total_results = self.get_total_results()
        total_pages = self.get_total_pages()
        current_page = self.get_current_page_number()
        
        print(f"Found {total_results} results across {total_pages} pages")
        
        # Process all pages
        has_more_pages = True
        
        while has_more_pages:
            print(f"Processing page {current_page} of {total_pages}...")
            
            # Extract results from current page
            page_results = self.extract_search_results_from_page()
            
            if not page_results:
                print("No results found on this page")
                break
                
            print(f"Found {len(page_results)} results on page {current_page}")
            
            # Process each result on the current page
            for result in page_results:
                euv = result["euv"]
                print(f"Processing result: {euv}")
                
                try:
                    # Store the result
                    all_results.append(result)
                    processed += 1
                    
                except Exception as e:
                    print(f"Error processing result {euv}: {e}")
                    failed += 1
            
            # Check if we should go to the next page
            if self.has_next_page():
                # Random delay before going to next page
                delay = random.uniform(self.delay_min, self.delay_max)
                print(f"Waiting {delay:.1f} seconds before next page...")
                time.sleep(delay)
                
                # Go to next page
                if self.go_to_next_page():
                    current_page = self.get_current_page_number()
                else:
                    print("Failed to navigate to next page")
                    has_more_pages = False
            else:
                has_more_pages = False
        
        # Save results to CSV if requested
        if output_file:
            self.save_results_to_csv(all_results, output_file)
            
        print("\nSearch and extraction completed!")
        print(f"Total processed: {processed}")
        print(f"Failed: {failed}")
        
        return all_results
    
    def extract_all_details(self, results, max_items=None):
        """
        Extract detailed information for all results.
        
        Args:
            results: List of search results (with EUV identifiers)
            max_items: Maximum number of items to process (None for all)
            
        Returns:
            int: Number of successfully processed items
        """
        count = 0
        successful = 0
        
        # Limit the number of items if specified
        if max_items:
            results = results[:max_items]
            
        for result in results:
            euv = result["euv"]
            count += 1
            
            print(f"[{count}/{len(results)}] Processing detailed extraction for EUV: {euv}")
            
            try:
                # Navigate to search page
                self.searcher.navigate_to_search_page()
                
                # Search by EUV
                if not self.searcher.search_by_euv(euv):
                    print(f"  ✗ Failed to search for EUV {euv}")
                    continue
                    
                # Click on the first result
                if not self.searcher.click_first_result():
                    print(f"  ✗ Failed to click on result for EUV {euv}")
                    continue
                
                # Extract data
                data = {
                    "victim_info": self.extractor.extract_victim_info(),
                    "services": self.extractor.extract_victim_services(),
                    "aggressors": self.extractor.extract_aggressor_info()
                }
                
                # Save to database
                success, message = self.extractor.save_to_db(data)
                
                if success:
                    print(f"  ✓ Success: {message}")
                    successful += 1
                else:
                    print(f"  ✗ Failed to save to database: {message}")
                
                # Random delay before next item
                if count < len(results):
                    delay = random.uniform(self.delay_min, self.delay_max)
                    print(f"  Waiting {delay:.1f} seconds before next extraction...")
                    time.sleep(delay)
                    
            except Exception as e:
                print(f"  ✗ Error processing EUV {euv}: {e}")
                
                # Try to recover for the next item
                try:
                    self.searcher.navigate_to_search_page()
                except:
                    # If we can't navigate back, restart the browser
                    print("  Restarting browser...")
                    self.close()
                    self.start()
                    
                    if not self.login():
                        print("Failed to log in after restart. Exiting.")
                        break
        
        print(f"\nDetailed extraction completed: {successful} of {count} successful")
        return successful
    
    def save_results_to_csv(self, results, output_file):
        """
        Save search results to a CSV file.
        
        Args:
            results: List of search results
            output_file: Path to output CSV file
        """
        if not results:
            print("No results to save")
            return
            
        df = pd.DataFrame(results)
        df.to_csv(output_file, index=False, encoding='utf-8')
                        
        print(f"Results saved to {output_file}")
    
    def close(self):
        """Close all resources."""
        if self.extractor:
            self.extractor.close()
            self.extractor = None
            
        self.searcher = None


def main():
    parser = argparse.ArgumentParser(description='Extract all results from BANAVIM search, handling pagination')
    parser.add_argument('--name', help='First name to search for')
    parser.add_argument('--first-surname', help='First surname to search for')
    parser.add_argument('--second-surname', help='Second surname to search for')
    parser.add_argument('--curp', help='CURP to search for')
    parser.add_argument('--euv', help='EUV identifier to search for')
    parser.add_argument('--output', default='banavim_search_results.csv', help='Output CSV file')
    parser.add_argument('--db', default='sqlite:///banavim.db', help='Database connection string')
    parser.add_argument('--visible', action='store_true', help='Show browser window (not headless)')
    parser.add_argument('--min-delay', type=float, default=1.0, help='Minimum delay between operations in seconds')
    parser.add_argument('--max-delay', type=float, default=3.0, help='Maximum delay between operations in seconds')
    parser.add_argument('--extract-limit', type=int, help='Maximum number of items to extract details for')
    parser.add_argument('--extract-all', action='store_true', help='Extract detailed information for all results')
    
    args = parser.parse_args()
    
    try:
        # Check that at least one search parameter is provided
        if not any([args.name, args.first_surname, args.second_surname, args.curp, args.euv]):
            print("Error: At least one search parameter must be provided")
            return 1
        
        # Create pagination extractor
        extractor = PaginationExtractor(
            headless=not args.visible,
            db_path=args.db,
            delay_min=args.min_delay,
            delay_max=args.max_delay
        )
        
        try:
            # Determine search method based on provided arguments
            if args.euv:
                search_method = 'search_by_euv'
                search_params = {'euv': args.euv}
            elif args.curp:
                search_method = 'search_by_curp'
                search_params = {'curp': args.curp}
            elif any([args.name, args.first_surname, args.second_surname]):
                search_method = 'search_by_name'
                search_params = {
                    'nombre': args.name,
                    'primer_apellido': args.first_surname,
                    'segundo_apellido': args.second_surname
                }
            
            # Extract all search results
            results = extractor.search_and_extract_all(
                search_method,
                args.output,
                **search_params
            )
            
            # Extract detailed information if requested
            if args.extract_all:
                extractor.extract_all_details(results, args.extract_limit)
                
            return 0
            
        finally:
            # Close the extractor
            extractor.close()
            
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
