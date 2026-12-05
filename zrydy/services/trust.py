import json
import re


def _tokens(value):
    if not value:
        return set()
    return {
        token.strip().casefold()
        for token in re.split(r"[,;\n]+", str(value))
        if token.strip()
    }


def settings_for(user):
    try:
        value = user["settings_json"]
        settings = json.loads(value or "{}")
        return settings if isinstance(settings, dict) else {}
    except (KeyError, TypeError, ValueError):
        return {}


def match_reasons(viewer, candidate):
    reasons = []
    category = (candidate.get("skill_category") or "").strip()
    category_tokens = _tokens(category)
    viewer_skills = _tokens(viewer.get("skills")) | _tokens(viewer.get("interests"))
    owner_skills = _tokens(candidate.get("owner_skills"))

    if category_tokens and category_tokens & viewer_skills:
        reasons.append(f"The {category} skill area matches your profile.")
    elif category_tokens and category_tokens & owner_skills:
        reasons.append(f"{candidate.get('full_name', 'This person')} lists {category} as a skill.")

    shared_languages = _tokens(viewer.get("languages")) & _tokens(candidate.get("owner_languages"))
    if shared_languages:
        language = sorted(shared_languages)[0].title()
        reasons.append(f"You both list {language} as a language.")

    viewer_settings = settings_for(viewer)
    owner_settings = settings_for(candidate)
    viewer_city = (viewer.get("city") or "").strip().casefold()
    owner_city = (candidate.get("owner_city") or "").strip().casefold()
    if (
        viewer_city
        and viewer_city == owner_city
        and viewer_settings.get("privacy", {}).get("city_level_location", True)
        and viewer_settings.get("privacy", {}).get("show_in_nearby", True)
        and owner_settings.get("privacy", {}).get("city_level_location", True)
        and owner_settings.get("privacy", {}).get("show_in_nearby", True)
    ):
        reasons.append(f"You are both in {candidate.get('owner_city')}.")

    return reasons


def parse_credit_minutes(value):
    match = re.search(r"\d+", value or "")
    amount = int(match.group()) if match else 30
    normalized = (value or "").casefold()
    if "hour" in normalized or re.search(r"\bhr\b", normalized):
        amount *= 60
    elif "day" in normalized:
        amount *= 480
    return max(1, min(amount, 480))


def trust_signal(user, completed_as_helper, completed_total, cancelled_total, ratings):
    ratings = list(ratings)
    average = sum(ratings) / len(ratings) if ratings else 0
    completion_rate = completed_total / max(1, completed_total + cancelled_total)
    score = round((average / 5 * 75 if ratings else 50) + completion_rate * 25)
    badges = []
    if user.get("email_verified"):
        badges.append("Verified")
    if completed_total >= 3 and completion_rate >= 0.8:
        badges.append("Reliable")
    if completed_as_helper >= 5 and average >= 4.5:
        badges.append("Top Helper")
    return {
        "score": max(0, min(100, score)),
        "badges": badges,
        "completed": completed_total,
        "average_rating": round(average, 1) if ratings else None,
    }
