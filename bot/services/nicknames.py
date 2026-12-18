"""Display-name nicknames. No chat history, external calls or shared member state."""

from __future__ import annotations

from collections.abc import Iterable
from hashlib import blake2s
import re
import unicodedata

STYLES = {
    "soft": ("Cozy", "Sweet names and little terms of endearment"),
    "cool": ("Cool", "Short aliases, music and street style"),
    "fantasy": ("Fantasy", "Storybook names and guild titles"),
    "playful": ("Playful", "Friendly teasing and inside jokes"),
}

# The first suggestions are meant to sound natural when addressing someone.
# Exact matches only. Never cut an arbitrary name in half to make a pet name.
ALIASES = {
    "haru": ("Haru-chan", "Haru Bun", "Haru Spring", "Haruru", "Haruniverse"),
    "harshit": ("Harsh", "Harshu", "Harshie"),
    "ruru": ("Ru", "Ru Bear", "Ruru Roo", "Ruruberry", "Ruru Roulette"),
    "ayaya": ("Aya", "Yaya", "Aya Bee", "Ayayaverse"),
    "hana": ("Hani", "Hana-chan", "Hana Bloom"),
    "nero": ("Nero Noir", "Ro", "Nero Nightfall"),
    "yuki": ("Yuyu", "Yuki Snow", "Yuki-mochi"),
    "luna": ("Lu", "Lulu", "Luna Belle", "Lunabloom"),
    "lily": ("Lil", "Lils", "Lily Pad"),
    "alexander": ("Alex", "Xander", "Lex"),
    "alexandra": ("Alex", "Lexi", "Andie"),
    "alex": ("Lex", "Lexi", "Ally"),
    "catherine": ("Cate", "Cathy", "Kit"),
    "charlotte": ("Charlie", "Lottie", "Char"),
    "elizabeth": ("Liz", "Ellie", "Beth", "Lizzie"),
    "isabella": ("Izzy", "Bella", "Isa"),
    "oliver": ("Ollie", "Oli"),
    "samuel": ("Sam", "Sammy"),
    "samantha": ("Sam", "Sammy"),
    "daniel": ("Danny", "Dan"),
    "michael": ("Mikey", "Mike"),
    "sakura": ("Saku", "Sakura Bloom"),
    "priyanka": ("Pri", "Piya", "Priya"),
    "aditya": ("Adi", "Addu"),
    "ananya": ("Anu", "Anya"),
    "krishna": ("Krish", "Kishu"),
    "sam": ("Sammy", "Sammie", "Samwise"),
    "max": ("Maxie", "Maxwell", "Max Power"),
    "kai": ("Kiki", "Kaiju"),
    "leo": ("Lee", "Lio", "Leo Cub"),
    "mia": ("Mimi", "Mia Belle"),
    "mika": ("Miki", "Mimi", "Mika Moon"),
    "aria": ("Ari", "Ria", "Aria Song"),
    "akira": ("Aki", "Kira", "Akira Dawn"),
    "neha": ("Nehu", "Neh", "Neha Bee"),
    "rohan": ("Ro", "Rohi", "Roro"),
    "rahul": ("Rah", "Rahu"),
    "arjun": ("AJ", "Jun", "Arju"),
    "anushka": ("Anu", "Nush", "Nushie"),
    "ishaan": ("Ish", "Shaan", "Ishu"),
    "priya": ("Pri", "Pia", "Priyu"),
    "sophie": ("Soph", "Fifi", "Soso"),
    "james": ("Jamie", "Jay", "Jem"),
    "emma": ("Em", "Emmy", "Emmie"),
    "noah": ("Noey", "Nono"),
    "joseph": ("Joe", "Joey", "Jo"),
    "siddharth": ("Sid", "Siddhu"),
}

# Keep recognisable wordplay at the front of each style for familiar handles.
SIGNATURES = {
    "harshit": ("Harshu", "Harsh", "Harsh the Bold", "Harsh Reality"),
    "hana": ("Hani", "Hana Bloom", "Hanami", "Hanagram"),
    "meyaya": ("Meya", "Yaya FM", "Meya Starlight", "Meyaya Papaya"),
    "kai": ("Kiki", "Kairo", "Kai of the Tides", "Kaiju"),
    "alex": ("Lex", "A. Lex", "Lex the Brave", "Alextra"),
    "catherine": ("Kit", "Cate", "Lady Kit", "Caterpillar"),
    "yuki": ("Yuyu", "Frost", "Snowdrop", "Yukulele"),
    "max": ("Maxie", "Max Power", "Maximus", "Max Volume"),
    "leo": ("Leo Cub", "Leon", "Lionheart", "Leo on the Loose"),
    "sakura": ("Saku", "Cherry", "Petal Knight", "Sakura Soda"),
    "aria": ("Ari", "Aria Live", "Siren Song", "Aria on Air"),
    "mint": ("Minty", "Ice Mint", "Silvermint", "Mint Condition"),
    "cloud": ("Cloudlet", "Cirrus", "Stormweaver", "Cloud Nine"),
    "ghost": ("Boo", "Spectre", "Wisp", "Ghost Toast"),
    "coffee": ("Bean", "Cold Brew", "Mocha Mage", "Espresso Yourself"),
    "haru": ("Haruru", "Haru FM", "Haru of Spring", "Haruniverse"),
    "ruru": ("Roo", "Ruru Rush", "Rune of Ru", "Ruru Roulette"),
    "ayaya": ("Yaya", "Aya Ace", "Aya of the Dawn", "Ayayaclysm"),
    "nero": ("Nero Bear", "Nero Noir", "Nero Nightfall", "Nero Zero"),
    "luna": ("Lulu", "Lunar", "Lunabloom", "Luna Tuna"),
    "mooncat": ("Moonpaw", "Lynx", "Moonwhisker", "Purradox"),
    "shadowwolf": ("Wolfie", "Greyfang", "Shadowfang", "Howler"),
    "starboy": ("Starry", "Starman", "Starborn", "Space Cadet"),
    "sunflower": ("Sunny", "Sol", "Sunpetal", "Sunny Side"),
    "midnight": ("Middy", "Midnight Blue", "Nightshade", "Midnight Snack"),
}

# A matching word contributes one option to each style, in STYLES order.
THEMES = {
    "cat kitty kitten neko meow": ("Mittens", "Nine Lives", "Moonwhisker", "Purrfessor"),
    "dog puppy pup": ("Paws", "Scout", "Houndkeeper", "Bark Twain"),
    "fox kitsune": ("Kit", "Redtail", "Foxfire", "Sly Fox"),
    "bunny rabbit bun": ("Bun Bun", "Quickstep", "Moon Rabbit", "Hopscotch"),
    "wolf wolves": ("Cub", "Greyfang", "Frostwolf", "Howler"),
    "bear panda": ("Honeybear", "Kodiak", "Ursa", "Snack Bear"),
    "bird crow raven": ("Pip", "Blackbird", "Stormwing", "Birdie"),
    "cookie biscuit crumb": ("Cookie Dough", "Crumble", "Sugarplum", "Cookie Thief"),
    "coffee latte mocha": ("Cocoa", "Cold Brew", "Brewmaster", "Double Shot"),
    "tea matcha chai": ("Teacup", "Jasmine", "Mistleaf", "Tea Spiller"),
    "peach cherry berry strawberry": ("Peaches", "Cherry Pop", "Wildberry", "Jam Jar"),
    "moon luna lunar": ("Moonbeam", "Eclipse", "Moonlit", "Moon Pie"),
    "star nova astro galaxy": ("Stardust", "Supernova", "Starweaver", "Space Cadet"),
    "sun solar sunny": ("Sunbeam", "Daybreak", "Sunspire", "Sunny Side"),
    "ghost spirit phantom": ("Boo", "Spectre", "Wisp", "Ghostwriter"),
    "dark shadow night midnight": ("Nightlight", "Noir", "Nightshade", "Night Owl"),
    "angel heaven halo": ("Dove", "Halo", "Seraph", "Angel Trouble"),
    "demon devil hell": ("Ember", "Inferno", "Hellfire", "Little Imp"),
    "king queen royal prince princess": ("Crown Jewel", "Reign", "Crownkeeper", "Your Highness"),
    "sleep sleepy dream yawn": ("Pillow", "REM", "Dreamkeeper", "Nap Captain"),
    "snow ice frost winter": ("Snowdrop", "Glacier", "Frostfall", "Snowball"),
    "rain storm cloud thunder": ("Raindrop", "Tempest", "Cloudwalker", "Raincheck"),
    "ocean sea wave aqua": ("Pearl", "Riptide", "Tidecaller", "Splash"),
    "fire flame blaze phoenix": ("Spark", "Wildfire", "Ashwing", "Firecracker"),
    "rose flower bloom": ("Petal", "Thorn", "Briar", "Bud"),
    "music melody song": ("Melody", "Echo", "Songbird", "DJ"),
    "pixel byte glitch code": ("Bitty", "Cipher", "Runesmith", "Bug Hunter"),
    "dragon drake": ("Hatchling", "Scales", "Drakeheart", "Gold Hoarder"),
    "magic mage witch wizard": ("Charm", "Hex", "Spellbinder", "Potion Tester"),
    "sword knight blade": ("Page", "Edge", "Silverblade", "Shield Buddy"),
}

# Each phrase is written as a whole. No unrestricted adjective/noun products.
PATTERNS = {
    "soft": (
        "{n} Bean",
        "Little {n}",
        "{n} Bear",
        "{n} Boo",
        "Honey {n}",
        "{n} Bun",
        "Sweet {n}",
        "{n} Bee",
        "Pocket {n}",
        "{n} Pop",
        "{n} Pie",
        "Tiny {n}",
        "{n} Puff",
        "{n} Belle",
        "{n} Bunny",
        "{n} Mochi",
    ),
    "cool": (
        "Ace {n}",
        "{n} Blue",
        "DJ {n}",
        "{n} Noir",
        "{n} West",
        "{n} V",
        "{n} After Dark",
        "{n} on Air",
        "{n} Zero",
        "{n} Solo",
        "{n} Jett",
        "{n} Midnight",
        "{n} Unplugged",
        "{n} Silver",
        "{n} Rush",
        "Indigo {n}",
    ),
    "fantasy": (
        "Sage {n}",
        "{n} of the Vale",
        "{n} Moonfall",
        "Captain {n}",
        "{n} Nightingale",
        "{n} the Bold",
        "{n} Ashwood",
        "{n} Evermist",
        "{n} Dawnstar",
        "{n} Wildheart",
        "{n} the Wanderer",
        "{n} Thorn",
        "{n} Skyborn",
        "{n} of the North",
        "{n} Starling",
        "{n} Stormsong",
    ),
    "playful": (
        "Agent {n}",
        "{n} Jr.",
        "{n} the Menace",
        "Professor {n}",
        "{n}.exe",
        "The {n} Incident",
        "{n} Unsupervised",
        "Detective {n}",
        "{n} the Explorer",
        "{n} Deluxe",
        "Chef {n}",
        "{n} the Unbothered",
        "{n} in 4K",
        "Boss {n}",
        "{n} the Plot Twist",
        "{n} Prime",
    ),
}


def fuse(stem: str, ending: str) -> str:
    """Join a name and playful ending without an obvious doubled seam."""

    overlap = 0
    left = stem.casefold()
    right = ending.casefold()
    for size in range(1, min(3, len(left), len(right)) + 1):
        if left[-size:] == right[:size]:
            overlap = size
    return stem + ending[overlap:]


def words_for(display_name: str | None) -> list[str]:
    if not display_name:
        return []
    text = unicodedata.normalize("NFKC", display_name)
    text = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    chunks: list[str] = []
    current = ""
    for ch in text + " ":
        if ch.isalpha() or (current and unicodedata.category(ch).startswith("M")):
            current += ch
        elif current:
            chunks.append(current)
            current = ""
    usable = [
        w
        for w in chunks
        if w.casefold() not in {"x", "xx", "xxx", "the", "its", "im", "real", "official"}
    ]
    return usable or chunks


def identity(display_name: str | None) -> tuple[str, str] | None:
    words = words_for(display_name)
    if not words:
        return None
    name = next((w for w in words if len(w) > 1 or not w.isascii()), words[0])
    name = re.sub(r"(.)\1{2,}$", r"\1\1", name, flags=re.IGNORECASE)
    stem = name if len(name) <= 3 and name.isupper() and name.isascii() else name[:16].capitalize()
    return stem, "".join(words).casefold()


def _unique(options: Iterable[str], stem: str) -> tuple[str, ...]:
    seen = {stem.casefold()}
    result = []
    for choice in options:
        key = choice.casefold()
        if key in seen or len(choice) > 32 or len(key.split()) != len(set(key.split())):
            continue
        seen.add(key)
        result.append(choice)
    return tuple(result)


def decks(display_name: str | None, guild_id: int, user_id: int) -> dict[str, tuple[str, ...]]:
    parsed = identity(display_name)
    if not parsed:
        return {}
    stem, compact = parsed
    words = {w.casefold() for w in words_for(display_name)}
    matches = [ideas for keys, ideas in THEMES.items() if words.intersection(keys.split())]
    themed_stem = any(stem.casefold() in keys.split() for keys in THEMES)
    signature = SIGNATURES.get(compact) or SIGNATURES.get(stem.casefold())
    aliases = ALIASES.get(stem.casefold(), ())
    seed = f"nickname:v4:{guild_id}:{user_id}:{compact}:"

    def order(value: str) -> bytes:
        return blake2s((seed + value).encode(), digest_size=8).digest()

    result = {}
    for index, (style, patterns) in enumerate(PATTERNS.items()):
        themed = [signature[index]] if signature else []
        for ideas in matches:
            idea = ideas[index]
            # Themed handles need no additional prefix. For "Haru Moon" keep Haru.
            if themed_stem:
                themed.append(idea)
            elif len(idea.split()) == 1:
                themed.append(f"{stem} {idea}")
        extras = list(aliases) if style == "soft" else []
        if style == "soft" and re.fullmatch(r"[A-Z][aeiou]", stem):
            extras.append(stem + stem.lower())
        base = [p.format(n=stem) for p in patterns]
        if style == "playful" and stem.isascii() and not stem.isupper():
            base.extend(fuse(stem, suffix) for suffix in ("zilla", "verse", "saurus"))
        if aliases and len(aliases[0]) < len(stem):
            base.extend(p.format(n=aliases[0]) for p in patterns[:3])
        result[style] = _unique([*themed, *extras, *sorted(base, key=order)], stem)[:25]
    return result


def rotation(options: dict[str, tuple[str, ...]], preferred: str) -> tuple[str, ...]:
    """Alternate styles before returning to another of the same kind."""
    if not options:
        return ()
    styles = [preferred, *(s for s in STYLES if s != preferred)]
    return _unique(
        (
            options[s][i]
            for i in range(max(map(len, options.values())))
            for s in styles
            if i < len(options[s])
        ),
        "",
    )
