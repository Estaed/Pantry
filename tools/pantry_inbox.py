"""Applies food-log requests that arrive as small files in the data repo's inbox/ folder to pantry-data.json.

Why: Eko's phone agent (Dot) logs a meal only when Tarik says so in words (a photo plus "add this to Tuesday
lunch"). It cannot safely rewrite the 1 MB log, so it drops one small request file in inbox/ and the data repo's
GitHub Action runs this script. The phone app's sync merges by id, so the new entries and foods simply appear on
its next pull.

Run:  python tools/pantry_inbox.py <pantry-data.json> <inbox-dir> [--today YYYY-MM-DD]
      exit 0: every request was applied or rejected (rejections are files, not errors); exit 1: the document or the
      result failed the app's shape check and nothing was written.

A request (inbox/<name>.json), version 1:
  { "request": "<Tarik's own words>",             required: the instruction this logs, never empty
    "date": "YYYY-MM-DD",                          the day it goes to: 60 days back to 1 day ahead of --today
    "meal": "breakfast" | "lunch" | "dinner" | "snacks",
    "items": [                                     1 to 20
      { "foodId": "<id of a food in the log>", "grams": 250 },
      { "food": { "name": "...", "brand": "...", "per100": { "kcal": 120, "protein": 3.1, ... } }, "grams": 180 } ] }
  A new food whose name and brand match one in the log (case ignored) reuses it; otherwise it joins foods with
  source "label" (the app accepts no other source for it) and no servings. grams: above 0, at most 5000.

Outcome per request, all or nothing: applied → the file moves to inbox/applied/<name> with "applied" (entry ids,
kcal); refused → inbox/rejected/<name> with "error" (one sentence). A request already applied (its entry ids are in
the log or in removed) is moved to applied/ again without adding anything, so a rerun never logs twice.
"""
import argparse
import datetime
import hashlib
import json
import math
import re
import sys
from decimal import Decimal
from pathlib import Path

MEALS = ["breakfast", "lunch", "dinner", "snacks"]
SOURCES = ["mynetdiary", "coles", "woolworths", "off", "label"]   # app/core.js SOURCES
MAX_ITEMS = 20
MAX_GRAMS = 5000
DAYS_BACK = 60


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def is_date(s):
    """app/core.js: /^\d{4}-\d{2}-\d{2}$/ (fromisoformat alone also takes the ISO week form 2026-W43-2)."""
    if not isinstance(s, str) or not DATE.fullmatch(s):
        return False
    try:
        datetime.date.fromisoformat(s)
        return True
    except ValueError:
        return False


def js_round(v, digits):
    """app/core.js round(): Math.round(Number((v * f).toPrecision(12))) / f, half away from zero for positives."""
    f = 10 ** digits
    x = float(f"{v * f:.12g}")
    r = math.floor(x + 0.5) / f
    return int(r) if r == int(r) else r


def totals(per100, grams):
    out = {}
    for k, v in per100.items():
        if is_num(v):
            out[k] = js_round(v * grams / 100, 1 if k == "kcal" else 2)
    return out


def check(doc):
    """Port of app/core.js check(): the shape every saved document must have. Raises ValueError."""
    if not isinstance(doc, dict):
        raise ValueError("the document is not an object")
    if doc.get("version") != 1:
        raise ValueError(f"version {doc.get('version')}, expected 1")
    if not isinstance(doc.get("foods"), list) or not isinstance(doc.get("entries"), list) or not isinstance(doc.get("settings"), dict):
        raise ValueError("foods, entries or settings missing")
    t = doc["settings"].get("targets")
    if not isinstance(t, dict) or not is_num(t.get("kcal")) or t["kcal"] <= 0:
        raise ValueError("settings.targets.kcal missing")
    ids = set()
    for f in doc["foods"]:
        if not isinstance(f, dict) or not isinstance(f.get("id"), str) or not f["id"] or not isinstance(f.get("name"), str):
            raise ValueError("a food without id or name")
        if f["id"] in ids:
            raise ValueError(f"food {f['id']} twice")
        ids.add(f["id"])
        if not isinstance(f.get("servings"), list):
            raise ValueError(f"food {f['id']}: servings is not a list")
        if f.get("source") not in SOURCES:
            raise ValueError(f"food {f['id']}: source {f.get('source')}")
        if "per100" in f and (not isinstance(f["per100"], dict) or not is_num(f["per100"].get("kcal"))):
            raise ValueError(f"food {f['id']}: per100 without kcal")
    eids = set()
    for e in doc["entries"]:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not e["id"]:
            raise ValueError("an entry without id")
        if e["id"] in eids:
            raise ValueError(f"entry {e['id']} twice")
        eids.add(e["id"])
        if not is_date(e.get("date")):
            raise ValueError(f"entry {e['id']}: date {e.get('date')}")
        if e.get("meal") not in MEALS:
            raise ValueError(f"entry {e['id']}: meal {e.get('meal')}")
        if not isinstance(e.get("foodId"), str) or not isinstance(e.get("amount"), str):
            raise ValueError(f"entry {e['id']}: foodId or amount")
        if "grams" not in e or (e["grams"] is not None and not is_num(e["grams"])):
            raise ValueError(f"entry {e['id']}: grams {e.get('grams')}")
        if not isinstance(e.get("totals"), dict) or not is_num(e["totals"].get("kcal")):
            raise ValueError(f"entry {e['id']}: totals.kcal")
    log = doc["settings"].get("targetsLog")
    if log is not None:
        if not isinstance(log, list):
            raise ValueError("targetsLog is not a list")
        for i, x in enumerate(log):
            if not isinstance(x, dict) or not is_date(x.get("from")):
                raise ValueError("a targetsLog line without from")
            if not isinstance(x.get("targets"), dict) or not is_num(x["targets"].get("kcal")) or x["targets"]["kcal"] <= 0:
                raise ValueError(f"targetsLog {x['from']}: kcal")
            if i and x["from"] <= log[i - 1]["from"]:
                raise ValueError(f"targetsLog {x['from']}: out of order")
    if "removed" in doc:
        if not isinstance(doc["removed"], list):
            raise ValueError("removed is not a list")
        for r in doc["removed"]:
            if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not r["id"] or not isinstance(r.get("at"), str):
                raise ValueError("a removed line without id or at")
    if "catalogue" in doc:
        if not isinstance(doc["catalogue"], list):
            raise ValueError("catalogue is not a list")
        for c in doc["catalogue"]:
            if not isinstance(c, dict) or not isinstance(c.get("barcode"), str) or not isinstance(c.get("name"), str) or c.get("store") not in ("coles", "woolworths"):
                raise ValueError("a catalogue item without barcode, name or store")
            if not isinstance(c.get("per100"), dict) or not is_num(c["per100"].get("kcal")):
                raise ValueError(f"catalogue {c['barcode']}: per100 without kcal")
    return doc


def key(name, brand):
    return (name or "").strip().lower(), (brand or "").strip().lower()


def apply(doc, name, req, today):
    """Adds one request to doc in place. Returns (entry ids, kcal, already_applied). Raises ValueError, doc untouched."""
    if not isinstance(req, dict):
        raise ValueError("the request is not an object")
    if not isinstance(req.get("request"), str) or not req["request"].strip():
        raise ValueError("request (Tarik's own words) is missing")
    date = req.get("date")
    if not is_date(date):
        raise ValueError(f"date {date!r} is not YYYY-MM-DD")
    d = datetime.date.fromisoformat(date)
    if d < today - datetime.timedelta(days=DAYS_BACK) or d > today + datetime.timedelta(days=1):
        raise ValueError(f"date {date} is outside {DAYS_BACK} days back to 1 day ahead of {today}")
    if req.get("meal") not in MEALS:
        raise ValueError(f"meal {req.get('meal')!r} is not one of {', '.join(MEALS)}")
    items = req.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise ValueError(f"items must be a list of 1 to {MAX_ITEMS}")

    body = json.dumps({k: req.get(k) for k in ("request", "date", "meal", "items")}, sort_keys=True, ensure_ascii=False)

    def h(i, kind):
        # the file name and its content: a rerun of the same file finds its ids, a reused name with new content does not
        return hashlib.sha256(f"{name}|{body}|{kind}|{i}".encode("utf-8")).hexdigest()[:8]
    entry_ids = [f"{date}-dot{h(i, 'entry')}" for i in range(len(items))]
    known = {e["id"] for e in doc["entries"]} | {r["id"] for r in doc.get("removed", [])}
    if all(i in known for i in entry_ids):
        return entry_ids, None, True
    if any(i in known for i in entry_ids):
        raise ValueError("part of this request is already in the log; refusing to add the rest")

    removed = {r["id"] for r in doc.get("removed", [])}
    foods = {f["id"]: f for f in doc["foods"] if f["id"] not in removed}
    by_name = {key(f.get("name"), f.get("brand")): f for f in foods.values()}
    new_foods, new_entries = [], []
    for i, it in enumerate(items):
        where = f"item {i + 1}"
        if not isinstance(it, dict):
            raise ValueError(f"{where} is not an object")
        g = it.get("grams")
        if not is_num(g) or g <= 0 or g > MAX_GRAMS:
            raise ValueError(f"{where}: grams {g!r} must be above 0 and at most {MAX_GRAMS}")
        if ("foodId" in it) == ("food" in it):
            raise ValueError(f"{where}: give exactly one of foodId or food")
        if "foodId" in it:
            if not isinstance(it["foodId"], str):
                raise ValueError(f"{where}: foodId is not text")
            food = foods.get(it["foodId"])
            if food is None:
                raise ValueError(f"{where}: foodId {it['foodId']!r} is not a food in the log")
        else:
            nf = it["food"]
            if not isinstance(nf, dict) or not isinstance(nf.get("name"), str) or not nf["name"].strip():
                raise ValueError(f"{where}: food.name is missing")
            if "brand" in nf and not isinstance(nf["brand"], str):
                raise ValueError(f"{where}: food.brand is not text")
            p = nf.get("per100")
            if not isinstance(p, dict) or not is_num(p.get("kcal")) or p["kcal"] < 0 or p["kcal"] > 900:
                raise ValueError(f"{where}: food.per100.kcal must be a number from 0 to 900")
            if any(not is_num(v) or v < 0 for v in p.values()):
                raise ValueError(f"{where}: every food.per100 value must be a number of at least 0")
            food = by_name.get(key(nf["name"], nf.get("brand")))
            if food is None:
                food = {"id": f"f-dot{h(i, 'food')}", "name": nf["name"].strip()}
                if nf.get("brand", "").strip():
                    food["brand"] = nf["brand"].strip()
                food["per100"] = dict(p)
                food["servings"] = []
                food["source"] = "label"
                if food["id"] in foods:
                    raise ValueError(f"{where}: food id {food['id']} is taken")
                foods[food["id"]] = food
                by_name[key(food["name"], food.get("brand"))] = food
                new_foods.append(food)
        if not isinstance(food.get("per100"), dict):
            raise ValueError(f"{where}: food {food['id']} has no per100 values to count from")
        new_entries.append({"id": entry_ids[i], "date": date, "meal": req["meal"], "foodId": food["id"],
                            "amount": f"{format(Decimal(repr(g)).normalize(), 'f')} g", "grams": g, "totals": totals(food["per100"], g)})
    doc["foods"].extend(new_foods)
    doc["entries"].extend(new_entries)
    kcal = js_round(sum(e["totals"]["kcal"] for e in new_entries), 1)
    return entry_ids, kcal, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data")
    ap.add_argument("inbox")
    ap.add_argument("--today", help="YYYY-MM-DD; default: today in Darwin (UTC+9:30)")
    a = ap.parse_args()
    today = (datetime.date.fromisoformat(a.today) if a.today else
             (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=9, minutes=30)).date())
    data, inbox = Path(a.data), Path(a.inbox)
    text = data.read_text(encoding="utf-8")
    try:
        doc = check(json.loads(text))
    except (ValueError, json.JSONDecodeError) as x:
        print(f"FAIL the log itself does not pass the app's check: {x}")
        return 1
    outcomes = []
    for f in sorted(p for p in inbox.glob("*.json") if p.is_file()):
        try:
            req = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as x:
            outcomes.append((f, None, f"not valid JSON: {x}"))
            continue
        trial = json.loads(json.dumps(doc))
        try:
            ids, kcal, again = apply(trial, f.name, req, today)
            check(trial)
        except ValueError as x:
            outcomes.append((f, req, str(x)))
            continue
        doc = trial
        outcomes.append((f, req, {"entries": ids, "kcal": kcal, "alreadyApplied": again}))
    if not outcomes:
        print("nothing in the inbox")
        return 0
    try:
        check(doc)
    except ValueError as x:
        print(f"FAIL the result does not pass the app's check, nothing written: {x}")
        return 1
    if any(isinstance(r, dict) and not r["alreadyApplied"] for _, _, r in outcomes):
        data.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    for f, req, result in outcomes:
        ok = isinstance(result, dict)
        dest = inbox / ("applied" if ok else "rejected") / f.name
        dest.parent.mkdir(exist_ok=True)
        body = req if isinstance(req, dict) else {"raw": f.read_text(encoding="utf-8", errors="replace")}
        body = {**body, ("applied" if ok else "error"): result}
        dest.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        f.unlink()
        print(("APPLIED " if ok else "REJECTED ") + f.name + ": " + (json.dumps(result) if ok else result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
