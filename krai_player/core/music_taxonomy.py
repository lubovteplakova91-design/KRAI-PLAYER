"""Extensible genre and mood vocabulary for music discovery.

Values are search tags, not claims that every provider has verified a track's
genre or mood. Provider metadata and algorithmic guesses must remain distinct.
"""
from __future__ import annotations

GENRE_TREE = {
    "Русский шансон": ["городской романс", "эстрадный шансон", "блатная песня"],
    "Дворовая песня": ["дворовая лирика", "песни под гитару"],
    "Авторская песня": ["бард", "акустическая авторская песня"],
    "Русский рэп": ["андеграунд рэп", "трэп", "баттл-рэп"],
    "Hip-Hop": ["boom bap", "conscious hip-hop", "instrumental hip-hop"],
    "Trap": ["melodic trap", "drill", "cloud rap"],
    "Dark Rap": ["horrorcore", "dark trap"],
    "Pop": ["synth-pop", "dance-pop", "indie pop"],
    "Rock": ["classic rock", "hard rock", "punk rock"],
    "Alternative": ["alternative rock", "grunge", "post-punk"],
    "Electronic": ["electronica", "downtempo", "breakbeat"],
    "Deep House": ["organic house", "melodic house"],
    "Techno": ["minimal techno", "industrial techno"],
    "Trance": ["progressive trance", "psytrance"],
    "Drum and Bass": ["liquid funk", "neurofunk", "jungle"],
    "Ambient": ["dark ambient", "space ambient", "drone"],
    "Jazz": ["bebop", "smooth jazz", "jazz fusion"],
    "Blues": ["delta blues", "electric blues"],
    "Metal": ["heavy metal", "death metal", "black metal", "power metal"],
    "Folk": ["traditional folk", "folk rock", "world music"],
    "Classical": ["baroque", "romantic", "modern classical"],
    "Reggae": ["roots reggae", "dub", "dancehall"],
    "R&B": ["contemporary R&B", "neo soul"],
    "Soul": ["classic soul", "funk", "motown"],
    "Indie": ["indie rock", "indie folk"],
    "Lo-Fi": ["lo-fi hip-hop", "chillhop"],
    "Instrumental": ["piano", "guitar instrumental", "orchestral"],
    "Soundtracks": ["film score", "game soundtrack", "anime soundtrack"],
}

MOOD_TAGS = {
    "Грустная музыка": "sad",
    "Романтическая": "romantic",
    "Ностальгическая": "nostalgia",
    "Энергичная": "energetic",
    "Танцевальная": "dance",
    "Спокойная": "calm",
    "Мрачная": "dark",
    "Агрессивная": "aggressive",
    "Мотивирующая": "motivational",
    "Расслабляющая": "relax",
    "Ночная музыка": "night",
    "Музыка для дороги": "road trip",
}


def genre_names(custom_genres: list[str] | None = None) -> list[str]:
    names = list(GENRE_TREE)
    for name in custom_genres or []:
        normalized = str(name or "").strip()
        if normalized and normalized.casefold() not in {x.casefold() for x in names}:
            names.append(normalized)
    return names


def genre_tags(name: str) -> list[str]:
    value = str(name or "").strip()
    return list(GENRE_TREE.get(value, [value] if value else []))


def add_custom_genre(custom_genres: list[str], name: str) -> list[str]:
    value = str(name or "").strip()
    if not value:
        return list(custom_genres or [])
    result = list(custom_genres or [])
    if value.casefold() not in {item.casefold() for item in result} and value.casefold() not in {
        item.casefold() for item in GENRE_TREE
    }:
        result.append(value)
    return result
