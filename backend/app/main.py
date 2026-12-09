"""ASGI entry point for HonorCoach."""

from .api import create_app

app = create_app()
