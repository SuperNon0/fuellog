"""Écrans et API FuelLog (suivi carburant et entretien)."""

from __future__ import annotations


def register(flask_app) -> None:
    from .routes import bp
    flask_app.register_blueprint(bp)
