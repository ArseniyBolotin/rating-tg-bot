"""Player results use the same corporation keys as game_scores.nation and the Mini App."""
from dataclasses import dataclass


CORPORATIONS = {
    "ecoline": "Ecoline",
    "mining_guild": "Mining Guild",
    "tharsis_republic": "Tharsis Republic",
    "interplanetary_cinematics": "Interplanetary Cinematics",
    "credicor": "CrediCor",
    "helion": "Helion",
    "inventrix": "Inventrix",
    "phobolog": "PhoboLog",
    "saturn_systems": "Saturn Systems",
    "thorgate": "ThorGate",
    "teractor": "Teractor",
    "unmi": "UNMI",
}

SHORT_CODES = {
    "ecoline": ("ecl", "eco"),
    "mining_guild": ("mg", "ming"),
    "tharsis_republic": ("thar", "tr"),
    "interplanetary_cinematics": ("cine", "ic", "ipc"),
    "credicor": ("cc", "cred"),
    "helion": ("hel", "heln"),
    "inventrix": ("inv", "invt"),
    "phobolog": ("pho", "phob"),
    "saturn_systems": ("sat", "ss"),
    "thorgate": ("tho",),
    "teractor": ("ter", "tera"),
    "unmi": ("un", "unmi"),
}

_ALIASES = {
    "ecoline": ("эколайн", "эко"),
    "mining_guild": ("майнинг гилд", "гильдия шахтёров", "горная гильдия", "майнинг"),
    "tharsis_republic": ("тарсис", "фарсида", "республика фарсида", "тарсис репаблик"),
    "interplanetary_cinematics": (
        "кино", "интерпланетари синематикс", "межпланетная кинокомпания",
    ),
    "credicor": ("кредикор", "кредикорп"),
    "helion": ("гелион", "хелион"),
    "inventrix": ("инвентрикс",),
    "phobolog": ("фоболог", "фоблог"),
    "saturn_systems": ("сатурн", "сатурн системс", "системы сатурна"),
    "thorgate": ("торгейт", "торгэйт"),
    "teractor": ("терактор", "террактор"),
    "unmi": ("унми", "оон", "United Nations Mars Initiative"),
}

CORPORATION_HELP = "Корпорации и сокращения\n" + "\n".join(
    f"{label} · {', '.join(SHORT_CODES[code])}" for code, label in CORPORATIONS.items()
)


def _normalize(value: str) -> str:
    return value.casefold().replace("ё", "е").replace("_", " ").replace("-", " ")


_CODES = {
    _normalize(name): code
    for code, label in CORPORATIONS.items()
    for name in (label, label.replace(" ", ""), *SHORT_CODES[code], *_ALIASES[code])
}
_MAX_WORDS = max(len(name.split()) for name in _CODES)


def read_corporation(fields: list[str], start: int, player: str) -> tuple[str, int]:
    """Consume the longest known corporation name or short code after a score."""
    for end in range(min(start + _MAX_WORDS, len(fields)), start, -1):
        code = _CODES.get(_normalize(" ".join(fields[start:end])))
        if code:
            return code, end
    raise ValueError(
        f"Укажите корпорацию игрока {player} сразу после очков. Партия не сохранена.\n"
        "/score 10 Alice 67 eco Bob 64 mg\n\n" + CORPORATION_HELP
    )


@dataclass(frozen=True)
class PlayerScore:
    points: float
    corporation: str

    def __post_init__(self):
        if self.corporation not in CORPORATIONS:
            raise ValueError("Unknown corporation")
