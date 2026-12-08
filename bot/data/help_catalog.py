"""Complete user-facing command catalog for Meyaya's help menu."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from bot.utils.command_parameters import member_usage


@dataclass(frozen=True, slots=True)
class HelpCommand:
    name: str
    usage: str
    description: str
    category: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "usage", member_usage(self.usage))


CATEGORY_DESCRIPTIONS: dict[str, str] = {
    "Social": "Roasts, compliments, rankings, and impressions.",
    "Fortune / Tarot": "Fortunes, tarot readings, and fate cards.",
    "Fantasy / Profile": "Awakened identities, rebirths, character summons and spirit guardians.",
    "Single Player Games": "Short adventures, mysteries, and personality quizzes.",
    "Essentials": "The best place to start with Meyaya.",
    "Profile Studio": "Review a profile or turn its style into a card.",
    "Social Reactions": "Hug, tease, cheer, or react to another member.",
    "Daily Picks": "A new set of server picks every day.",
    "Fun and Scores": "Ratings, predictions, and compatibility scores.",
    "Relationships": "Proposals, marriages, vows, and divorce.",
    "Multiplayer Games": "Lobby games where everyone submits an answer.",
    "Meyaya Court": "Put a server dispute on trial for fun.",
    "Fact Checking": "Check a claim against reliable sources.",
    "Memory": "See what Meyaya remembers and the nicknames she gives.",
    "Roleplay": "Talk to one of Meyaya's available characters.",
    "Voice Chat": "Invite Meyaya into a voice channel and talk with her.",
    "Server Admin": "Server settings, moderation, monitoring, and lockdowns.",
}

CATEGORY_EMOJIS: dict[str, str] = {
    "Social": "💬",
    "Fortune / Tarot": "🔮",
    "Fantasy / Profile": "🌙",
    "Single Player Games": "🎲",
    "Essentials": "🌸",
    "Profile Studio": "🎨",
    "Social Reactions": "🫶",
    "Daily Picks": "📅",
    "Fun and Scores": "✨",
    "Relationships": "💞",
    "Multiplayer Games": "🎮",
    "Meyaya Court": "⚖️",
    "Fact Checking": "🔎",
    "Memory": "🧠",
    "Roleplay": "🎭",
    "Voice Chat": "🎙️",
    "Server Admin": "⚙️",
}

# Keep Fantasy and Profile Studio on the first V2 overview page.
# Everyday commands follow; operational tools stay last.
CATEGORY_ORDER: tuple[str, ...] = (
    "Essentials",
    "Fantasy / Profile",
    "Profile Studio",
    "Social",
    "Social Reactions",
    "Fun and Scores",
    "Daily Picks",
    "Fortune / Tarot",
    "Relationships",
    "Single Player Games",
    "Multiplayer Games",
    "Meyaya Court",
    "Roleplay",
    "Memory",
    "Fact Checking",
    "Voice Chat",
    "Server Admin",
)

COMMAND_ORDER: dict[str, tuple[str, ...]] = {
    "Essentials": ("help", "guide", "profile", "nickname", "gif", "vote", "feedback"),
    "Profile Studio": ("profilecheck", "aura", "duostyle", "callingcard"),
    "Social": ("roast", "compliment", "rank", "impersonate"),
    "Social Reactions": (
        "act",
        "hug",
        "pat",
        "headpat",
        "cuddle",
        "kiss",
        "handhold",
        "highfive",
        "wave",
        "cheer",
        "smile",
        "laugh",
        "dance",
        "blush",
        "poke",
        "boop",
        "tickle",
        "bite",
        "slap",
        "bonk",
        "facepalm",
        "cry",
    ),
    "Fun and Scores": ("samba", "disco", "beatup", "bounty", "ship", "bestiescore", "rate", "reddit", "duck", "scramble", "mostlikely", "8ball"),
    "Daily Picks": ("iq", "smart", "dumb", "clown"),
    "Fortune / Tarot": ("fortune", "tarot", "fate"),
    "Fantasy / Profile": ("summon", "guardian", "awaken", "fantasyprofile", "rebirth", "dungeon", "versus", "bossfight"),
    "Relationships": ("marry", "marriage", "renewvows", "divorce"),
    "Single Player Games": ("escape", "detective", "personalitytest"),
    "Multiplayer Games": ("elation", "showdown", "survive", "excuse", "endgame"),
    "Meyaya Court": ("court", "setcourt", "removecourt"),
    "Roleplay": ("roleplay",),
    "Memory": ("memories", "nicknames"),
    "Fact Checking": ("checkclaim",),
    "Voice Chat": ("join", "listen", "voice", "voiceset", "voicecheck", "leave", "voiceclip", "sing", "bgm"),
    "Server Admin": (
        "serversetup",
        "serverdashboard",
        "chatblacklist",
        "prefix",
        "autoresponder",
        "chatbind",
        "moderation",
        "argumenttimeline",
        "lockdown",
        "unlock",
        "raidlockdown",
        "raidunlock",
    ),
}


COMMANDS: tuple[HelpCommand, ...] = (
    HelpCommand("guide", "guide", "Quick guide to chatting and playing with Meyaya.", "Essentials"),
    HelpCommand("vote", "vote", "Vote on top.gg for bonus AI replies.", "Essentials"),
    HelpCommand("elation", "elation [begin|stop|optout|status]", "Outwit Queen Meyaya during her channel takeover.", "Multiplayer Games"),
    HelpCommand("feedback", "feedback", "Join the support server for bugs or ideas.", "Essentials"),
    HelpCommand("serversetup", "serversetup", "Open the guided server setup menu.", "Server Admin"),
    HelpCommand("serverdashboard", "serverdashboard", "View server limits, activity, and settings.", "Server Admin"),
    HelpCommand("profilecheck", "profilecheck [member]", "Score a member's overall Discord profile look.", "Profile Studio"),
    HelpCommand("aura", "aura [member]", "Turn a member's profile colors into an aura card.", "Profile Studio"),
    HelpCommand("duostyle", "duostyle @first @second", "Compare two members' profile styles.", "Profile Studio"),
    HelpCommand("callingcard", "callingcard [member]", "Generate a collectible member calling card.", "Profile Studio"),
    HelpCommand("roast", "roast [member]", "Roast a member.", "Social"),
    HelpCommand("compliment", "compliment [member]", "Give a member a funny compliment.", "Social"),
    HelpCommand("summon", "summon [member]", "Summon a random anime character card.", "Fantasy / Profile"),
    HelpCommand("impersonate", "impersonate @member <message>", "Send a message as another member.", "Social"),
    HelpCommand("tarot", "tarot [member]", "Draw a three-card tarot reading.", "Fortune / Tarot"),
    HelpCommand("fate", "fate [member]", "Reveal a member's fate card.", "Fortune / Tarot"),
    HelpCommand("guardian", "guardian [member/patron] [preview]", "View your soul-bound guardian.", "Fantasy / Profile"),
    HelpCommand("awaken", "awaken", "Unlock your permanent fantasy identity.", "Fantasy / Profile"),
    HelpCommand("fantasyprofile", "fantasyprofile [member]", "View an awakened fantasy character.", "Fantasy / Profile"),
    HelpCommand("rebirth", "rebirth", "Reroll your fantasy build (24h cooldown).", "Fantasy / Profile"),
    HelpCommand("dungeon", "dungeon", "Play the Tenfold Descent story dungeon.", "Fantasy / Profile"),
    HelpCommand("versus", "versus <member>", "Duel another member or Meyaya.", "Fantasy / Profile"),
    HelpCommand("bossfight", "bossfight [meyaya|veyra|clash]", "Fight Meyaya or Veyra, or watch them clash.", "Fantasy / Profile"),
    HelpCommand("rank", "rank @first @second [third] [fourth] [fifth] [| category]", "Rank 2 to 5 members in a rotating or custom category.", "Social"),
    HelpCommand("escape", "escape", "Play a branching timed escape adventure.", "Single Player Games"),
    HelpCommand("detective", "detective", "Investigate leads and catch the culprit.", "Single Player Games"),
    HelpCommand("personalitytest", "personalitytest", "Take a quick 6-question personality quiz.", "Single Player Games"),
    HelpCommand("argumenttimeline", "argumenttimeline [start] [ending]", "Turn a chat argument into a timeline.", "Server Admin"),
    HelpCommand("chatblacklist", "chatblacklist <member> [block|unblock|status] [reason]", "Block or unblock a member from Meyaya.", "Server Admin"),
    HelpCommand("moderation", "moderation [rules|lockdown|unlock|raidlockdown|raidunlock]", "Manage probation, anti-spam, and lockdowns.", "Server Admin"),
    HelpCommand("lockdown", "lockdown [channel]", "Lock a text channel.", "Server Admin"),
    HelpCommand("unlock", "unlock [channel]", "Unlock a text channel.", "Server Admin"),
    HelpCommand("raidlockdown", "raidlockdown", "Lock all text channels during a raid.", "Server Admin"),
    HelpCommand("raidunlock", "raidunlock", "Unlock all channels after a raid.", "Server Admin"),
    HelpCommand("chatbind", "chatbind [channel|server|status] [#channel]", "Bind Meyaya's chat to one channel or whole server.", "Server Admin"),
    HelpCommand("autoresponder", "autoresponder [enable|disable|status]", "Toggle Meyaya's occasional auto-replies.", "Server Admin"),
    HelpCommand("help", "help [command]", "Browse all commands or look up one.", "Essentials"),
    HelpCommand("profile", "profile [member]", "View a member's profile and Meyaya bond.", "Essentials"),
    HelpCommand("gif", "gif <query>", "Search and send a GIF.", "Essentials"),
    HelpCommand("nickname", "nickname [status|refresh|keep|reroll|reject|on]", "Open your nickname card to keep, re-roll, pause, or enable nicknames.", "Essentials"),
    HelpCommand("listen", "listen [on|off|status]", "Toggle voice listening while staying in VC.", "Voice Chat"),
    HelpCommand("act", "act <action> [member]", "Send any social reaction to a member.", "Social Reactions"),
    HelpCommand("hug", "hug [member]", "Give someone a warm hug.", "Social Reactions"),
    HelpCommand("kiss", "kiss [member]", "Give someone a playful kiss.", "Social Reactions"),
    HelpCommand("pat", "pat [member]", "Give someone a comforting pat.", "Social Reactions"),
    HelpCommand("cuddle", "cuddle [member]", "Share a cozy cuddle.", "Social Reactions"),
    HelpCommand("headpat", "headpat [member]", "Give someone a gentle headpat.", "Social Reactions"),
    HelpCommand("boop", "boop [member]", "Boop someone on the nose.", "Social Reactions"),
    HelpCommand("poke", "poke [member]", "Poke someone for attention.", "Social Reactions"),
    HelpCommand("bite", "bite [member]", "Give someone a playful bite.", "Social Reactions"),
    HelpCommand("slap", "slap [member]", "Deliver a theatrical slap.", "Social Reactions"),
    HelpCommand("bonk", "bonk [member]", "Bonk someone.", "Social Reactions"),
    HelpCommand("tickle", "tickle [member]", "Launch a tickle attack.", "Social Reactions"),
    HelpCommand("highfive", "highfive [member]", "Give someone a high five.", "Social Reactions"),
    HelpCommand("handhold", "handhold [member]", "Hold hands with someone.", "Social Reactions"),
    HelpCommand("wave", "wave [member]", "Send a cheerful wave.", "Social Reactions"),
    HelpCommand("dance", "dance [member]", "Start a tiny dance party.", "Social Reactions"),
    HelpCommand("laugh", "laugh [member]", "Share a laugh with someone.", "Social Reactions"),
    HelpCommand("cry", "cry [member]", "Cry dramatically near someone.", "Social Reactions"),
    HelpCommand("smile", "smile [member]", "Give someone a warm smile.", "Social Reactions"),
    HelpCommand("blush", "blush [member]", "Leave someone blushing.", "Social Reactions"),
    HelpCommand("cheer", "cheer [member]", "Hype someone up with a cheer.", "Social Reactions"),
    HelpCommand("facepalm", "facepalm [member]", "Facepalm at someone's antics.", "Social Reactions"),
    HelpCommand("iq", "iq [member]", "Check a member's IQ for today.", "Daily Picks"),
    HelpCommand("dumb", "dumb", "Reveal today's dumbest member.", "Daily Picks"),
    HelpCommand("smart", "smart", "Reveal today's smartest member.", "Daily Picks"),
    HelpCommand("clown", "clown", "Reveal today's server clown.", "Daily Picks"),
    HelpCommand("ship", "ship <member> <member> | ship random", "Check romantic chemistry between two members.", "Fun and Scores"),
    HelpCommand("mostlikely", "mostlikely [@member1] [@member2] [@member3] <scenario>", "Pick who's most likely to do a scenario.", "Fun and Scores"),
    HelpCommand("fortune", "fortune [member] [question]", "Reveal your daily fortune and lucky signs.", "Fortune / Tarot"),
    HelpCommand("rate", "rate <thing>", "Get a critic score, a matching verdict, and a Re-rate button.", "Fun and Scores"),
    HelpCommand("reddit", "reddit <post> [| reply direction]", "Generate a fake Reddit thread for this server.", "Fun and Scores"),
    HelpCommand("duck", "duck [@member]", "Drop a member's avatar into the duck void.", "Fun and Scores"),
    HelpCommand("bounty", "bounty [@member] [epithet]", "Generate a One Piece wanted poster.", "Fun and Scores"),
    HelpCommand("scramble", "scramble [@member]", "Solve a sliding puzzle of a member's avatar.", "Fun and Scores"),
    HelpCommand("bestiescore", "bestiescore <member> [other]", "Check friendship chemistry between two members.", "Fun and Scores"),
    HelpCommand("disco", "disco [members...]", "Make a disco dance party video.", "Fun and Scores"),
    HelpCommand("samba", "samba [members...]", "Put members' avatars on the Solo Samba dance.", "Fun and Scores"),
    HelpCommand("beatup", "beatup [member] [style]", "Put two avatars into an anime beatdown GIF.", "Fun and Scores"),
    HelpCommand("8ball", "8ball <question>", "Ask the magic 8-ball a yes-or-no question.", "Fun and Scores"),
    HelpCommand("marry", "marry <member> [note]", "Propose marriage to a member.", "Relationships"),
    HelpCommand("marriage", "marriage [member]", "View a member's marriage certificate.", "Relationships"),
    HelpCommand("renewvows", "renewvows [vow]", "Send a vow keepsake card to your spouse.", "Relationships"),
    HelpCommand("divorce", "divorce", "End your current marriage.", "Relationships"),
    HelpCommand("showdown", "showdown", "Start an anonymous comparison showdown (2-8 players).", "Multiplayer Games"),
    HelpCommand("excuse", "excuse", "Start an anonymous excuse battle (2-8 players).", "Multiplayer Games"),
    HelpCommand("survive", "survive", "Start an anonymous survival game (2-8 players).", "Multiplayer Games"),
    HelpCommand("endgame", "endgame", "End the active game in this channel.", "Multiplayer Games"),
    HelpCommand("court", "court <member> <reason>", "Put a member on trial in Meyaya Court.", "Meyaya Court"),
    HelpCommand("setcourt", "setcourt", "Set this channel as the court channel.", "Meyaya Court"),
    HelpCommand("removecourt", "removecourt", "Remove the server's court channel.", "Meyaya Court"),
    HelpCommand("checkclaim", "checkclaim [message]", "Fact-check a message against reliable sources.", "Fact Checking"),
    HelpCommand("memories", "memories [member]", "Privately view what Meyaya remembers about a member.", "Memory"),
    HelpCommand("nicknames", "nicknames [member]", "See nicknames Meyaya gave in this server.", "Memory"),
    HelpCommand("roleplay", "roleplay <jungkook|alya> <message>", "Chat with Jungkook or Alya for one message.", "Roleplay"),
    HelpCommand("join", "join", "Join your voice channel for live chat.", "Voice Chat"),
    HelpCommand("leave", "leave", "Disconnect Meyaya from voice chat.", "Voice Chat"),
    HelpCommand("voice", "voice <message>", "Send text for Meyaya to answer in VC.", "Voice Chat"),
    HelpCommand("voiceset", "voiceset [name]", "Switch Meyaya's speaking voice.", "Voice Chat"),
    HelpCommand("voicecheck", "voicecheck", "Test if Meyaya can speak in your VC.", "Voice Chat"),
    HelpCommand("voiceclip", "voiceclip <text or style | text>", "Send a short spoken voice clip in chat.", "Voice Chat"),
    HelpCommand("sing", "sing <topic or style | lyrics>", "Have Meyaya sing a short song in VC.", "Voice Chat"),
    HelpCommand("bgm", "bgm [mood|stop]", "Play ambient background music in VC.", "Voice Chat"),
    HelpCommand("prefix", "prefix [new_prefix|reset]", "Show or change the command prefix.", "Server Admin"),
)

COMMANDS_BY_NAME: dict[str, HelpCommand] = {command.name: command for command in COMMANDS}


@cache
def commands_in_category(category: str) -> tuple[HelpCommand, ...]:
    """Return one category in its intentional user-facing order."""

    preferred = {name: index for index, name in enumerate(COMMAND_ORDER.get(category, ()))}
    return tuple(
        sorted(
            (item for item in COMMANDS if item.category == category),
            key=lambda item: (preferred.get(item.name, len(preferred)), item.name),
        )
    )
