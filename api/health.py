"""Vercel function for GET /api/health."""

from app.vercel import HealthHandler


class handler(HealthHandler):
    pass
