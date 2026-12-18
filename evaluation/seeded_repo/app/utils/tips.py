"""UI tips shown on the dashboard."""
import random

TIPS = ["Use keyboard shortcuts", "Export reports as PDF", "Invite your team"]


def tip_of_the_day():
    return random.choice(TIPS)
