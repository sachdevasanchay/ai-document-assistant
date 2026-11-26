import os
from google import genai
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    raise ValueError("GEMINI_API_KEY not found in .env file")

client = genai.Client(api_key=api_key)

# Set GEMINI_MODEL in your .env / Render environment to a model
# that exists in your Google AI Studio.
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")


def generate_answer(question, search_results):

    if not search_results:
        return "I could not find relevant information in the PDF."

    context = ""
    for result in search_results:
        context += f"\n[Page {result['page']}]\n{result['text']}\n"

    prompt = f"""
You are a helpful AI document assistant.

Answer the user's question using ONLY the document context below.

Rules:
1. Use only information in the document context.
2. Do not invent dates, names, numbers, or facts.
3. If the answer is not in the context, reply exactly:
   "I could not find this information in the provided PDF context."
4. Mention the page like this: [Page 3]. Only cite pages that support your answer.
5. If the question asks for a summary, summarize the context given.
6. Keep the answer clear and easy to understand.

DOCUMENT CONTEXT:
{context}

USER QUESTION:
{question}

ANSWER:
"""

    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt
        )
    except Exception as error:
        print("Gemini error:", error)
        raise RuntimeError(f"AI model error: {error}")

    if not response or not response.text:
        return "I couldn't generate an answer. Please try again."

    return response.text.strip()
