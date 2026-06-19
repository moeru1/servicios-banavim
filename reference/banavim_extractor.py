"""
Updated BANAVIM Extractor with SQLAlchemy integration
"""
from playwright.sync_api import sync_playwright
import time
import os
import re
from dataclasses import dataclass
from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime, date

# Define a service data class for in-memory operations
@dataclass
class ServiceData:
    """Data class to represent a service provided to a victim."""
    subservice: str
    date: Optional[str] = None
    time: Optional[str] = None
    service_type: str = ""
    case_id_str: str = ""  # The EUV-# identifier string
    detail_url: Optional[str] = None


class BANAVIMExtractor:
    """
    A class to extract data from BANAVIM victim records.
    """
    
    def __init__(self, searcher=None, headless=False, db_path='sqlite:///banavim.db'):
        """
        Initialize the BANAVIM extractor.
        
        Args:
            searcher: An existing BANAVIMSearcher instance, or None to create a new one
            headless (bool): Whether to run the browser in headless mode
            db_path (str): Path to SQLite database
        """
        self.searcher = searcher
        self.headless = headless
        self.db_path = db_path
        self.engine = None
        self.session = None
        self.logged_in = False
        
    def start(self):
        """Start the browser session if a searcher wasn't provided."""
        if self.searcher is None:
            from banavim import BANAVIMSearcher
            self.searcher = BANAVIMSearcher(headless=self.headless)
            self.searcher.start()
            
        # Initialize database connection
        try:
            # Importing here to avoid circular imports
            from banavim_models import init_db
            self.engine, self.session = init_db(self.db_path)
            print(f"Connected to database: {self.db_path}")
        except Exception as e:
            print(f"Error connecting to database: {e}")
            # Continue without database if it fails
            
    def extract_victim_services(self) -> List[ServiceData]:
        """
        Extract the services provided to the victim from the current page.
        
        Returns:
            List[ServiceData]: A list of ServiceData objects containing the extracted data
        """
        page = self.searcher.page
        
        # Wait for the services section to load
        page.wait_for_selector("h2:text('Servicios')", timeout=10000)
        
        # Find all service rows in the table
        service_rows = page.query_selector_all("div#servicios table.table tbody tr")
        
        services = []
        
        for row in service_rows:
            # Extract the cells
            cells = row.query_selector_all("td")
            if len(cells) < 5:
                continue
                
            # Extract the data from the cells
            subservice = cells[0].inner_text().strip()
            date_str = cells[1].inner_text().strip()
            time_str = cells[2].inner_text().strip()
            service_type = cells[3].inner_text().strip()
            
            # Extract case ID from the link
            case_link = cells[4].query_selector("a")
            case_id = ""
            if case_link:
                case_id = case_link.inner_text().strip()
            
            # Extract the detail URL
            detail_url = None
            detail_link = cells[5].query_selector("a") if len(cells) > 5 else None
            if detail_link:
                detail_url = detail_link.get_attribute("href")
            
            # Create a ServiceData object
            service = ServiceData(
                subservice=subservice,
                date=date_str,
                time=time_str,
                service_type=service_type,
                case_id_str=case_id,
                detail_url=detail_url
            )
            
            services.append(service)
        
        return services
    
    def extract_victim_info(self) -> Dict[str, Any]:
        """
        Extract basic information about the victim from the current page.
        
        Returns:
            Dict[str, Any]: A dictionary containing victim information
        """
        page = self.searcher.page
        
        # Wait for the victim data section to load
        page.wait_for_selector("h2:text('Datos Generales de la Víctima')", timeout=10000)
        
        # Extract basic information
        victim_info = {}
        
            # Extract EUV from the header in the format: "Expediente EUV: EUV210020911012025"
        euv_header = page.query_selector("div.vertical-buffer h1")
        if euv_header:
            euv_text = euv_header.inner_text().strip()
            if "EUV:" in euv_text:
                # Extract the EUV ID - everything after "EUV:"
                euv_id = euv_text.split("EUV:")[1].strip()
                victim_info["euv"] = euv_id
        
        # If we couldn't find the EUV in the header, log an error
        if "euv" not in victim_info:
            print("Warning: Could not extract EUV identifier from page header")
            # Let's try to extract it from the URL as a fallback
            current_url = page.url
            import re
            euv_match = re.search(r'EUV\d+', current_url)
            if euv_match:
                victim_info["euv"] = euv_match.group(0)
                print(f"Extracted EUV from URL: {victim_info['euv']}")

             
        # Extract name, CURP, etc.
        name_element = page.query_selector("h6:text('Nombre') + p")
        if name_element:
            victim_info["name"] = name_element.inner_text().strip()
            
        curp_element = page.query_selector("h6:text('CURP') + p")
        if curp_element:
            victim_info["curp"] = curp_element.inner_text().strip()
            
        sex_element = page.query_selector("h6:text('Sexo') + p")
        if sex_element:
            victim_info["sex"] = sex_element.inner_text().strip()
            
        nationality_element = page.query_selector("h6:text('Nacionalidad') + p")
        if nationality_element:
            victim_info["nationality"] = nationality_element.inner_text().strip()
            
        entity_element = page.query_selector("h6:text('Entidad') + p")
        if entity_element:
            victim_info["entity"] = entity_element.inner_text().strip()
            
        birth_date_element = page.query_selector("h6:text('Fecha de nacimiento') + p")
        if birth_date_element:
            victim_info["birth_date"] = birth_date_element.inner_text().strip()
        
        return victim_info
    
    def extract_aggressor_info(self) -> List[Dict[str, Any]]:
        """
        Extract information about aggressors from the current page.
        
        Returns:
            List[Dict[str, Any]]: A list of dictionaries containing aggressor information
        """
        page = self.searcher.page
        
        # Wait for the aggressors section to load
        page.wait_for_selector("h2:text('Personas agresoras')", timeout=10000)
        
        # Find all aggressor rows in the table
        aggressor_rows = page.query_selector_all("h2:text('Personas agresoras') + div + hr + table.table tbody tr")
        
        aggressors = []
        
        for row in aggressor_rows:
            # Extract the cells
            cells = row.query_selector_all("td")
            if len(cells) < 5:
                continue
                
            # Extract the data from the cells
            name_cell = cells[0].query_selector("a")
            name = name_cell.inner_text().strip() if name_cell else ""
            detail_url = name_cell.get_attribute("href") if name_cell else None
            
            age = cells[1].inner_text().strip()
            relationship = cells[2].inner_text().strip()
            case_id = cells[3].inner_text().strip()
            
            # Create an aggressor dictionary
            aggressor = {
                "name": name,
                "age": age,
                "relationship": relationship,
                "case_id": case_id,
                "detail_url": detail_url
            }
            
            aggressors.append(aggressor)
        
        return aggressors
    
    def _parse_date(self, date_str: str) -> Optional[date]:
        """Parse a date string into a date object."""
        if not date_str:
            return None
            
        # Try different formats
        formats = ["%Y-%m-%d", "%d/%m/%Y"]
        
        for fmt in formats:
            try:
                return datetime.strptime(date_str, fmt).date()
            except ValueError:
                continue
                
        print(f"Warning: Could not parse date '{date_str}'")
        return None
        
    def _parse_time(self, time_str: str) -> Optional[time]:
        """Parse a time string into a time object."""
        if not time_str:
            return None
            
        try:
            return datetime.strptime(time_str, "%H:%M:%S").time()
        except ValueError:
            try:
                return datetime.strptime(time_str, "%H:%M").time()
            except ValueError:
                print(f"Warning: Could not parse time '{time_str}'")
                return None
                
    def search_and_extract(self, search_method, **search_params):
        """
        Search for a victim record and extract data from it.
        
        Args:
            search_method: The search method to use (e.g., 'search_by_euv', 'search_by_name')
            **search_params: Parameters to pass to the search method
            
        Returns:
            Dict[str, Any]: A dictionary containing the extracted data
        """
        if self.searcher is None:
            self.start()
            
        # Login to the system
        if not (self.logged_in or self.searcher.login()):
            raise Exception("Failed to log in")
        self.logged_in = True
            
        # Navigate to search page
        self.searcher.navigate_to_search_page()
        
        # Perform the search using the provided method and parameters
        search_fn = getattr(self.searcher, search_method)
        if not search_fn(**search_params):
            raise Exception(f"Search failed with method {search_method} and params {search_params}")
            
        # Click on the first result
        if not self.searcher.click_first_result():
            raise Exception("No search results found or failed to click on first result")
            
        # Extract data from the record
        result = {
            "victim_info": self.extract_victim_info(),
            "services": self.extract_victim_services(),
            "aggressors": self.extract_aggressor_info()
        }
        
        return result
    
    def save_to_db(self, data: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Save the extracted data to the SQLite database.
        
        Args:
            data: The extracted data
            
        Returns:
            Tuple[bool, str]: Success status and message
        """
        if not self.session:
            return False, "Database session is not initialized"
            
        try:
            # Import models here to avoid circular imports
            from banavim_models import Victim, ViolenceCase, Service, Aggressor
            
            # Extract data
            victim_info = data.get("victim_info", {})
            services_data = data.get("services", [])
            aggressors_data = data.get("aggressors", [])
            
            if not victim_info:
                return False, "No victim information found"
                
            # Create or get victim
            euv = victim_info.get("euv")
            if not euv:
                return False, "EUV identifier is missing"
                
            # Check if victim already exists
            victim = self.session.query(Victim).filter_by(euv=euv).first()
            
            if not victim:
                # Create new victim
                birth_date = self._parse_date(victim_info.get("birth_date", ""))
                
                victim = Victim(
                    euv=euv,
                    name=victim_info.get("name", ""),
                    curp=victim_info.get("curp", ""),
                    sex=victim_info.get("sex", ""),
                    nationality=victim_info.get("nationality", ""),
                    entity=victim_info.get("entity", ""),
                    birth_date=birth_date
                )
                self.session.add(victim)
                self.session.flush()  # Get ID without committing transaction
                
            # Process violence cases
            cases_dict = {}
            
            # First, extract case information from services
            for service_data in services_data:
                case_id_str = service_data.case_id_str
                
                if not case_id_str or case_id_str in cases_dict:
                    continue
                    
                # Check if case already exists
                existing_case = self.session.query(ViolenceCase).filter_by(case_id=case_id_str).first()
                
                if existing_case:
                    cases_dict[case_id_str] = existing_case
                    continue
                    
                # Create new case
                case = ViolenceCase(
                    case_id=case_id_str,
                    victim_id=victim.id,
                    date=None,  # We don't have this info from the services table
                    violence_modality=None  # We don't have this info from the services table
                )
                self.session.add(case)
                self.session.flush()  # Get ID without committing transaction
                
                cases_dict[case_id_str] = case
            
            # Process services
            for service_data in services_data:
                case_id_str = service_data.case_id_str
                
                if not case_id_str or case_id_str not in cases_dict:
                    continue
                    
                case = cases_dict[case_id_str]
                
                # Create service
                service = Service(
                    case_id=case.id,
                    subservice=service_data.subservice,
                    date=self._parse_date(service_data.date),
                    time=self._parse_time(service_data.time),
                    service_type=service_data.service_type,
                    detail_url=service_data.detail_url
                )
                self.session.add(service)
            
            # Process aggressors
            for aggressor_data in aggressors_data:
                aggressor_case_id = aggressor_data.get("case_id", "")
                
                if not aggressor_case_id or aggressor_case_id not in cases_dict:
                    continue
                    
                case = cases_dict[aggressor_case_id]
                
                # Create aggressor
                age = aggressor_data.get("age", "")
                if age and isinstance(age, str):
                    try:
                        age = int(age)
                    except ValueError:
                        age = None
                        
                aggressor = Aggressor(
                    case_id=case.id,
                    name=aggressor_data.get("name", ""),
                    age=age,
                    relationship_=aggressor_data.get("relationship", ""),
                    detail_url=aggressor_data.get("detail_url", "")
                )
                self.session.add(aggressor)
            
            # Commit all changes
            self.session.commit()
            
            return True, f"Data for EUV {euv} successfully saved to database"
            
        except Exception as e:
            if self.session:
                self.session.rollback()
            return False, f"Error saving to database: {e}"
    
    def save_to_csv(self, data, output_file="banavim_data.csv"):
        """
        Save the extracted services data to a CSV file.
        If the file exists, append to it; otherwise, create a new file.
        
        Args:
            data: The extracted data
            output_file: Path to the output CSV file
        """
        import csv
        import os
        
        services = data.get("services", [])
        
        if not services:
            print("No services data to save")
            return
        
        # Check if file exists to determine whether to write headers
        file_exists = os.path.isfile(output_file)
        
        # Use 'a' mode for append instead of 'w'
        with open(output_file, 'a', newline='', encoding='utf-8') as csvfile:
            fieldnames = ["euv", "victim_name", "subservice", "date", "time", "type", "case_id", "detail_url"]
            writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
            
            # Write header only if file doesn't exist
            if not file_exists:
                writer.writeheader()
            
            for service in services:
                writer.writerow({
                    "euv": data["victim_info"].get("euv", ""),
                    "victim_name": data["victim_info"].get("name", ""),
                    "subservice": service.subservice,
                    "date": service.date,
                    "time": service.time,
                    "type": service.service_type,
                    "case_id": service.case_id_str,
                    "detail_url": service.detail_url
                })
                
        print(f"Data {'appended to' if file_exists else 'saved to'} {output_file}")
            
    def close(self):
        """Close the browser session and database connection."""
        if self.searcher:
            self.searcher.close()
            
        if self.session:
            self.session.close()
            self.engine = None


# Example usage
def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='Extract data from BANAVIM records')
    parser.add_argument('--euv', help='EUV identifier to search for')
    parser.add_argument('--name', help='First name to search for')
    parser.add_argument('--first-surname', help='First surname to search for')
    parser.add_argument('--second-surname', help='Second surname to search for')
    parser.add_argument('--curp', help='CURP to search for')
    parser.add_argument('--output', default='banavim_data.csv', help='Output CSV file')
    parser.add_argument('--db', default='sqlite:///banavim.db', help='Database connection string')
    parser.add_argument('--headless', action='store_true', help='Run in headless mode')
    parser.add_argument('--no-db', action='store_true', help='Do not save to database')
    parser.add_argument('--no-csv', action='store_true', help='Do not save to CSV')
    
    args = parser.parse_args()
    
    extractor = BANAVIMExtractor(headless=args.headless, db_path=args.db)
    
    try:
        # Determine search method based on provided arguments
        if args.euv:
            data = extractor.search_and_extract('search_by_euv', euv=args.euv)
        elif args.curp:
            data = extractor.search_and_extract('search_by_curp', curp=args.curp)
        elif any([args.name, args.first_surname, args.second_surname]):
            data = extractor.search_and_extract(
                'search_by_name',
                nombre=args.name,
                primer_apellido=args.first_surname,
                segundo_apellido=args.second_surname
            )
        else:
            print("Error: At least one search parameter must be provided")
            return
        
        # Save data to database
        if not args.no_db:
            success, message = extractor.save_to_db(data)
            print(f"Database save: {message}")
            
        # Save data to CSV
        if not args.no_csv:
            extractor.save_to_csv(data, args.output)
            print(f"Data saved to CSV: {args.output}")
        
        # Print summary
        victim_name = data["victim_info"].get("name", "Unknown")
        services_count = len(data["services"])
        aggressors_count = len(data["aggressors"])
        
        print(f"Extracted data for victim: {victim_name}")
        print(f"Total services: {services_count}")
        print(f"Total aggressors: {aggressors_count}")
        
    except Exception as e:
        print(f"An error occurred: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        # Close the browser and database connection
        extractor.close()


if __name__ == "__main__":
    main()
