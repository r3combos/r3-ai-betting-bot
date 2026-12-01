
import os
import json
import urllib.request
import urllib.parse
from datetime import datetime, timezone

API_KEY = os.environ["ODDS_API_KEY"]
WEBHOOK = os.environ["DISCORD_WEBHOOK_URL"]

MIN_EDGE = 0.02       # Minimum estimated 2% edge
MAX_CALLOUTS = 5


def american_to_decimal(odds):
    if odds > 0:
        return 1 + odds / 100
    return 1 + 100 / abs(odds)


def implied_probability(odds):
    decimal = american_to_decimal(odds)
    return 1 / decimal


def fetch_odds():
    params = urllib.parse.urlencode({
        "apiKey": API_KEY,
        "regions": "us",
        "markets": "h2h,spreads,totals",
        "oddsFormat": "american"
    })

    url = (
        "https://api.the-odds-api.com/v4/"
        f"sports/upcoming/odds?{params}"
    )

    request = urllib.request.Request(url)

    with urllib.request.urlopen(request, timeout=40) as response:
        return json.loads(response.read().decode("utf-8"))


def analyze_event(event):
    opportunities = []

    for market_key in ["h2h", "spreads", "totals"]:
        # Collect each sportsbook's prices for this market.
        books = []

        for bookmaker in event.get("bookmakers", []):
            market = next(
                (
                    m for m in bookmaker.get("markets", [])
                    if m.get("key") == market_key
                ),
                None
            )

            if not market:
                continue

            outcomes = market.get("outcomes", [])

            if len(outcomes) < 2:
                continue

            # Remove bookmaker margin within this market.
            raw_probs = [
                implied_probability(o["price"])
                for o in outcomes
            ]

            total = sum(raw_probs)

            if total <= 0:
                continue

            fair_probs = [
                p / total for p in raw_probs
            ]

            book_data = []

            for outcome, probability in zip(outcomes, fair_probs):
                point = outcome.get("point")
                key = (
                    outcome["name"],
                    round(point, 3) if point is not None else None
                )

                book_data.append({
                    "key": key,
                    "name": outcome["name"],
                    "point": point,
                    "price": outcome["price"],
                    "decimal": american_to_decimal(
                        outcome["price"]
                    ),
                    "fair_probability": probability,
                    "bookmaker": bookmaker.get("title", "Unknown")
                })

            books.append(book_data)

        # Compare identical selections and lines across books.
        selections = {}

        for book in books:
            for item in book:
                selections.setdefault(item["key"], []).append(item)

        for key, offers in selections.items():
            if len(offers) < 2:
                continue

            fair_probability = sum(
                offer["fair_probability"] for offer in offers
            ) / len(offers)

            best = max(offers, key=lambda x: x["decimal"])

            edge = (
                fair_probability * best["decimal"]
            ) - 1

            if edge < MIN_EDGE:
                continue

            if market_key == "h2h":
                market_name = "MONEYLINE"
                selection = best["name"]

            elif market_key == "spreads":
                market_name = "SPREAD"
                selection = (
                    f"{best['name']} "
                    f"{best['point']:+g}"
                )

            else:
                market_name = "OVER / UNDER"
                selection = (
                    f"{best['name']} {best['point']:g}"
                )

            opportunities.append({
                "market": market_name,
                "selection": selection,
                "price": best["price"],
                "book": best["bookmaker"],
                "edge": edge,
                "probability": fair_probability,
                "event": (
                    f"{event.get('away_team')} "
                    f"vs {event.get('home_team')}"
                ),
                "start": event.get("commence_time", "")
            })

    return opportunities


def send_discord(message):
    data = json.dumps({
        "content": message
    }).encode("utf-8")

    request = urllib.request.Request(
        WEBHOOK,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "R3AI/1.0"},
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        response.read()


def main():
    print("R3 AI starting market analysis...")

    events = fetch_odds()
    all_picks = []

    for event in events:
        all_picks.extend(analyze_event(event))

    all_picks.sort(
        key=lambda x: x["edge"],
        reverse=True
    )

    picks = all_picks[:MAX_CALLOUTS]

    lines = [
        "🔥 **R3 AI — VALUE BET CALLOUTS**",
        f"Updated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
    ]

    if not picks:
        lines.append(
            "No selections passed the minimum estimated edge "
            "filter. No callouts today."
        )

    for number, pick in enumerate(picks, 1):
        lines.extend([
            f"**#{number} — {pick['market']}**",
            f"🏟️ {pick['event']}",
            f"🎯 Selection: {pick['selection']}",
            f"💰 Best odds: {pick['price']:+}",
            f"📍 Sportsbook: {pick['book']}",
            f"📊 Estimated market probability: "
            f"{pick['probability']:.1%}",
            f"📈 Estimated edge: {pick['edge']:.1%}",
            ""
        ])

    lines.extend([
        "━━━━━━━━━━━━━━",
        "R3 AI compares available sportsbook prices.",
        "Estimated edges are market-based, not independently "
        "validated predictions. Odds can change. No bet is guaranteed."
    ])

    send_discord("\n".join(lines))
    print(f"R3 AI sent {len(picks)} callouts.")


if __name__ == "__main__":
    main()
