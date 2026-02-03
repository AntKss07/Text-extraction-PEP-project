import json
import re
from pathlib import Path
import logging
from collections import defaultdict

# Setup basic logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def get_all_blocks(raw_data: dict) -> list:
    """Flattens all blocks from all pages into a single list."""
    all_blocks = []
    for page in raw_data.get('pages', []):
        for block in page['blocks']:
            # Add page_number to each block for context
            block['page_number'] = page['page_number']
            all_blocks.append(block)
    return all_blocks

def find_block_near(start_block: dict, all_blocks: list, direction='right', max_distance=300) -> dict | None:
    """
    Finds the closest block in a specific direction.
    - 'right': looks for a block on the same vertical line (+/- tolerance) and to the right.
    """
    if not start_block:
        return None
        
    start_y_center = (start_block['bbox'][1] + start_block['bbox'][3]) / 2
    start_x1 = start_block['bbox'][2]

    candidates = []
    for block in all_blocks:
        if block == start_block:
            continue
        
        block_y_center = (block['bbox'][1] + block['bbox'][3]) / 2
        block_x0 = block['bbox'][0]
        
        # Check if vertically aligned and to the right
        if direction == 'right' and abs(start_y_center - block_y_center) < 10 and block_x0 > start_x1:
            distance = block_x0 - start_x1
            if distance < max_distance:
                candidates.append((distance, block))
    
    return min(candidates, key=lambda x: x[0])[1] if candidates else None

def find_text_by_label(label: str, all_blocks: list) -> str:
    """Finds text associated with a label, likely to its right."""
    label_pattern = re.compile(r'\b' + re.escape(label) + r'\b', re.IGNORECASE)
    
    for block in all_blocks:
        if label_pattern.search(block['text']):
            # 1. Check for value on the same line
            match_on_line = re.search(r'\b' + re.escape(label) + r'[:\s]+(.+)', block['text'], re.IGNORECASE)
            if match_on_line and match_on_line.group(1).strip():
                return match_on_line.group(1).strip()
            
            # 2. Check for value in a nearby block
            value_block = find_block_near(block, all_blocks, direction='right')
            if value_block:
                return value_block['text']
    return ""

def find_text_in_section(all_blocks: list, start_header: str, end_headers: list[str]) -> str:
    """Extracts text between a start header and a list of possible end headers."""
    content = []
    capturing = False
    start_pattern = re.compile(start_header, re.IGNORECASE)
    end_patterns = [re.compile(eh, re.IGNORECASE) for eh in end_headers]

    for block in all_blocks:
        # If we are not capturing, look for the start header
        if not capturing and start_pattern.search(block['text']):
            capturing = True
            # Optional: capture text on the same line as the header if any
            line_content = re.sub(start_pattern, '', block['text']).strip()
            if line_content:
                content.append(line_content)
            continue
        
        if capturing:
            # Check if we've hit an end header
            if any(ep.search(block['text']) for ep in end_patterns):
                capturing = False
                break # Stop capturing
            
            content.append(block['text'])
            
    return "\n".join(content).strip()

def extract_table_with_coords(all_blocks: list, header_keywords: list[str], stop_keywords: list[str]) -> list:
    """
    Extracts table data using coordinate-based column mapping.
    """
    header_blocks = {}
    header_y = 0
    
    # 1. Find header blocks and their y-coordinate
    for keyword in header_keywords:
        pattern = re.compile(r'\b' + re.escape(keyword) + r'\b', re.IGNORECASE)
        for block in all_blocks:
            if pattern.search(block['text']):
                header_blocks[keyword] = block
                header_y = (block['bbox'][1] + block['bbox'][3]) / 2
                break # Assume first match is the header
    
    if not header_blocks or len(header_blocks) < len(header_keywords):
        logging.warning(f"Could not find all headers for table starting with {header_keywords[0]}")
        return []

    logging.info(f"Found headers for '{header_keywords[0]}' table at y-pos ~{header_y:.2f}")

    # 2. Define column boundaries from header x-coordinates
    sorted_headers = sorted(header_blocks.values(), key=lambda b: b['bbox'][0])
    columns = [{"name": clean_key(h['text']), "x0": h['bbox'][0], "x1": h['bbox'][2]} for h in sorted_headers]
    
    # 3. Find all blocks that belong to the table content
    table_blocks = []
    capturing = False
    start_y = header_y + 10 # Start capturing below the header line
    stop_patterns = [re.compile(sk, re.IGNORECASE) for sk in stop_keywords]

    for block in all_blocks:
        block_y = (block['bbox'][1] + block['bbox'][3]) / 2
        if block_y > start_y:
             capturing = True
        
        if capturing:
            if any(sp.search(block['text']) for sp in stop_patterns):
                break
            table_blocks.append(block)

    # 4. Group blocks by row (using y-coordinate) and assign to columns
    rows = defaultdict(dict)
    for block in table_blocks:
        y_center = (block['bbox'][1] + block['bbox'][3]) / 2
        x_center = (block['bbox'][0] + block['bbox'][2]) / 2
        
        # Find which column this block belongs to
        assigned_col = None
        for col in columns:
            if col['x0'] <= x_center < (col['x1'] + 50): # Add tolerance
                assigned_col = col['name']
                break
        
        if assigned_col:
            # Using int(y_center) to group lines that are very close vertically
            row_key = int(y_center / 10) * 10 # Group by y-coord in 10px bands
            if assigned_col in rows[row_key]:
                 rows[row_key][assigned_col] += " " + block['text'] # Append if cell is split
            else:
                 rows[row_key][assigned_col] = block['text']

    # 5. Convert defaultdict to a list of objects
    result_list = [row_dict for row_dict in rows.values() if row_dict]
    logging.info(f"Extracted {len(result_list)} rows for table '{header_keywords[0]}'")
    return result_list

def clean_key(text: str) -> str:
    """Cleans text to be used as a JSON key."""
    return re.sub(r'[^a-zA-Z0-9_]', '', text.lower().replace(" ", "_"))

def map_content_to_schema(raw_data: dict, schema: dict) -> dict:
    logging.info("Starting semantic mapping with coordinate-based rules...")
    mapped_data = {}
    all_blocks = get_all_blocks(raw_data)

    # Rule-based mapping
    mapped_data['client_name'] = find_text_by_label("Client Name", all_blocks)
    mapped_data['date'] = find_text_by_label("Date", all_blocks)
    
    mapped_data['clinical_summary'] = find_text_in_section(all_blocks, "clinical summary", ["functional medicine", "modifiable lifestyles"])
    mapped_data['functional_medicine_approach'] = find_text_in_section(all_blocks, "functional medicine approach", ["physical exam", "vital signs"])
    
    # Using more specific headers and stop words
    mapped_data['primary_health_goals'] = extract_table_with_coords(all_blocks, 
        header_keywords=["Health Goals", "Why is this important?"],
        stop_keywords=["Section 2", "Results and Findings"])
        
    mapped_data['key_actions'] = extract_table_with_coords(all_blocks,
        header_keywords=["KEY RESULTS", "KEY ACTIONS", "FREQUENCY"],
        stop_keywords=["Section 4", "Action Plan"])
        
    mapped_data['progress_metrics'] = extract_table_with_coords(all_blocks,
        header_keywords=["METRICS", "CURRENT", "3-MONTH", "6-MONTH"],
        stop_keywords=["Section 5", "Complimentary Labs"])

    logging.info("Semantic mapping complete.")
    return mapped_data

def main():
    raw_content_path = Path("output_data/raw_content.json")
    schema_path = Path("output_data/canonical_schema.json")
    mapped_data_path = Path("output_data/mapped_data.json")

    if not raw_content_path.exists() or not schema_path.exists():
        logging.critical("Raw content or schema file not found. Run previous steps first.")
        return

    with open(raw_content_path, "r") as f: raw_data = json.load(f)
    with open(schema_path, "r") as f: schema = json.load(f)

    mapped_content = map_content_to_schema(raw_data, schema)

    # Step 4: Basic Validation
    logging.info("Performing basic validation...")
    required_fields = schema.get("required", [])
    for field in required_fields:
        if not mapped_content.get(field):
            logging.warning(f"Validation: Required field '{field}' is missing or empty.")

    with open(mapped_data_path, "w") as f:
        json.dump(mapped_content, f, indent=4)
    logging.info(f"Successfully saved mapped data to '{mapped_data_path}'")

if __name__ == "__main__":
    main()