"""Where things are on the screen, for a press: kept per image in places.json, as levels.json keeps the reference
level, because a place is the image's layout and not the rig's to guess. "any" holds for every image that has no
entry of its own. A place nobody has kept is None, and the case that needs it is NOT_RUN and says which."""
import json
import os

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "places.json")


def where(image, key, path=FILE):
    """(x, y) of key on that image's display, or None."""
    try:
        with open(path) as f:
            kept = json.load(f)
    except (OSError, ValueError):
        return None
    for name in (image, "any"):
        at = kept.get(name, {}).get(key) if name else None
        if isinstance(at, list) and len(at) == 2 and all(isinstance(v, int) for v in at):
            return tuple(at)
    return None


def image_of(target):
    image = getattr(target, "image", None)
    return image.get("name") if isinstance(image, dict) else None
