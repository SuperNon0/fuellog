"""Réglages de gunicorn, lus tout seuls au démarrage (le service lance déjà deux processus).

Quatre demandes à la fois par processus : pendant que l'une attend un service extérieur (prix de
l'État, OpenStreetMap), les autres pages répondent quand même.
"""
threads = 4
