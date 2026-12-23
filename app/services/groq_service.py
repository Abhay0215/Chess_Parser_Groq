import groq
import json
import base64
import logging
from app.core.config import settings

logger = logging.getLogger(__name__)

# Groq refuses requests over 10 MB, and base64 makes a file a third bigger.
MAX_IMAGE_BYTES = 7 * 1024 * 1024

NOT_AN_IMAGE = "That file could not be opened as an image. Please upload a JPG or PNG photo of the scoresheet."
TOO_LARGE = "That photo is too large. Please upload one under 7 MB and 33 megapixels."
BUSY = "Too many scoresheets are being read right now. Please try again in a few minutes."
UNAVAILABLE = "Scoresheet reading is unavailable right now. Please try again later."

class ScoresheetError(Exception):
    """Reading failed. The message is safe to show to visitors."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code

def friendly_error(error: groq.APIError) -> ScoresheetError:
    """Picks what a visitor sees when Groq fails. Groq's own text can include account details."""
    text = str(error).lower()
    if isinstance(error, groq.RateLimitError):
        return ScoresheetError(429, BUSY)
    if getattr(error, "status_code", None) == 413 or "image too large" in text:
        return ScoresheetError(413, TOO_LARGE)
    if "invalid image" in text or "invalid base64" in text:
        return ScoresheetError(400, NOT_AN_IMAGE)
    return ScoresheetError(503, UNAVAILABLE)

class GroqService:
    def __init__(self):
        # Async, so waiting for Groq does not hold up other visitors.
        self.client = groq.AsyncGroq(api_key=settings.GROQ_API_KEY) if settings.GROQ_API_KEY else None

    async def extract_moves_from_image(self, image_content: bytes):
        if not self.client:
            logger.error("GROQ_API_KEY is not set")
            raise ScoresheetError(503, UNAVAILABLE)
        if len(image_content) > MAX_IMAGE_BYTES:
            raise ScoresheetError(413, TOO_LARGE)

        base64_image = base64.b64encode(image_content).decode('utf-8')
        
        try:
            completion = await self.client.chat.completions.create(
                model=settings.MODEL_NAME,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "Extract all chess moves from this scoresheet image. Return ONLY a JSON array of strings, e.g. [\"e4\", \"e5\", \"Nf3\"]. Do not include move numbers like '1.' or '2.'. Fix common OCR errors if possible."},
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:image/jpeg;base64,{base64_image}"
                                }
                            }
                        ]
                    }
                ],
                temperature=0.1,
                max_completion_tokens=1024,
                top_p=1,
                stream=False,
                stop=None
            )
            
            result = completion.choices[0].message.content
            
            # Parse JSON
            try:
                start = result.find('[')
                end = result.rfind(']') + 1
                if start != -1 and end != -1:
                    json_str = result[start:end]
                    moves = json.loads(json_str)
                else:
                    moves = result.split()
            except:
                moves = result.split()
                
            return moves, result
            
        except groq.APIError as e:
            logger.error("Groq request failed for model %s: %s", settings.MODEL_NAME, e)
            raise friendly_error(e) from e

groq_service = GroqService()
