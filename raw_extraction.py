import json
from pathlib import Path
import pdfplumber
import logging

# Setup basic logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def extract_raw_text(pdf_path: Path) -> dict:
    """
    Extracts raw text and structural information from any PDF.

    Args:
        pdf_path: The path to the PDF file.

    Returns:
        A dictionary containing the extracted content structured by pages and blocks.
    """
    logging.info(f"Starting raw text extraction from '{pdf_path}'...")
    
    if not pdf_path.exists():
        logging.critical(f"Input PDF not found at '{pdf_path}'")
        return {}

    raw_data = {
        "file_name": pdf_path.name,
        "total_pages": 0,
        "pages": []
    }

    try:
        with pdfplumber.open(pdf_path) as pdf:
            raw_data["total_pages"] = len(pdf.pages)
            
            for i, page in enumerate(pdf.pages):
                logging.info(f"Processing Page {i + 1}...")
                
                # Extract words to get detailed positional data
                words = page.extract_words(x_tolerance=2, y_tolerance=2, keep_blank_chars=False)
                
                if not words:
                    logging.warning(f"No words found on Page {i + 1}.")
                    continue
                
                blocks = []
                # Use 'top' which is equivalent to y0
                current_top = words[0]['top']
                current_block = []

                for word in words:
                    # If the word starts on a new line (top is different), save the old block
                    if abs(word['top'] - current_top) > 4: # Tolerance for slight vertical shifts
                        if current_block:
                            # Join words into a single text string for the block
                            block_text = " ".join(w['text'] for w in current_block)
                            # Bounding box for the entire block
                            block_bbox = (
                                min(w['x0'] for w in current_block),
                                min(w['top'] for w in current_block),
                                max(w['x1'] for w in current_block),
                                max(w['bottom'] for w in current_block)
                            )
                            blocks.append({
                                "text": block_text,
                                "bbox": [round(v, 2) for v in block_bbox]
                            })
                        current_block = []
                        current_top = word['top']
                    
                    current_block.append(word)

                # Add the last block
                if current_block:
                    block_text = " ".join(w['text'] for w in current_block)
                    block_bbox = (
                        min(w['x0'] for w in current_block),
                        min(w['top'] for w in current_block),
                        max(w['x1'] for w in current_block),
                        max(w['bottom'] for w in current_block)
                    )
                    blocks.append({
                        "text": block_text,
                        "bbox": [round(v, 2) for v in block_bbox]
                    })
                
                raw_data["pages"].append({
                    "page_number": i + 1,
                    "block_count": len(blocks),
                    "blocks": blocks
                })

    except Exception as e:
        logging.error(f"An error occurred during raw PDF extraction: {e}", exc_info=True)
        return {}

    logging.info("Raw text extraction complete.")
    return raw_data

def main():
    """Main function to run the raw extraction process."""
    # We use the "filled" guide as our "unknown" PDF for this example.
    input_pdf_path = Path("input_pdfs/filled_HEALTH AND WELLNESS GUIDE - Fillable Guide 1.pdf")
    output_json_path = Path("output_data/raw_content.json")

    raw_content = extract_raw_text(input_pdf_path)

    if raw_content:
        try:
            with open(output_json_path, "w") as f:
                json.dump(raw_content, f, indent=4)
            logging.info(f"Successfully saved raw content to '{output_json_path}'")
        except IOError as e:
            logging.error(f"Error saving raw content to file: {e}")

if __name__ == "__main__":
    main()