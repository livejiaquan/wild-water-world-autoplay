"""Plan only. Values are display units; keep incumbents on ties."""
import re


def merit(text):
    if text == "0":
        return 0
    match = re.fullmatch(r"([0-9]{1,3})\.([0-9]{2})([KM])", text)
    if not match:
        raise ValueError(text)
    whole, fraction, unit = match.groups()
    return (int(whole) * 100 + int(fraction)) * (10000 if unit == "M" else 10)


def plan(members, expected, capacity=20):
    if not members or len(members) != expected:
        raise ValueError("人數不符")
    if any(m["rank"] not in (2, 3) or not m["name"] for m in members):
        raise ValueError("職位或姓名不完整")
    if len({m["name"] for m in members}) != expected:
        raise ValueError("名字重複")
    ordered = sorted(members, key=lambda m: (merit(m["score"]), m["rank"]), reverse=True)
    return ([m for m in reversed(ordered[capacity:]) if m["rank"] == 3],
            [m for m in ordered[:capacity] if m["rank"] == 2])
