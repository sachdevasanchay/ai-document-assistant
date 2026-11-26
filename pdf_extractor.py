import shutil
from io import BytesIO

from pypdf import PdfReader
import fitz
import pytesseract
from PIL import Image

TESSERACT_PATH = shutil.which("tesseract")
TESSERACT_AVAILABLE = TESSERACT_PATH is not None

if TESSERACT_AVAILABLE:
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH
else:
    print("WARNING: tesseract not found, OCR is disabled")


def ocr_page(page):
    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
    image = Image.open(BytesIO(pix.tobytes("png")))
    return pytesseract.image_to_string(image)


def extract_pdf_text(file_path):
    try:
        if hasattr(file_path, "getvalue"):
            doc = fitz.open(stream=file_path.getvalue(), filetype="pdf")
        else:
            doc = fitz.open(file_path)
    except Exception as error:
        print("Error opening PDF:", error)
        return None

    pages = []
    print("Total pages:", len(doc))

    for page_number, page in enumerate(doc, start=1):
        try:
            text = page.get_text("text") or ""

            # Scanned page: almost no real text -> OCR the whole page
            if len(text.strip()) < 50 and TESSERACT_AVAILABLE:
                print(f"Page {page_number}: using OCR")
                text += "\n" + ocr_page(page)

            print(f"Page {page_number}: {len(text.strip())} characters")

            if text.strip():
                pages.append({"page": page_number, "text": text})

        except Exception as error:
            print(f"Page {page_number} failed:", error)
            continue  # skip bad page, keep the rest

    doc.close()
    return pages or None


if __name__ == "__main__":
    pages = extract_pdf_text("sample.pdf")
    if pages:
        print(pages[0]["text"][:1000])
    else:
        print("No readable text found.")
