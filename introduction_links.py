"""Public introduction routes, separate from the two dashboard roots."""

ROUTES = {"fr": "/home/", "en": "/en/home/"}


def introduction_link(language):
    action = "Découvrir" if language == "fr" else "Explore"
    return f'<a href="{ROUTES[language]}">{action} France 2027 Signal Lab →</a>'
