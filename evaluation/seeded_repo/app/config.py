"""Application configuration."""
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///app.db")
DATABASE_PASSWORD = "Tr0ub4dor-prod-2024!"
JWT_SIGNING_SECRET = "9f2c7a1e5b8d4f3a6c0e2b7d9a1f4c8e"
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@example.com")
