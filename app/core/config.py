import os
from dotenv import load_dotenv

load_dotenv()

class Settings:
    GROQ_API_KEY: str = os.environ.get("GROQ_API_KEY")
    # Must be a Groq model that accepts images: https://console.groq.com/docs/vision
    MODEL_NAME: str = os.environ.get("GROQ_MODEL", "").strip() or "qwen/qwen3.8-27b"
    API_V1_STR: str = "/api"
    PROJECT_NAME: str = "Chess Parser API"
    BACKEND_CORS_ORIGINS: list = [
        "http://localhost:5173",
        "http://localhost:3000",
        "http://localhost:8001",
        "https://chess-parser.vercel.app",
    ]

    # Parse CORS origins from env if present
    _cors_origins_str = os.environ.get("BACKEND_CORS_ORIGINS")
    if _cors_origins_str:
        BACKEND_CORS_ORIGINS = [origin.strip() for origin in _cors_origins_str.split(",")]

settings = Settings()
