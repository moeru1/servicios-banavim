from playwright.sync_api import sync_playwright
import time
import os


class BANAVIMSearcher:
    """
    A class to interact with the BANAVIM search page to find and access victim records.
    """
    
    def __init__(self, headless=False):
        """
        Initialize the BANAVIM searcher.
        
        Args:
            headless (bool): Whether to run the browser in headless mode
        """
        self.playwright = None
        self.browser = None
        self.page = None
        self.headless = headless
        
    def start(self):
        """Start the browser session."""
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(headless=self.headless)
        self.page = self.browser.new_page()
        
    def login(self):
        """
        Log into the BANAVIM system using environment variables for credentials.
        
        Environment variables:
            BANAVIM_EMAIL: Email address for login
            BANAVIM_PASSWORD: Password for login
            
        Returns:
            bool: True if login was successful, False otherwise
        """
        # Get credentials from environment variables
        email = os.environ.get("BANAVIM_EMAIL")
        password = os.environ.get("BANAVIM_PASSWORD")
        
        if not email or not password:
            print("Error: Environment variables BANAVIM_EMAIL and BANAVIM_PASSWORD must be set")
            return False
        
        try:
            # Navigate to the login page
            self.page.goto("https://banavim.mujeres.gob.mx/")
            
            # Fill in login form
            self.page.get_by_role("textbox", name="Correo:").fill(email)
            self.page.get_by_role("textbox", name="Contraseña:").fill(password)
            
            # Click login button and wait for navigation
            # Using promise_all to wait for navigation that occurs after click
            with self.page.expect_navigation(url="**/inicio"):
                self.page.get_by_role("button", name="Ingresar").click()
                
            # Verify successful login by checking URL
            current_url = self.page.url
            if current_url == "https://banavim.mujeres.gob.mx/inicio":
                print("Login successful - Redirected to home page")
                return True
            else:
                print(f"Login failed - Unexpected URL: {current_url}")
                return False
                
        except Exception as e:
            print(f"Login error: {e}")
            return False
            
    def navigate_to_search_page(self):
        """Navigate to the BANAVIM search page."""
        self.page.goto("https://banavim.mujeres.gob.mx/expedientes")
        
    def _perform_search(self, search_criteria, max_pages=1):
        """
        Generic method to perform a search with any criteria using Livewire.
        
        Args:
            search_criteria (dict): Dictionary mapping field IDs to search values
            max_pages (int): Maximum number of pages to retrieve (0 means all pages)
        
        Returns:
            bool: True if search was successful, False otherwise
        """
        # Clear any previous search criteria first
        for field_id in ["#name", "#primer_apellido", "#segundo_apellido", "#folio_euv", "#curp"]:
            try:
                self.page.fill(field_id, "")
            except:
                pass  # Ignore if field doesn't exist
        
        # Fill in the provided search criteria
        for field_id, value in search_criteria.items():
            if value:
                try:
                    self.page.fill(field_id, value)
                except Exception as e:
                    print(f"Error filling field {field_id}: {e}")
                    return False
        
        try:
            # Livewire uses POST requests to /livewire/update
            with self.page.expect_response(
                lambda response: (
                    "/livewire/update" in response.url and 
                    response.request.method == "POST"
                ),
                timeout=15000
            ) as response_info:
                
                # Click the search button
                search_button = self.page.query_selector("button.btn.btn-primary.pull-right")
                if not search_button:
                    print("Error: Could not find search button")
                    return False
                    
                search_button.click()
            
            # Get the response that was captured
            response = response_info.value
            
            # Check if the response was successful
            if response.status >= 200 and response.status < 300:
                # Give a small delay for the UI to update after the response
                self.page.wait_for_timeout(500)
                
                # Check if we have any results (could be empty if no matches found)
                rows = self.page.query_selector_all("table.table tbody tr")
                print(f"Search completed. Found {len(rows)} results on page 1.")
                
                # Handle pagination if max_pages > 1 or max_pages == 0 (which means all pages)
                current_page = 1
                
                # If max_pages is 0, we'll search all available pages
                search_all_pages = (max_pages == 0)
                
                while search_all_pages or current_page < max_pages:
                    # Try to find the next page button
                    try:
                        # Wait for the page to stabilize and for pagination buttons to be ready
                        self.page.wait_for_timeout(1000)
                        
                        # Try to ensure the button is attached to the DOM and visible
                        next_button = self.page.query_selector("li.page-item:not(.disabled) > button.page-link:has-text('›')")
                        
                        if not next_button:
                            print("No more pages available or reached the end")
                            break
                            
                        # Make sure the button is visible and check if it's enabled
                        if not next_button.is_visible():
                            print("Next page button is not visible, stopping pagination")
                            break
                        
                        # Scroll to ensure the button is in view
                        next_button.scroll_into_view_if_needed()
                        
                        print(f"Navigating to page {current_page + 1}...")
                        
                        # Click the next page button with more reliable options
                        with self.page.expect_response(
                            lambda response: (
                                "/livewire/update" in response.url and 
                                response.request.method == "POST"
                            ),
                            timeout=20000  # Increased timeout
                        ):
                            # Click with force option and add delay
                            next_button.click(force=True, delay=100)
                            
                        # Wait longer for the table to update
                        self.page.wait_for_timeout(1500)
                        
                        # Count rows on this page
                        rows = self.page.query_selector_all("table.table tbody tr")
                        print(f"Found {len(rows)} results on page {current_page + 1}.")
                        
                        current_page += 1
                        
                    except Exception as e:
                        print(f"Error navigating to next page: {str(e)}")
                        
                        # Try a different approach as a fallback - click on the page number directly
                        try:
                            print(f"Trying alternative pagination approach for page {current_page + 1}...")
                            # Wait a bit to let the page settle
                            self.page.wait_for_timeout(2000)
                            
                            # Try to find the specific page number button
                            page_number_button = self.page.query_selector(f"li.page-item:not(.disabled) > button.page-link:text-is('{current_page + 1}')")
                            
                            if page_number_button:
                                # Scroll to make sure it's in view
                                page_number_button.scroll_into_view_if_needed()
                                
                                with self.page.expect_response(
                                    lambda response: (
                                        "/livewire/update" in response.url and 
                                        response.request.method == "POST"
                                    ),
                                    timeout=20000
                                ):
                                    page_number_button.click(force=True, delay=100)
                                
                                # Wait for the table to update
                                self.page.wait_for_timeout(2000)
                                
                                # Count rows on this page
                                rows = self.page.query_selector_all("table.table tbody tr")
                                print(f"Found {len(rows)} results on page {current_page + 1}.")
                                
                                current_page += 1
                                continue
                        except Exception as fallback_error:
                            print(f"Fallback pagination also failed: {str(fallback_error)}")
                        
                        # If all attempts fail, stop pagination
                        print("Could not navigate to the next page, stopping pagination")
                        break
                        
                return True
            else:
                print(f"Livewire request failed with status {response.status}")
                return False
                
        except Exception as e:
            print(f"Error during search: {e}")
            return False

    def search_by_name(self, nombre=None, primer_apellido=None, segundo_apellido=None, max_pages=1):
        """
        Search for a victim by name components.
        
        Args:
            nombre (str, optional): First name
            primer_apellido (str, optional): First surname
            segundo_apellido (str, optional): Second surname
            
        Returns:
            bool: True if search was successful, False otherwise
        """
        if not any([nombre, primer_apellido, segundo_apellido]):
            print("At least one name component must be provided")
            return False
        
        search_criteria = {
            "#name": nombre,
            "#primer_apellido": primer_apellido,
            "#segundo_apellido": segundo_apellido
        }
        
        return self._perform_search(search_criteria, max_pages=max_pages)
    
    def search_by_euv(self, euv, max_pages=1):
        """
        Search for a victim by EUV identifier.
        
        Args:
            euv (str): The EUV identifier to search for
            
        Returns:
            bool: True if search was successful, False otherwise
        """
        if not euv:
            print("EUV identifier must be provided")
            return False
        
        search_criteria = {"#folio_euv": euv}
        return self._perform_search(search_criteria, max_pages=max_pages)
    
    def search_by_curp(self, curp, max_pages=1):
        """
        Search for a victim by CURP.
        
        Args:
            curp (str): The CURP to search for
            
        Returns:
            bool: True if search was successful, False otherwise
        """
        if not curp:
            print("CURP must be provided")
            return False
        
        search_criteria = {"#curp": curp}
        return self._perform_search(search_criteria, max_pages=max_pages)
    
    def get_all_search_results(self, max_pages=1, status_callback=None):
        """
        Extract all search results from the current page and subsequent pages if requested.
        
        Args:
            max_pages (int): Maximum number of pages to retrieve (0 means all available pages)
            status_callback (callable, optional): Function to call with status messages
            
        Returns:
            List[Dict]: List of dictionaries with search result data from all processed pages
        """
        all_results = []
        
        # Helper function for status messages
        def log_status(message):
            if status_callback:
                status_callback(message)
            else:
                print(message)
        
        # First, navigate back to page 1 if we're not already there
        try:
            # Check what page we're on
            active_elements = self.page.query_selector_all("li.page-item.active")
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
            
            # If we're not on page 1, navigate back
            if current_page > 1:
                # Try to find the page 1 button
                first_page_button = self.page.query_selector("li.page-item:not(.disabled) > button.page-link:text-is('1')")
                
                if first_page_button:
                    with self.page.expect_response(
                        lambda response: (
                            "/livewire/update" in response.url and 
                            response.request.method == "POST"
                        ),
                        timeout=20000
                    ):
                        first_page_button.click(force=True, delay=100)
                    
                    # Wait for the table to update
                    self.page.wait_for_timeout(1500)
                    current_page = 1
                    log_status("Navigated back to page 1")
        except Exception as e:
            log_status(f"Warning: Could not navigate to first page: {e}")
        
        # Determine how many pages to process
        page_numbers = []
        pagination_buttons = self.page.query_selector_all("li.page-item button.page-link")
        for button in pagination_buttons:
            try:
                text = button.inner_text().strip()
                if text.isdigit():
                    page_numbers.append(int(text))
            except Exception:
                pass
        
        max_page = max(page_numbers) if page_numbers else 1
        total_pages = min(max_pages, max_page) if max_pages > 0 else max_page
        log_status(f"Collecting data from {total_pages} pages...")
        
        # Process each page and collect results
        for page_num in range(1, total_pages + 1):
            # Extract the current page results
            result_rows = self.page.query_selector_all("table.table tbody tr")
            
            if not result_rows:
                log_status(f"No search results found on page {page_num}")
                break
            
            log_status(f"Processing page {page_num} of {total_pages}...")
            
            # Extract data from rows
            page_results = []
            for row in result_rows:
                cells = row.query_selector_all("td")
                if len(cells) < 7:  # Make sure we have enough cells
                    continue
                
                # Extract data
                euv_cell = cells[0].query_selector("a")
                euv_id = euv_cell.inner_text().strip() if euv_cell else ''
                euv_url = euv_cell.get_attribute("href") if euv_cell else ''
                
                result = {
                    'euv': euv_id,
                    'detail_url': euv_url,
                    'name': cells[1].inner_text().strip(),
                    'primer_apellido': cells[2].inner_text().strip(),
                    'segundo_apellido': cells[3].inner_text().strip(),
                    'birth_date': cells[4].inner_text().strip(),
                    'last_incident': cells[5].inner_text().strip() if len(cells) > 5 else '',
                    'curp': cells[6].inner_text().strip() if len(cells) > 6 else ''
                }
                
                page_results.append(result)
            
            # Add current page results to all results
            all_results.extend(page_results)
            log_status(f"Added {len(page_results)} results from page {page_num}")
            
            # Move to next page if not on the last page
            if page_num < total_pages:
                try:
                    # Find the next page button
                    next_button = self.page.query_selector("li.page-item:not(.disabled) > button.page-link:has-text('›')")
                    
                    if next_button:
                        with self.page.expect_response(
                            lambda response: (
                                "/livewire/update" in response.url and 
                                response.request.method == "POST"
                            ),
                            timeout=20000
                        ):
                            next_button.click(force=True, delay=100)
                        
                        # Wait for the table to update
                        self.page.wait_for_timeout(1500)
                    else:
                        # Try direct page number as fallback
                        next_page_button = self.page.query_selector(f"li.page-item:not(.disabled) > button.page-link:text-is('{page_num + 1}')")
                        
                        if next_page_button:
                            with self.page.expect_response(
                                lambda response: (
                                    "/livewire/update" in response.url and 
                                    response.request.method == "POST"
                                ),
                                timeout=20000
                            ):
                                next_page_button.click(force=True, delay=100)
                            
                            # Wait for the table to update
                            self.page.wait_for_timeout(1500)
                        else:
                            log_status(f"Could not find next page button after page {page_num}")
                            break
                except Exception as e:
                    log_status(f"Error navigating to page {page_num + 1}: {e}")
                    break
        
        return all_results
    
    def click_first_result(self):
        """
        Click on the first result in the search results table.
        
        Returns:
            bool: True if a result was clicked, False if no results found
        """
        # Check if there are any results
        rows = self.page.query_selector_all("table.table tbody tr")
        
        if not rows:
            print("No search results found")
            return False
        
        # Click on the EUV link in the first row
        first_row = rows[0]
        euv_link = first_row.query_selector("td:first-child a")
        
        if not euv_link:
            print("Could not find EUV link in the first result")
            return False
        
        # Use expect_navigation to wait for the page to load after clicking
        try:
            with self.page.expect_navigation(timeout=10000):
                euv_link.click()
            return True
        except Exception as e:
            print(f"Error navigating to result: {e}")
            return False
            
    def close(self):
       """Close the browser session."""
       if self.browser:
           self.browser.close()
       
       if self.playwright:
           self.playwright.stop()
    

# Example usage
def main():
    # Create searcher instance
    searcher = BANAVIMSearcher(headless=False)  # Set headless=True for production
    
    try:
        # Start browser
        searcher.start()
        
        # Login to the system
        if not searcher.login():
            print("Failed to log in. Exiting.")
            return
            
        # Navigate to search page
        searcher.navigate_to_search_page()
        
        # Example: Search by name
        # searcher.search_by_name(nombre="WENDOLY", primer_apellido="JIMENEZ", segundo_apellido="TORRES")
        
        # Example: Search by EUV
        #searcher.search_by_euv("EUV1401450368012025")
        
        # Click on the first result
        #if searcher.click_first_result():
        #    print("Successfully navigated to victim record")
        #    
        #    # You can add more code here to extract information from the victim record page
        #    # Wait to see the page before closing
        #    time.sleep(5)
        #
    except Exception as e:
        print(f"An error occurred: {e}")
    
    finally:
        # Close the browser
        searcher.close()


if __name__ == "__main__":
    main()
