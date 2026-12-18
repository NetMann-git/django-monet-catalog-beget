import re
from fractions import Fraction


def denomination_value(name):
    amount, _, unit = name.casefold().strip().partition(" ")
    match = re.fullmatch(r"(\d+(?:[.,]\d+)?)?([¼½¾⅓⅔⅛⅜⅝⅞])?", amount)
    if not match or not amount:
        return None
    whole, fraction = match.groups()
    value = Fraction((whole or "0").replace(",", "."))
    if fraction:
        value += {
            "¼": Fraction(1, 4), "½": Fraction(1, 2), "¾": Fraction(3, 4),
            "⅓": Fraction(1, 3), "⅔": Fraction(2, 3), "⅛": Fraction(1, 8),
            "⅜": Fraction(3, 8), "⅝": Fraction(5, 8), "⅞": Fraction(7, 8),
        }[fraction]
    if unit.startswith(("евроцент", "цент", "сантим", "раппен", "геллер", "грош", "сен", "гяпик", "копе", "копій")):
        return value / 100
    if unit == "рин":
        return value / 1000
    return value


def denomination_name_order(name):
    value = denomination_value(name)
    return value is None, value, name.casefold(), name
