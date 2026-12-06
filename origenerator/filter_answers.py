from __future__ import annotations

from shared_ui.message_shape import WARNING

ANSWERED_IN_WORDS = ("favorites", "favorites_on", "favorites_off",
                     "enhanced", "enhanced_on", "enhanced_off")


def answer_the_favorites_filter(slideshow, on: bool) -> None:
    slideshow.set_favorites_filter(on)
    slideshow.note_voice_command("Favorites on" if on else "Favorites off")


def answer_the_enhanced_filter(slideshow, on: bool) -> None:
    if not on:
        slideshow.set_enhanced_filter(False)
        slideshow.note_voice_command("Enhanceds off")
    elif slideshow.set_enhanced_filter(True) or slideshow.hud_enhanced_filter:
        slideshow.note_voice_command(f"Enhanceds — {slideshow.pass_size()} to play")
    else:
        slideshow.note_voice_command("nothing here is enhanced", kind=WARNING)
