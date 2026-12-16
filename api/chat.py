"""Vercel function for POST /api/chat."""

from app.vercel import ChatHandler


class handler(ChatHandler):
    pass
