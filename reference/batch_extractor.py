#!/usr/bin/env python3
"""
Script for batch extraction of BANAVIM data from a list of EUVs or names
"""
import os
import sys
import time
import csv
import random
import argparse
from banavim_extractor import BANAVIMExtractor
from banavim_models import init_db
from sqlmodel import select, Session


def parse_full_name(full_name):
    """
    Parse a full name into its components for BANAVIM search.
    
    In Mexico and many Spanish-speaking countries, the name format is typically:
    [Given name(s)] [First surname (paternal)] [Second surname (maternal)]
    
    Args:
        full_name (str): Complete name string
        
    Returns:
        dict: Dictionary with nombre, primer_apellido, and segundo_apellido
    """
    parts = full_name.split()
    
    # Handle empty or invalid names
    if not parts:
        return {'nombre': '', 'primer_apellido': '', 'segundo_apellido': ''}
    
    # Different cases based on number of parts
    if len(parts) == 1:
        # Just one word, assume it's the first name
        return {'nombre': parts[0], 'primer_apellido': '', 'segundo_apellido': ''}
    
    elif len(parts) == 2:
        # Two words, assume first name + first surname
        return {'nombre': parts[0], 'primer_apellido': parts[1], 'segundo_apellido': ''}
    
    elif len(parts) == 3:
        # Three words, standard format: name + first surname + second surname
        return {'nombre': parts[0], 'primer_apellido': parts[1], 'segundo_apellido': parts[2]}
    
    else:
        # More than three words - assume compound first name
        # Common in Mexico: María de los Ángeles López García
        # First surname is normally the second-to-last word
        # Second surname is the last word
        nombre = ' '.join(parts[:-2])
        primer_apellido = parts[-2]
        segundo_apellido = parts[-1]
        
        return {
            'nombre': nombre,
            'primer_apellido': primer_apellido,
            'segundo_apellido': segundo_apellido
        }

def load_search_criteria(input_file):
    """
    Load search criteria from a file.
    
    The file can be:
    1. Plain text with one identifier per line (EUV, CURP, or full name)
    2. CSV with the following possible formats:
       a. First column contains identifiers (EUV, CURP, or full name)
       b. Columns with specific headers
    
    Returns:
        list: List of dictionaries with search criteria
    """
    search_list = []
    
    with open(input_file, 'r', encoding='utf-8') as f:
        if input_file.endswith('.csv'):
            # Try to read as CSV
            reader = csv.reader(f)
            
            # Read header row
            try:
                header = next(reader)
                header = [col.lower().strip() for col in header]
            except StopIteration:
                print("Empty CSV file")
                return []
            
            # Check if we have a header with known columns
            known_columns = {'euv', 'nombre', 'primer_apellido', 'segundo_apellido', 'curp', 'fullname', 'nombre_completo'}
            has_known_headers = any(col in known_columns for col in header)
            
            # If no known headers, reset file pointer and assume first column contains identifiers
            if not has_known_headers:
                f.seek(0)
                reader = csv.reader(f)
                for row in reader:
                    if not row or not row[0]:
                        continue
                        
                    identifier = row[0].strip()
                    search_list.append(process_identifier(identifier))
            else:
                # Process with headers
                column_indices = {}
                for i, col in enumerate(header):
                    if col in known_columns:
                        column_indices[col] = i
                
                for row in reader:
                    if not row:
                        continue
                    
                    criteria = {}
                    
                    # Check for EUV first (most specific)
                    if 'euv' in column_indices and row[column_indices['euv']]:
                        euv = row[column_indices['euv']].strip()
                        if euv.startswith('EUV'):
                            criteria = {'type': 'euv', 'euv': euv}
                    
                    # Check for CURP next
                    elif 'curp' in column_indices and row[column_indices['curp']]:
                        curp = row[column_indices['curp']].strip()
                        criteria = {'type': 'curp', 'curp': curp}
                    
                    # Check for full name
                    elif any(col in column_indices for col in ['fullname', 'nombre_completo']):
                        for fullname_col in ['fullname', 'nombre_completo']:
                            if fullname_col in column_indices and row[column_indices[fullname_col]]:
                                full_name = row[column_indices[fullname_col]].strip()
                                name_parts = parse_full_name(full_name)
                                criteria = {
                                    'type': 'name',
                                    'nombre': name_parts['nombre'],
                                    'primer_apellido': name_parts['primer_apellido'],
                                    'segundo_apellido': name_parts['segundo_apellido'],
                                    'original_fullname': full_name
                                }
                                break
                    
                    # Check for separate name components
                    elif any(col in column_indices for col in ['nombre', 'primer_apellido', 'segundo_apellido']):
                        nombre = row[column_indices.get('nombre', -1)] if 'nombre' in column_indices else ""
                        primer_apellido = row[column_indices.get('primer_apellido', -1)] if 'primer_apellido' in column_indices else ""
                        segundo_apellido = row[column_indices.get('segundo_apellido', -1)] if 'segundo_apellido' in column_indices else ""
                        
                        if nombre or primer_apellido or segundo_apellido:
                            criteria = {
                                'type': 'name',
                                'nombre': nombre.strip() if nombre else "",
                                'primer_apellido': primer_apellido.strip() if primer_apellido else "",
                                'segundo_apellido': segundo_apellido.strip() if segundo_apellido else ""
                            }
                    
                    if criteria:
                        search_list.append(criteria)
        else:
            # Plain text file with one identifier per line
            for line in f:
                line = line.strip()
                if line:
                    search_list.append(process_identifier(line))
    
    return search_list

def process_identifier(identifier):
    """
    Process a single identifier string and determine its type.
    
    Args:
        identifier (str): The identifier string (EUV, CURP, or full name)
        
    Returns:
        dict: Search criteria dictionary
    """
    # Check if it's an EUV
    if identifier.startswith('EUV'):
        return {'type': 'euv', 'euv': identifier}
    
    # Check if it's potentially a CURP (18 characters, alphanumeric)
    if len(identifier) == 18 and identifier.isalnum():
        return {'type': 'curp', 'curp': identifier}
    
    # Otherwise, treat as a full name
    name_parts = parse_full_name(identifier)
    return {
        'type': 'name',
        'nombre': name_parts['nombre'],
        'primer_apellido': name_parts['primer_apellido'],
        'segundo_apellido': name_parts['segundo_apellido'],
        'original_fullname': identifier
    }


def extract_batch(search_list, db_path, headless=True, delay_min=1, delay_max=3):
    """
    Extract data for a batch of search criteria.
    
    Args:
        search_list: List of dictionaries with search criteria
        db_path: Path to the database
        headless: Whether to run in headless mode
        delay_min: Minimum delay between requests in seconds
        delay_max: Maximum delay between requests in seconds
    """
    # Initialize the database
    engine, session = init_db(db_path)
    
    # Create the extractor
    extractor = BANAVIMExtractor(headless=headless, db_path=db_path)
    
    try:
        # Start the browser
        extractor.start()
        
        # Login to the system
        if not extractor.searcher.login():
            print("Failed to log in. Exiting.")
            return
        
        total = len(search_list)
        successful = 0
        failed = 0
        
        print(f"Starting batch extraction of {total} records...")
        
        for i, criteria in enumerate(search_list, 1):
            try:
                search_type = criteria.get('type')
                identifier = ""
                
                if search_type == 'euv':
                    identifier = criteria.get('euv', 'Unknown')
                    print(f"[{i}/{total}] Processing EUV: {identifier}")
                    data = extractor.search_and_extract('search_by_euv', euv=identifier)
                elif search_type == 'curp':
                    identifier = criteria.get('curp', 'Unknown')
                    print(f"[{i}/{total}] Processing CURP: {identifier}")
                    data = extractor.search_and_extract('search_by_curp', curp=identifier)
                elif search_type == 'name':
                    nombre = criteria.get('nombre', '')
                    primer_apellido = criteria.get('primer_apellido', '')
                    segundo_apellido = criteria.get('segundo_apellido', '')
                    identifier = f"{nombre} {primer_apellido} {segundo_apellido}".strip()
                    print(f"[{i}/{total}] Processing name: {identifier}")
                    data = extractor.search_and_extract(
                        'search_by_name',
                        nombre=nombre,
                        primer_apellido=primer_apellido,
                        segundo_apellido=segundo_apellido
                    )
                else:
                    print(f"[{i}/{total}] Unknown search type: {search_type}")
                    failed += 1
                    continue
                
                # Save to database
                success, message = extractor.save_to_db(data)
                
                if success:
                    print(f"  ✓ Success: {message}")
                    successful += 1
                else:
                    print(f"  ✗ Failed to save to database: {message}")
                    failed += 1
                
                # Random delay to avoid overloading the server
                if i < total:
                    delay = random.uniform(delay_min, delay_max)
                    print(f"  Waiting {delay:.1f} seconds before next request...")
                    time.sleep(delay)
                    
                    # Navigate back to the search page for the next query
                    extractor.searcher.navigate_to_search_page()
                
            except Exception as e:
                identifier = get_identifier_from_criteria(criteria)
                print(f"  ✗ Error processing {identifier}: {e}")
                failed += 1
                
                # Try to navigate back to the search page
                try:
                    extractor.searcher.navigate_to_search_page()
                except:
                    # If we can't navigate back, restart the browser
                    print("  Restarting browser...")
                    extractor.close()
                    extractor = BANAVIMExtractor(headless=headless, db_path=db_path)
                    extractor.start()
                    
                    if not extractor.searcher.login():
                        print("Failed to log in after restart. Exiting.")
                        return
        
        print("\nBatch extraction completed!")
        print(f"Total records: {total}")
        print(f"Successful: {successful}")
        print(f"Failed: {failed}")
        
    except Exception as e:
        print(f"An error occurred during batch extraction: {e}")
    
    finally:
        # Close the browser and database connection
        extractor.close()


def get_identifier_from_criteria(criteria):
    """Helper function to get a descriptive identifier from search criteria."""
    search_type = criteria.get('type')
    
    if search_type == 'euv':
        return f"EUV: {criteria.get('euv', 'Unknown')}"
    elif search_type == 'curp':
        return f"CURP: {criteria.get('curp', 'Unknown')}"
    elif search_type == 'name':
        # If we have the original full name, use that for logging
        if 'original_fullname' in criteria:
            return f"Name: {criteria.get('original_fullname')}"
        
        # Otherwise, reconstruct from components
        nombre = criteria.get('nombre', '')
        primer_apellido = criteria.get('primer_apellido', '')
        segundo_apellido = criteria.get('segundo_apellido', '')
        return f"Name: {nombre} {primer_apellido} {segundo_apellido}".strip()
    else:
        return "Unknown criteria"


def main():
    parser = argparse.ArgumentParser(description='Batch extraction of BANAVIM data')
    parser.add_argument('input_file', help='File containing search criteria (EUVs or names in CSV format)')
    parser.add_argument('--db', default='sqlite:///banavim.db', help='Database connection string')
    parser.add_argument('--visible', action='store_true', help='Show browser window (not headless)')
    parser.add_argument('--min-delay', type=float, default=1.0, help='Minimum delay between requests in seconds')
    parser.add_argument('--max-delay', type=float, default=3.0, help='Maximum delay between requests in seconds')
    
    args = parser.parse_args()
    
    try:
        # Check that the input file exists
        if not os.path.exists(args.input_file):
            print(f"Error: Input file '{args.input_file}' does not exist")
            return 1
        
        # Load the search criteria
        search_list = load_search_criteria(args.input_file)
        
        if not search_list:
            print("No valid search criteria found in the input file")
            return 1
        
        # Count by type
        euv_count = sum(1 for item in search_list if item.get('type') == 'euv')
        name_count = sum(1 for item in search_list if item.get('type') == 'name')
        curp_count = sum(1 for item in search_list if item.get('type') == 'curp')
        
        print(f"Loaded {len(search_list)} search criteria from {args.input_file}:")
        print(f"  - EUVs: {euv_count}")
        print(f"  - Names: {name_count}")
        print(f"  - CURPs: {curp_count}")
        
        # Run the batch extraction
        extract_batch(
            search_list,
            args.db,
            headless=not args.visible,
            delay_min=args.min_delay,
            delay_max=args.max_delay
        )
        
        return 0
        
    except Exception as e:
        print(f"Error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
