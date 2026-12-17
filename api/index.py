"""Vercel serverless entry: exposes the FastAPI app.

Vercel's Python runtime imports this module and serves `app` for every route
matched by vercel.json (all /api/* paths + the pages). The static frontend is
served by Vercel's CDN from public/ (also configured in vercel.json).
"""
from app.main import app  # noqa: F401
