import re


def split_text_into_chunks(pages, chunk_size=1000, overlap=150):
    chunks = []
    min_length = chunk_size // 2

    for page in pages:
        text = page["text"]
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()

        start = 0
        length = len(text)

        while start < length:
            end = min(start + chunk_size, length)

            # Prefer to cut at a line break or space, not in the middle of a word
            if end < length:
                cut = text.rfind("\n", start + min_length, end)

                if cut == -1:
                    cut = text.rfind(" ", start + min_length, end)

                if cut != -1:
                    end = cut

            chunk = text[start:end].strip()

            if chunk:
                chunks.append({
                    "page": page["page"],
                    "text": chunk
                })

            if end >= length:
                break

            start = max(end - overlap, start + 1)

    return chunks


if __name__ == "__main__":
    from pdf_extractor import extract_pdf_text

    pages = extract_pdf_text("sample.pdf")

    if pages:
        chunks = split_text_into_chunks(pages)
        print("Total chunks created:", len(chunks))

        for index, chunk in enumerate(chunks[:5], start=1):
            print(f"\nChunk {index} | Page {chunk['page']}")
            print(chunk["text"][:150])