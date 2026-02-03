import json
import re
from pathlib import Path
import pdfplumber
import logging

# Setup basic logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def is_section_header(line: str) -> bool:
    """
    Determines if a line is likely a section header.
    - All uppercase
    - More than one word (or a single word longer than 5 chars)
    - Not a table header (e.g., avoids "PARAMETER VALUE")
    """
    line = line.strip()
    return (
        line.isupper() and
        (len(line.split()) > 1 or len(line) > 5) and
        len(line) < 50 and # Avoid long uppercase sentences
        "VALUE" not in line and "OBSERVATION" not in line # Filter out known table headers
    )

def clean_key(text: str) -> str:
    """Cleans text to be used as a JSON key."""
    if not text:
        return "unnamed"
    # Remove colons, and extra whitespace, then convert to snake_case
    text = re.sub(r'[:\-\d\.]', '', text).strip()
    return text.lower().replace(" ", "_")

def extract_schema_from_pdf(pdf_path: Path) -> dict:
    """
    Analyzes the structure of a template PDF to generate a canonical JSON schema.
    This version uses more robust methods for identifying sections and tables.
    """
    logging.info(f"Starting schema discovery from '{pdf_path}'...")
    
    schema = {
        "title": "Health and Wellness Guide",
        "description": "A guide to track and manage personal health and wellness goals.",
        "type": "object",
        "properties": {},
        "required": []
    }
    properties = {}

    # Known fields from the first page
    known_fields = {
        "client_name": "Client Name:",
        "date": "Date:",
        "overall_goal": "Overall Goal for this Session:",
        "session_focus": "Session Focus:",
    }

    try:
        with pdfplumber.open(pdf_path) as pdf:
            full_text = ""
            for page in pdf.pages:
                # Setting a larger x_tolerance can help with slightly misaligned columns
                page_text = page.extract_text(x_tolerance=3) 
                if page_text:
                    full_text += page_text + "\n"

            # --- Extract known simple fields ---
            logging.info("Extracting known key-value fields...")
            for key, text_label in known_fields.items():
                match = re.search(f"{re.escape(text_label)}(.*)", full_text)
                if match:
                    properties[key] = {"type": "string", "description": text_label[:-1]}
                    logging.info(f"Found simple field: '{key}'")
            
            # --- Extract sections and tables ---
            logging.info("Extracting sections and tables...")
            for page_num, page in enumerate(pdf.pages):
                logging.info(f"Processing Page {page_num + 1}...")
                
                # --- Table Extraction using find_tables and extract ---
                table_settings = {
                    "vertical_strategy": "lines",
                    "horizontal_strategy": "text",
                    "snap_tolerance": 4,
                }
                found_tables = page.find_tables(table_settings)
                
                if found_tables:
                    for i, table in enumerate(found_tables):
                        # Get table title from text just above the table's bounding box
                        table_bbox = table.bbox
                        # Crop a region 20px above the table to look for a title
                        title_bbox = (page.bbox[0], table_bbox[1] - 20, page.bbox[2], table_bbox[1])
                        # Filter the words to get only those within the title search box
                        title_words = page.filter(lambda obj: obj["y0"] > title_bbox[1] and obj["y1"] < title_bbox[3])
                        table_title_text = title_words.extract_text().strip().split('\n')[-1] if title_words else ""

                        table_data = table.extract()

                        if not table_data or len(table_data) < 2:
                            continue # Skip empty or header-only tables

                        header = [clean_key(h) for h in table_data[0] if h]
                        
                        # Use title if available, otherwise generate a name
                        if table_title_text and len(table_title_text) > 5:
                             table_key = clean_key(table_title_text)
                        else:
                             table_key = f"table_{page_num+1}_{i+1}"
                        
                        if header and "unnamed" not in header[0]:
                            logging.info(f"Found table: '{table_key}' with headers: {header}")
                            properties[table_key] = {
                                "type": "array",
                                "description": f"Data from table '{table_title_text or table_key}'",
                                "items": {
                                    "type": "object",
                                    "properties": {h: {"type": "string"} for h in header},
                                }
                            }

                # --- Section / Free Text Extraction based on headers ---
                lines = page.extract_text(x_tolerance=2, y_tolerance=2).split('\n')
                for line in lines:
                    if is_section_header(line):
                        section_key = clean_key(line)
                        if section_key not in properties:
                            logging.info(f"Found section: '{section_key}'")
                            properties[section_key] = {
                                "type": "string", # Assume free-text content for sections
                                "description": f"Content under section '{line.strip()}'"
                            }
                            
    except Exception as e:
        logging.error(f"An error occurred during PDF processing: {e}", exc_info=True)
        return {}

    schema["properties"] = properties
    schema["required"] = list(properties.keys()) # Make all discovered top-level items required
    
    logging.info("Schema discovery complete.")
    return schema

def main():
    """Main function to run the schema discovery process."""
    input_pdf_path = Path("input_pdfs/Health and wellness guide example.pdf")
    output_schema_path = Path("output_data/canonical_schema.json")

    if not input_pdf_path.exists():
        logging.critical(f"Error: Input PDF not found at '{input_pdf_path}'")
        return

    canonical_schema = extract_schema_from_pdf(input_pdf_path)

    if canonical_schema:
        try:
            with open(output_schema_path, "w") as f:
                json.dump(canonical_schema, f, indent=4)
            logging.info(f"Successfully generated and saved schema to '{output_schema_path}'")
        except IOError as e:
            logging.error(f"Error saving schema to file: {e}")

if __name__ == "__main__":
    main()
