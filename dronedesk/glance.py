"""Reacts to what's on screen (docs/IDEAS_PLAN.md item 10), from window titles only: no screenshot, nothing kept.

`kind_of(title)` says whether the window in front is a game or a video; the assistant asks a few times a minute and
forgets the title at once. How often anything is said is decided by the hidden-events gate (hidden.Hidden.glance).
"""

from __future__ import annotations

import re

# Games whose window title starts with their name (the game's own window, not a web page about it).
GAMES = (
    "minecraft", "dota 2", "counter-strike", "cs2", "valorant", "league of legends", "fortnite", "genshin impact",
    "roblox", "grand theft auto", "cyberpunk 2077", "elden ring", "overwatch", "apex legends", "terraria",
    "stardew valley", "hollow knight", "baldur's gate", "the witcher", "rocket league", "pubg", "warframe",
    "world of warcraft", "hearthstone", "osu!", "geometry dash", "among us", "fall guys", "palworld", "honkai",
    "zenless zone zero", "marvel rivals", "deadlock", "path of exile", "destiny 2", "team fortress 2", "left 4 dead",
    "half-life", "portal 2", "subnautica", "the sims", "factorio", "rimworld", "slay the spire", "hades",
)
# Players and sites where a video plays; for the sites, a title with something before the site's name (a video, not
# the home page).
_PLAYERS = re.compile(r"vlc media player$|^кино и тв|^movies & tv|potplayer|mpc-hc|mpc-be| - mpv$|^media player$|"
                      r"windows media player", re.IGNORECASE)
_SITES = re.compile(r"\S.* [-–—|] (?:youtube|netflix|twitch|кинопоиск|okko|ivi|rutube|vk видео|kinopoisk|"
                    r"prime video|disney\+|crunchyroll)\b", re.IGNORECASE)
_BROWSER = re.compile(r"[-–—] (?:google chrome|mozilla firefox|microsoft\u200b? edge|opera|brave|yandex|яндекс браузер)$",
                      re.IGNORECASE)


def kind_of(title: str) -> str:
    """"game", "video" or ""."""
    title = (title or "").strip()
    if not title or len(title) > 300:
        return ""
    lowered = title.lower()
    if _SITES.search(title) or _PLAYERS.search(title):
        return "video"
    if _BROWSER.search(title):
        return ""  # a page about a game is not the game
    if any(lowered.startswith(name) for name in GAMES):
        return "game"
    return ""
