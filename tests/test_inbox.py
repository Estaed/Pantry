"""Checks for tools/pantry_inbox.py: Dot's food-log requests (small files in the data repo's inbox/) applied to
pantry-data.json. The contract is the script's own docstring; this file tries to break it.

Run from the repo root: python tests/test_inbox.py   (exit 0 = no FAIL; prints PASS, FAIL or SKIP per check)

The base document is built with tools/import_mynetdiary.py from tests/fixtures/mynetdiary-slice.json (three real
days, 7 foods, 9 entries; the potato, the pizza and a food with no per100 among them). Every case runs the script as
a process (python tools/pantry_inbox.py <data> <inbox> --today 2026-10-20) in its own folder under
.tmp/test_inbox/<case>/ and looks at the files it leaves; the numbers are checked against an independent decimal
half-up oracle and, in the browser, against the app's own Pantry.totals. The browser part (the real app takes the
result; PantrySync.merge keeps the inbox entries) reuses the gate's server and phone from tests/acceptance.py and is
skipped with its reason when playwright or the harness cannot run.
"""
import copy
import datetime
import decimal
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / ".tmp" / "test_inbox"
TOOL = ROOT / "tools" / "pantry_inbox.py"
IMPORTER = ROOT / "tools" / "import_mynetdiary.py"
FIXTURE = ROOT / "tests" / "fixtures" / "mynetdiary-slice.json"
TODAY = "2026-10-20"                 # the fixture's last day and the gate's clock
FAILS = []
CASES = [0]


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"), flush=True)
    if not ok:
        FAILS.append(name)
    return ok


def skip(name, why):
    print(f"SKIP {name}: {why}", flush=True)


def guarded(name, fn, *args):
    """A scenario that crashes is one FAIL with its error; the other scenarios still run."""
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001 - a crash is a failure to report, not a reason to stop
        check(f"{name} ran to the end", False, f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")
        return None


# ── the base document and a decimal oracle ────────────────────────────────────
def build_base():
    out = WORK / "base.json"
    done = subprocess.run([sys.executable, str(IMPORTER), str(FIXTURE), "-o", str(out)], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
    if done.returncode != 0:
        raise RuntimeError(f"import_mynetdiary.py exit {done.returncode}: {done.stdout[-300:]} {done.stderr[-300:]}")
    return out.read_bytes()


def dumps(doc):
    return (json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def oracle(per100, grams):
    """Every numeric per100 value x grams / 100, kcal to 1 decimal and the rest to 2, ties up (JS Math.round)."""
    out = {}
    for k, v in per100.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            q = decimal.Decimal("0.1") if k == "kcal" else decimal.Decimal("0.01")
            x = decimal.Decimal(repr(v)) * decimal.Decimal(repr(grams)) / decimal.Decimal(100)
            out[k] = float(x.quantize(q, rounding=decimal.ROUND_HALF_UP))
    return out


class Case:
    """One data file and one inbox in .tmp/test_inbox/<name>/."""

    def __init__(self, name, doc=None):
        CASES[0] += 1
        self.dir = WORK / f"{CASES[0]:03d}-{re.sub(r'[^A-Za-z0-9]+', '-', name).strip('-')}"[:50]
        shutil.rmtree(self.dir, ignore_errors=True)
        self.inbox = self.dir / "inbox"
        self.inbox.mkdir(parents=True)
        self.data = self.dir / "pantry-data.json"
        self.data.write_bytes(BASE_BYTES if doc is None else doc if isinstance(doc, bytes) else dumps(doc))

    def put(self, name, content):
        p = self.inbox / name
        if isinstance(content, bytes):
            p.write_bytes(content)
        elif isinstance(content, str):
            p.write_text(content, encoding="utf-8")
        else:
            p.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return p

    def run(self, today=TODAY):
        done = subprocess.run([sys.executable, str(TOOL), str(self.data), str(self.inbox), "--today", today], cwd=ROOT,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, "PYTHONUTF8": "1"})
        return SimpleNamespace(code=done.returncode, out=done.stdout, err=done.stderr)

    def doc(self):
        return json.loads(self.data.read_text(encoding="utf-8"))

    def moved(self, kind, name):
        p = self.inbox / kind / name
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


BASE_BYTES = b""
D0 = {}
FA = FNOPER = FMOZ = None      # foods of the base document


def tail(r):
    return f"exit {r.code}; stdout {r.out[-200:]!r}; stderr {r.err.strip().splitlines()[-1:] or ''}"


# ── request builders ──────────────────────────────────────────────────────────
def req(**over):
    r = {"request": "log this for lunch", "date": TODAY, "meal": "lunch", "items": [{"foodId": FA["id"], "grams": 100}]}
    r.update(over)
    return r


def without(r, key):
    r = copy.deepcopy(r)
    r.pop(key)
    return r


def new_food(**over):
    f = {"name": "Test Food", "brand": "Acme", "per100": {"kcal": 120, "protein": 3.1}}
    f.update(over)
    return f


def one(item):
    return req(items=[item])


def food_item(grams=100, **over):
    return one({"food": new_food(**over), "grams": grams})


def per100_item(p):
    return one({"food": new_food(per100=p), "grams": 100})


def assert_rejected(label, content, doc=None, fname="r.json", today=TODAY):
    """The file must end in inbox/rejected/ with a sentence in "error", the data file byte-identical, exit 0."""
    c = Case("rej-" + label, doc)
    c.put(fname, content)
    before = c.data.read_bytes()
    r = c.run(today)
    body = c.moved("rejected", fname)
    err = body.get("error") if isinstance(body, dict) else None
    same = c.data.read_bytes() == before
    ok = (r.code == 0 and same and isinstance(err, str) and err.strip() and not (c.inbox / fname).exists()
          and not (c.inbox / "applied" / fname).exists())
    detail = f"{tail(r)}; data unchanged: {same}; error: {err!r}"
    if not same:
        added = [e for e in c.doc()["entries"] if e not in D0["entries"]]
        detail += f"; entries added: {[(e['id'], e['date']) for e in added]}"
    check(f"rejected, data untouched: {label}", ok, detail)
    return c


# ── 1. a valid request ────────────────────────────────────────────────────────
def scenario_valid():
    yoghurt = {"kcal": 120.5, "protein": 3.1, "carbs": 4.05, "fat": 0.015, "salt": 0.1}
    tie = {"kcal": 0.25, "protein": 1.5}
    plain = {"kcal": 200, "protein": 10.255}
    r = {"request": "Add this to Tuesday lunch: 250 g of the grilled chicken, the yoghurt, and two odd ones",
         "date": TODAY, "meal": "lunch",
         "items": [{"foodId": FA["id"], "grams": 250},
                   {"food": {"name": "Greek Yoghurt Natural", "brand": "Chobani", "per100": yoghurt}, "grams": 180},
                   {"food": {"name": "Tie Test Crumb", "per100": tie}, "grams": 100},
                   {"food": {"name": "Plain Oats", "brand": "", "per100": plain}, "grams": 33.3}]}
    c = Case("valid")
    c.put("meal-1.json", r)
    r_ = c.run()
    d, old = c.doc(), D0
    new = d["entries"][len(old["entries"]):]
    nf = d["foods"][len(old["foods"]):]
    check("valid request: exit 0, one APPLIED line, the request file left the inbox",
          r_.code == 0 and r_.out.count("APPLIED meal-1.json") == 1 and not (c.inbox / "meal-1.json").exists(), tail(r_))
    check("valid request: 4 entries and 3 foods appended after the old ones, the old ones byte for byte as they were",
          len(new) == 4 and len(nf) == 3 and d["entries"][:len(old["entries"])] == old["entries"]
          and d["foods"][:len(old["foods"])] == old["foods"] and d["settings"] == old["settings"] and "removed" not in d,
          (len(new), len(nf)))
    want = [(FA["per100"], 250), (yoghurt, 180), (tie, 100), (plain, 33.3)]
    got = [(e["date"], e["meal"], e["amount"], e["grams"]) for e in new]
    check("valid request: each entry has the date, the meal, amount \"N g\" and the grams",
          got == [(TODAY, "lunch", "250 g", 250), (TODAY, "lunch", "180 g", 180), (TODAY, "lunch", "100 g", 100),
                  (TODAY, "lunch", "33.3 g", 33.3)], got)
    bad = [(e["id"], e["totals"], oracle(p, g)) for e, (p, g) in zip(new, want) if e["totals"] != oracle(p, g)]
    check("valid request: totals = per100 x grams / 100, kcal 1 decimal, others 2, ties up (0.015 -> 0.02, 0.25 -> 0.3)",
          not bad, bad[:2])
    check("valid request: the totals keep exactly the numeric nutrients of the food (an unknown one stays absent, not 0)",
          all(set(e["totals"]) == set(p) for e, (p, _) in zip(new, want)), [sorted(e["totals"]) for e in new])
    check("valid request: the existing food is referenced by its id, new entries point at the right foods",
          new[0]["foodId"] == FA["id"] and [e["foodId"] for e in new[1:]] == [f["id"] for f in nf], [e["foodId"][:12] for e in new])
    check("valid request: new foods have source \"label\", servings [], per100 as given, the trimmed name, brand only when given",
          [f["source"] for f in nf] == ["label"] * 3 and all(f["servings"] == [] for f in nf)
          and [f["per100"] for f in nf] == [yoghurt, tie, plain] and [f["name"] for f in nf] == ["Greek Yoghurt Natural", "Tie Test Crumb", "Plain Oats"]
          and nf[0]["brand"] == "Chobani" and "brand" not in nf[1] and "brand" not in nf[2], nf)
    ids = [e["id"] for e in new] + [f["id"] for f in nf]
    check("valid request: ids are new and unique, entries <date>-dot<hash>, foods f-dot<hash>",
          len(set(ids)) == 7 and all(e["id"].startswith(TODAY + "-dot") for e in new) and all(f["id"].startswith("f-dot") for f in nf)
          and not set(ids) & ({e["id"] for e in old["entries"]} | {f["id"] for f in old["foods"]}), ids)
    applied = c.moved("applied", "meal-1.json")
    kcal = float(sum(decimal.Decimal(repr(e["totals"]["kcal"])) for e in new))
    check("valid request: the file is in inbox/applied/ with the request kept and \"applied\" listing entry ids and kcal",
          isinstance(applied, dict) and applied.get("request") == r["request"] and applied.get("items") == r["items"]
          and applied.get("applied", {}).get("entries") == [e["id"] for e in new]
          and applied["applied"].get("kcal") == round(kcal, 1) and applied["applied"].get("alreadyApplied") is False
          and "error" not in applied, applied)
    return c, r, d


# ── 2. idempotence ────────────────────────────────────────────────────────────
def scenario_idempotent(c, r, d):
    after = c.data.read_bytes()
    c.put("meal-1.json", r)                                   # the original file, same name
    r2 = c.run()
    again = c.moved("applied", "meal-1.json")
    check("rerun: the same file name again adds nothing; the data file is byte for byte the same",
          r2.code == 0 and c.data.read_bytes() == after and "alreadyApplied" in r2.out, tail(r2))
    check("rerun: reported alreadyApplied with the same entry ids, the file moved to applied/ again",
          isinstance(again, dict) and again["applied"]["alreadyApplied"] is True
          and again["applied"]["entries"] == [e["id"] for e in d["entries"][-4:]] and not (c.inbox / "meal-1.json").exists(), again)
    c.put("meal-1.json", again)                               # the moved file, with its "applied" key
    r3 = c.run()
    check("rerun with the moved file (it carries \"applied\"): still nothing added", r3.code == 0 and c.data.read_bytes() == after, tail(r3))
    # the entries deleted in the app (doc.removed) must not come back
    gone = json.loads(after.decode("utf-8"))
    ids = [e["id"] for e in gone["entries"][-4:]]
    gone["entries"] = gone["entries"][:-4]
    gone["removed"] = [{"id": i, "at": "2026-10-20T08:00:00+09:30"} for i in ids]
    c.data.write_bytes(dumps(gone))
    before = c.data.read_bytes()
    c.put("meal-1.json", r)
    r4 = c.run()
    check("rerun after the entries were deleted in the app (their ids are in removed): they are not logged again",
          r4.code == 0 and c.data.read_bytes() == before and c.moved("applied", "meal-1.json")["applied"]["alreadyApplied"] is True, tail(r4))
    # a second file with other content is a new request
    c.put("meal-2.json", req(date="2026-10-19", items=[{"foodId": FA["id"], "grams": 10}]))
    c.run()
    check("a different file name is a different request and is applied", len(c.doc()["entries"]) == len(gone["entries"]) + 1)


# ── 3. rejections ─────────────────────────────────────────────────────────────
def scenario_rejections():
    bad_item = {"foodId": "no-such-food", "grams": 100}
    nan = float("nan")
    removed_at = "2026-10-20T07:00:00+09:30"
    doc_gone = copy.deepcopy(D0)                              # what the app's merge leaves: id in removed, food and entries dropped
    doc_gone["foods"] = [f for f in doc_gone["foods"] if f["id"] != FMOZ["id"]]
    doc_gone["removed"] = [{"id": FMOZ["id"], "at": removed_at}]
    doc_both = copy.deepcopy(D0)                              # id in removed and still in foods
    doc_both["removed"] = [{"id": FMOZ["id"], "at": removed_at}]
    cases = [
        ("empty request text", req(request="")),
        ("blank request text", req(request="  \n\t")),
        ("request text missing", without(req(), "request")),
        ("request text not a string", req(request=42)),
        ("date in the 13th month", req(date="2026-13-01")),
        ("date 30 February", req(date="2026-02-30")),
        ("date written DD-MM-YYYY", req(date="20-10-2026")),
        ("date with a time", req(date="2026-10-20T07:00")),
        ("date missing", without(req(), "date")),
        ("date null", req(date=None)),
        ("date a number", req(date=20261020)),
        ("date the word today", req(date="today")),
        ("date as an ISO week (2026-W43-2: 10 chars, Python 3.11+ reads it, the app's regex does not)", req(date="2026-W43-2")),
        ("date 61 days back", req(date="2026-08-20")),
        ("date a year back", req(date="2025-10-20")),
        ("date 2 days ahead", req(date="2026-10-22")),
        ("meal Lunch (capital)", req(meal="Lunch")),
        ("meal brunch", req(meal="brunch")),
        ("meal missing", without(req(), "meal")),
        ("meal null", req(meal=None)),
        ("meal a list", req(meal=["lunch"])),
        ("0 items", req(items=[])),
        ("21 items", req(items=[{"foodId": FA["id"], "grams": 10}] * 21)),
        ("items missing", without(req(), "items")),
        ("items an object", req(items={"foodId": FA["id"], "grams": 10})),
        ("items a string", req(items="chicken")),
        ("item a string", req(items=["chicken"])),
        ("item null", req(items=[None])),
        ("grams 0", one({"foodId": FA["id"], "grams": 0})),
        ("grams negative", one({"foodId": FA["id"], "grams": -5})),
        ("grams -0.5", one({"foodId": FA["id"], "grams": -0.5})),
        ("grams 5001", one({"foodId": FA["id"], "grams": 5001})),
        ("grams 5000.5", one({"foodId": FA["id"], "grams": 5000.5})),
        ("grams a string", one({"foodId": FA["id"], "grams": "100"})),
        ("grams null", one({"foodId": FA["id"], "grams": None})),
        ("grams missing", one({"foodId": FA["id"]})),
        ("grams true", one({"foodId": FA["id"], "grams": True})),
        ("grams NaN", one({"foodId": FA["id"], "grams": nan})),
        ("grams Infinity", one({"foodId": FA["id"], "grams": float("inf")})),
        ("unknown foodId", one(bad_item)),
        ("empty foodId", one({"foodId": "", "grams": 100})),
        ("foodId a number", one({"foodId": 7, "grams": 100})),
        ("foodId null", one({"foodId": None, "grams": 100})),
        ("foodId a list (unhashable)", one({"foodId": [FA["id"]], "grams": 100})),
        ("foodId an object (unhashable)", one({"foodId": {"id": FA["id"]}, "grams": 100})),
        ("both foodId and food", one({"foodId": FA["id"], "food": new_food(), "grams": 100})),
        ("neither foodId nor food", one({"grams": 100})),
        ("an existing food that has no per100 (foodId)", one({"foodId": FNOPER["id"], "grams": 100})),
        ("a new food matching an existing food that has no per100", one({"food": new_food(name=FNOPER["name"], brand=FNOPER["brand"]), "grams": 100})),
        ("food not an object", one({"food": "milk", "grams": 100})),
        ("food name missing", one({"food": {"brand": "Acme", "per100": {"kcal": 1}}, "grams": 100})),
        ("food name empty", food_item(name="")),
        ("food name blank", food_item(name="   ")),
        ("food name a number", food_item(name=5)),
        ("food brand a number", food_item(brand=5)),
        ("food brand null", food_item(brand=None)),
        ("per100 missing", one({"food": {"name": "X", "brand": "Y"}, "grams": 100})),
        ("per100 a list", food_item(per100=[120])),
        ("per100 with no kcal", per100_item({"protein": 3})),
        ("per100 kcal null", per100_item({"kcal": None})),
        ("per100 kcal a string", per100_item({"kcal": "120"})),
        ("per100 kcal 901", per100_item({"kcal": 901})),
        ("per100 kcal 1000", per100_item({"kcal": 1000})),
        ("per100 kcal negative", per100_item({"kcal": -1})),
        ("per100 kcal NaN", per100_item({"kcal": nan})),
        ("per100 kcal true", per100_item({"kcal": True})),
        ("another nutrient negative", per100_item({"kcal": 100, "protein": -1})),
        ("another nutrient a string", per100_item({"kcal": 100, "protein": "3"})),
        ("another nutrient null", per100_item({"kcal": 100, "protein": None})),
        ("another nutrient true", per100_item({"kcal": 100, "protein": True})),
        ("another nutrient an object", per100_item({"kcal": 100, "protein": {"v": 1}})),
        ("all or nothing: a good new food in item 1, an unknown foodId in item 2",
         req(items=[{"food": new_food(name="Would Be Added"), "grams": 100}, bad_item])),
        ("all or nothing: 20 good items and a 21st with grams 0",
         req(items=[{"foodId": FA["id"], "grams": 10}] * 19 + [{"foodId": FA["id"], "grams": 10}, {"foodId": FA["id"], "grams": 0}])),
        ("file is not JSON", "{this is not json"),
        ("file is empty", ""),
        ("file is truncated JSON", '{"request": "x", "date": "2026-10-20", "meal": "lunch", "items": ['),
        ("file is a JSON list", "[]"),
        ("file is a JSON string", '"add chicken"'),
        ("file is JSON null", "null"),
        ("file is not UTF-8", b"\xff\xfe{\x00\xe9"),
        ("file is JSON nested 100000 deep (a crash here would block every later request)", "[" * 100000 + "]" * 100000),
    ]
    for label, content in cases:
        assert_rejected(label, content)
    assert_rejected("a food in doc.removed (food and its entries dropped, as the app's merge leaves it)",
                    one({"foodId": FMOZ["id"], "grams": 100}), doc_gone)
    assert_rejected("a food in doc.removed that is still in foods", one({"foodId": FMOZ["id"], "grams": 100}), doc_both)
    assert_rejected("date 61 days back counted from --today 2026-12-01", req(date="2026-10-01"), today="2026-12-01")
    assert_rejected("date 2 days ahead of --today 2026-10-18", req(date="2026-10-20"), today="2026-10-18")


def scenario_boundaries():
    """The edges of each rule are inside."""
    rs = {
        "back60.json": req(date="2026-08-21"),
        "ahead1.json": req(date="2026-10-21"),
        "items1.json": req(items=[{"foodId": FA["id"], "grams": 1}]),
        "items20.json": req(items=[{"foodId": FA["id"], "grams": 10}] * 20),
        "grams5000.json": one({"foodId": FA["id"], "grams": 5000}),
        "grams-small.json": one({"foodId": FA["id"], "grams": 0.1}),
        "kcal900.json": per100_item({"kcal": 900}),
        "kcal0.json": per100_item({"kcal": 0}),
        "grams-float.json": one({"foodId": FA["id"], "grams": 250.0}),
    }
    c = Case("boundaries")
    for name, r in rs.items():
        c.put(name, r)
    out = c.run()
    got = {n: c.moved("applied", n) for n in rs}
    bad = [n for n, b in got.items() if not (isinstance(b, dict) and "applied" in b)]
    check("edges accepted: 60 days back, 1 day ahead, 1 and 20 items, 5000 g, 0.1 g, kcal 900 and 0, grams 250.0",
          out.code == 0 and not bad, (bad, tail(out)))
    d = c.doc()
    e250 = next((e for e in d["entries"] if e["id"] in (got["grams-float.json"] or {}).get("applied", {}).get("entries", [])), {})
    check("grams 250.0 is labelled \"250 g\" (no \".0\")", e250.get("amount") == "250 g", e250.get("amount"))
    check("the 20-item request wrote 20 entries on one date and meal",
          sum(1 for e in d["entries"] if e["id"] in (got["items20.json"] or {}).get("applied", {}).get("entries", [])) == 20)


def scenario_amount_label():
    """The label says what was logged: grams with decimals must not lose them or turn into 1e-05."""
    c = Case("amount-label")
    grams = [33.3333, 333.33333, 1234.567, 0.00001]
    for i, g in enumerate(grams):
        c.put(f"a{i}.json", one({"foodId": FA["id"], "grams": g}))
    c.run()
    wrong = []
    for i, g in enumerate(grams):
        body = c.moved("applied", f"a{i}.json")
        if not body:
            wrong.append((g, "not applied"))
            continue
        e = next(e for e in c.doc()["entries"] if e["id"] == body["applied"]["entries"][0])
        label = e["amount"]
        try:
            same = label.endswith(" g") and "e" not in label and float(label[:-2]) == g == e["grams"]
        except ValueError:
            same = False
        if not same:
            wrong.append((g, label))
    check("the amount label \"N g\" shows the grams that were given (6 significant digits or an exponent would misstate them)",
          not wrong, wrong)


# ── 4. a new food that is already in the log ──────────────────────────────────
def scenario_reuse():
    c = Case("reuse")
    mine = {"kcal": 800, "protein": 99}                       # must be ignored: the log's own values count
    items = [{"food": {"name": "chicken GRILLED", "per100": mine}, "grams": 100},
             {"food": {"name": "  Chicken Grilled  ", "brand": "", "per100": mine}, "grams": 100},
             {"food": {"name": "WASHED white POTATO", "brand": " woolworths ", "per100": mine}, "grams": 100},
             {"food": {"name": "washed white potato", "per100": mine}, "grams": 100},                 # no brand: another food
             {"food": {"name": "Washed White Potato", "brand": "Coles", "per100": mine}, "grams": 100}]   # other brand: another food
    c.put("r.json", req(items=items))
    r = c.run()
    d = c.doc()
    new = d["entries"][len(D0["entries"]):]
    nf = d["foods"][len(D0["foods"]):]
    potato = next(f for f in D0["foods"] if f["name"] == "Washed White Potato")
    check("a new food whose name and brand match an existing one (case and outer spaces ignored) reuses its id",
          r.code == 0 and len(new) == 5 and [e["foodId"] for e in new[:3]] == [FA["id"], FA["id"], potato["id"]], (tail(r), [e["foodId"][:12] for e in new]))
    check("the reused food keeps its own per100: the entries count from the log's values, not the request's",
          new and new[0]["totals"]["kcal"] == oracle(FA["per100"], 100)["kcal"] and new[2]["totals"]["kcal"] == 59, [e["totals"]["kcal"] for e in new])
    check("the same name with no brand, and with another brand, are two new foods (source label)",
          len(nf) == 2 and {f.get("brand") for f in nf} == {None, "Coles"} and all(f["source"] == "label" for f in nf)
          and [e["foodId"] for e in new[3:]] == [f["id"] for f in nf], nf)
    check("a reused food is not touched or duplicated in foods", all(f in d["foods"] for f in D0["foods"]) and len(d["foods"]) == len(D0["foods"]) + 2)

    c = Case("reuse-unicode")
    uni = copy.deepcopy(D0)
    uni["foods"].append({"id": "f-uni", "name": "Süt Yarım Yağlı", "brand": "Pınar", "per100": {"kcal": 45, "protein": 3.3}, "servings": [], "source": "label"})
    c.data.write_bytes(dumps(uni))
    c.put("tr.json", req(request="öğle yemeğine süt ekle", items=[
        {"food": {"name": "SÜT yarım yağlı", "brand": "Pınar", "per100": {"kcal": 1}}, "grams": 200},
        {"food": {"name": "Çiğ Köfte", "brand": "Ünal", "per100": {"kcal": 190}}, "grams": 100}]))
    r = c.run()
    raw = c.data.read_bytes().decode("utf-8")
    d = c.doc()
    new = d["entries"][len(D0["entries"]):]
    check("non-ASCII names match case-insensitively (SÜT yarım yağlı / Pınar) and are stored as UTF-8 text, not \\u escapes",
          r.code == 0 and len(new) == 2 and new[0]["foodId"] == "f-uni" and new[0]["totals"]["kcal"] == 90 and "Çiğ Köfte" in raw and "\\u" not in raw,
          (tail(r), [e["foodId"] for e in new]))
    body = c.moved("applied", "tr.json")
    check("the applied copy keeps the request's own (Turkish) words", body and body["request"] == "öğle yemeğine süt ekle", body)


# ── 5. several requests in one run ────────────────────────────────────────────
def scenario_mixed():
    for order, (a, b) in (("valid first", ("a-valid.json", "b-bad.json")), ("invalid first", ("a-bad.json", "b-valid.json"))):
        c = Case("mixed-" + order.split()[0])
        before = c.data.read_bytes()
        c.put(a, req(items=[{"foodId": FA["id"], "grams": 120}]) if "valid" in a else req(meal="elevenses"))
        c.put(b, req(items=[{"foodId": FA["id"], "grams": 120}]) if "valid" in b else req(meal="elevenses"))
        r = c.run()
        good, badn = (a, b) if "valid" in a else (b, a)
        d = c.doc()
        check(f"two requests in one run ({order}): the valid one is applied, the invalid one is rejected, exit 0",
              r.code == 0 and c.moved("applied", good) and c.moved("rejected", badn) and "error" in c.moved("rejected", badn)
              and len(d["entries"]) == len(D0["entries"]) + 1 and d["entries"][-1]["grams"] == 120
              and f"APPLIED {good}" in r.out and f"REJECTED {badn}" in r.out, tail(r))
        check(f"two requests in one run ({order}): both files left the inbox", not list(c.inbox.glob("*.json")))
    # requests that build on each other and a rejected one in the middle that must leave nothing behind
    c = Case("mixed-chain")
    c.put("1-first.json", req(items=[{"food": new_food(name="Shared Food", brand="Zed", per100={"kcal": 50}), "grams": 100}]))
    c.put("2-broken.json", req(items=[{"food": new_food(name="Ghost Food", per100={"kcal": 77}), "grams": 100}, {"foodId": "nope", "grams": 5}]))
    c.put("3-third.json", req(items=[{"food": new_food(name="SHARED food", brand="zed", per100={"kcal": 99}), "grams": 200},
                                     {"food": new_food(name="Other Food", per100={"kcal": 10}), "grams": 50}]))
    r = c.run()
    d = c.doc()
    nf = d["foods"][len(D0["foods"]):]
    new = d["entries"][len(D0["entries"]):]
    check("a food added by an earlier request is reused (not doubled) by a later one in the same run",
          r.code == 0 and [f["name"] for f in nf] == ["Shared Food", "Other Food"] and len(new) == 3
          and new[0]["foodId"] == new[1]["foodId"] == nf[0]["id"] and new[1]["totals"]["kcal"] == 100, (tail(r), [f["name"] for f in nf]))
    check("a rejected request in the middle leaves none of its foods behind",
          "Ghost Food" not in [f["name"] for f in d["foods"]] and c.moved("rejected", "2-broken.json") is not None)
    # files that are not requests
    c = Case("stray")
    (c.inbox / "applied").mkdir()
    (c.inbox / "applied" / "old.json").write_text(json.dumps(req()), encoding="utf-8")
    c.put("notes.txt", "remember the milk")
    c.put("draft.json.tmp", json.dumps(req()))
    before = c.data.read_bytes()
    r = c.run()
    check("nothing but *.json at the top of inbox/ is read: notes, temp files and the applied/ folder are left alone, exit 0",
          r.code == 0 and c.data.read_bytes() == before and (c.inbox / "notes.txt").exists() and (c.inbox / "draft.json.tmp").exists()
          and (c.inbox / "applied" / "old.json").exists() and not (c.inbox / "rejected").exists(), tail(r))


# ── 6. a document that fails the shape check ──────────────────────────────────
def scenario_bad_documents():
    def mutate(fn):
        d = copy.deepcopy(D0)
        fn(d)
        return dumps(d)
    entry_dup = copy.deepcopy(D0["entries"][0])
    docs = [
        ("version 2", mutate(lambda d: d.update(version=2))),
        ("a food without source", mutate(lambda d: d["foods"][0].pop("source"))),
        ("a food with source \"manual\"", mutate(lambda d: d["foods"][0].update(source="manual"))),
        ("a food id twice", mutate(lambda d: d["foods"].append(copy.deepcopy(d["foods"][0])))),
        ("an entry id twice", mutate(lambda d: d["entries"].append(entry_dup))),
        ("an entry with a bad meal", mutate(lambda d: d["entries"][0].update(meal="supper"))),
        ("an entry with a bad date", mutate(lambda d: d["entries"][0].update(date="2026-8-8"))),
        ("an entry with no totals.kcal", mutate(lambda d: d["entries"][0]["totals"].pop("kcal"))),
        ("settings.targets.kcal 0", mutate(lambda d: d["settings"]["targets"].update(kcal=0))),
        ("targetsLog out of order", mutate(lambda d: d["settings"].update(targetsLog=[{"from": "2026-09-01", "targets": {"kcal": 2000}}, {"from": "2026-08-01", "targets": {"kcal": 2100}}]))),
        ("removed is not a list", mutate(lambda d: d.update(removed={}))),
        ("a catalogue item with no per100", mutate(lambda d: d.update(catalogue=[{"barcode": "1", "name": "x", "store": "coles"}]))),
        ("not JSON at all", b"{\"version\": 1, \"foods\": ["),
        ("a JSON list", b"[]\n"),
        ("an empty file", b""),
    ]
    for label, content in docs:
        c = Case("baddoc-" + label.replace(" ", "-").replace('"', ""), content)
        c.put("ok.json", req())
        before = c.data.read_bytes()
        r = c.run()
        check(f"document fails the shape check ({label}): exit 1, data untouched, the request stays in the inbox, no applied/ or rejected/",
              r.code == 1 and c.data.read_bytes() == before and (c.inbox / "ok.json").exists()
              and not (c.inbox / "applied").exists() and not (c.inbox / "rejected").exists() and "Traceback" not in r.err, tail(r))


# ── 7. ids ────────────────────────────────────────────────────────────────────
def scenario_ids():
    def twenty(tag):
        return req(request=f"twenty new foods {tag}", items=[
            {"food": new_food(name=f"Item {tag}-{i}", brand="B", per100={"kcal": i + 1}), "grams": 10 + i} for i in range(20)])
    c = Case("ids")
    c.put("big-a.json", twenty("a"))
    c.put("big-b.json", twenty("b"))
    c.put("same-as-a.json", twenty("a"))                      # identical content under another name: a new request, new entry ids, the same foods
    r = c.run()
    d = c.doc()
    foods = [f["id"] for f in d["foods"]]
    entries = [e["id"] for e in d["entries"]]
    old_f, old_e = {f["id"] for f in D0["foods"]}, {e["id"] for e in D0["entries"]}
    nf = d["foods"][len(D0["foods"]):]
    check("ids: 3 requests x 20 items in one run (40 different new foods, the third repeats the first): 40 foods, 60 entries, every id distinct, none taken from the log",
          r.code == 0 and len(nf) == 40 and len(set(foods)) == len(foods) and len(set(entries)) == len(entries)
          and len(d["entries"]) == len(D0["entries"]) + 60 and not (set(foods[len(D0["foods"]):]) & old_f)
          and not (set(entries[len(D0["entries"]):]) & old_e), (tail(r), len(nf), len(foods) - len(set(foods))))
    one_req = c.moved("applied", "big-a.json")["applied"]["entries"]
    check("ids: within one request the 20 entry ids are distinct and each new food has its own id",
          len(set(one_req)) == 20 and len({e["foodId"] for e in d["entries"] if e["id"] in one_req}) == 20, one_req[:3])
    check("ids: a food added once is never an entry id and no food id equals an entry id", not (set(foods) & set(entries)))


# ── fuzz ──────────────────────────────────────────────────────────────────────
def scenario_fuzz():
    rng = random.Random(20261020)
    with_per100 = [f for f in D0["foods"] if "per100" in f]
    today = datetime.date.fromisoformat(TODAY)
    c = Case("fuzz")
    expect = {}                                               # entry order -> (per100, grams)
    reqs = {}
    for n in range(10):
        items = []
        for i in range(20):
            g = rng.choice([rng.randint(1, 5000), round(rng.uniform(0.1, 999.9), 1)])
            if i % 2 == 0:
                items.append({"foodId": rng.choice(with_per100)["id"], "grams": g})
            else:
                p = {"kcal": round(rng.uniform(0, 900), 2)}
                for k in ("protein", "carbs", "fat", "sugars", "salt", "satFat", "fibre"):
                    if rng.random() < 0.8:
                        p[k] = round(rng.uniform(0, 100), rng.choice([0, 1, 2, 3]))
                items.append({"food": {"name": f"Fuzz {n}-{i}", "brand": rng.choice(["", "Acme"]), "per100": p}, "grams": g})
        date = (today - datetime.timedelta(days=n * 5)).isoformat()
        reqs[f"fuzz-{n:02d}.json"] = {"request": f"fuzz {n}", "date": date, "meal": ["breakfast", "lunch", "dinner", "snacks"][n % 4], "items": items}
        c.put(f"fuzz-{n:02d}.json", reqs[f"fuzz-{n:02d}.json"])
    r = c.run()
    d = c.doc()
    foods = {f["id"]: f for f in d["foods"]}
    mism = []
    count = 0
    for name, q in reqs.items():
        body = c.moved("applied", name)
        if not body:
            mism.append((name, "not applied", (c.moved("rejected", name) or {}).get("error")))
            continue
        by_id = {e["id"]: e for e in d["entries"]}
        for it, eid in zip(q["items"], body["applied"]["entries"]):
            e = by_id[eid]
            per100 = foods[e["foodId"]]["per100"] if "foodId" in it else it["food"]["per100"]
            count += 1
            if e["totals"] != oracle(per100, it["grams"]) or e["grams"] != it["grams"] or e["date"] != q["date"] or e["meal"] != q["meal"]:
                mism.append((eid, it["grams"], e["totals"], oracle(per100, it["grams"])))
    check(f"fuzz: {count} entries from 10 requests x 20 items (existing and new foods, random grams and nutrients) match the decimal oracle",
          r.code == 0 and count == 200 and not mism, (tail(r), mism[:2]))
    return c


# ── 8 and 9. the real app ─────────────────────────────────────────────────────
def day_eaten(doc, date):
    return sum(e["totals"]["kcal"] for e in doc["entries"] if e["date"] == date)


def browser_scenarios(valid_doc, valid_req, fuzz_doc):
    try:
        import acceptance as A
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001 - the harness cannot load: say why
        skip("the app accepts the result, and the sync merge keeps it", f"playwright or tests/acceptance.py cannot be imported ({type(e).__name__}: {e})")
        return
    srv, _, url = A.start_site()
    errors = []

    def init(text):
        return ("if (!sessionStorage.getItem('inbox')) { sessionStorage.setItem('inbox', '1'); "
                f"localStorage.setItem('pantry.v1', {json.dumps(text)}); }}")

    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception as e:  # noqa: BLE001
                skip("the app accepts the result, and the sync merge keeps it", f"Chromium cannot start ({type(e).__name__}: {str(e)[:120]})")
                return
            # the phone before the request: only the base document
            ctx, page = A.phone(browser, errors, "inbox-before", text=1.0, init=init(BASE_BYTES.decode("utf-8")))
            A.open_today(page, url)
            before_left = A.kcal_left(page)
            ctx.close()
            check("browser: the base document opens in the app with 1,304 kcal eaten on the day (896 left)", before_left == "896", before_left)

            # 8. the result in the real app
            text = valid_doc.read_text(encoding="utf-8")
            ctx, page = A.phone(browser, errors, "inbox-valid", text=1.0, init=init(text))
            A.open_today(page, url)
            problem = page.evaluate("() => Pantry.problem()")
            doc = json.loads(text)
            check("browser: the app opens the document with the inbox entries and Pantry.problem() is null", problem is None, problem)
            eaten = day_eaten(doc, TODAY)
            left = f"{2200 - math.floor(eaten + 0.5):,}"
            shown = A.kcal_left(page)
            tot = page.locator('[data-screen="today"] .today-tot').inner_text().replace("\n", " ")
            check(f"browser: the day of the request shows the new entries' kcal in its total (eaten {eaten:.1f}, {left} kcal left)",
                  shown == left and tot.strip().startswith(f"{math.floor(eaten + 0.5):,}"), (shown, tot))
            body = page.locator('[data-screen="today"]').text_content()
            check("browser: Today lists the new foods by name", "Greek Yoghurt Natural" in body and "Chicken Grilled" in body, body[:200])
            same = page.evaluate("() => JSON.stringify(Pantry.doc()) === JSON.stringify(JSON.parse(localStorage.getItem('pantry.v1')))")
            check("browser: the app keeps the document as stored (nothing rewritten on load)", same is True)
            ctx.close()

            ctx, page = A.phone(browser, errors, "inbox-fuzz", text=1.0, init=init(fuzz_doc.read_text(encoding="utf-8")))
            A.open_today(page, url)
            got = page.evaluate("""() => {
                const d = Pantry.doc(), foods = new Map(d.foods.map(f => [f.id, f])); const bad = []; let n = 0;
                for (const e of d.entries) { if (!e.id.includes('-dot')) continue; n++;
                    const t = Pantry.totals(foods.get(e.foodId), e.grams), ks = Object.keys(t);
                    if (ks.length !== Object.keys(e.totals).length || ks.some(k => !Object.is(t[k], e.totals[k]))) bad.push([e.id, e.totals, t]); }
                return { problem: Pantry.problem(), n, bad: bad.slice(0, 3), nbad: bad.length }; }""")
            check("browser: 200 generated entries open in the app, and every totals equals the app's own Pantry.totals(food, grams)",
                  got["problem"] is None and got["n"] == 200 and got["nbad"] == 0, got)
            ctx.close()

            # 9. the sync merge keeps the inbox entries
            phone_doc = json.loads(BASE_BYTES.decode("utf-8"))
            phone_doc["entries"].append({"id": "2026-10-20-ptest1", "date": TODAY, "meal": "snacks", "foodId": FA["id"], "amount": "50 g",
                                         "grams": 50, "totals": {"kcal": 77.1}})
            ctx, page = A.phone(browser, errors, "inbox-merge", text=1.0, init=init(dumps(phone_doc).decode("utf-8")))
            A.open_today(page, url)
            has_merge = page.evaluate("() => !!(window.PantrySync && typeof PantrySync.merge === 'function')")
            if not has_merge:
                skip("browser: sync merge", "window.PantrySync.merge is not exposed in this tree")
            else:
                res = page.evaluate("""remote => {
                    const local = Pantry.doc(); const m = PantrySync.merge(local, remote, {});
                    let refused = null; try { Pantry.change(() => m, { dirty: false }); } catch (e) { refused = String(e.message || e); }
                    return { merged: m, refused, problem: Pantry.problem(), stored: JSON.stringify(Pantry.doc()) === JSON.stringify(m) }; }""", doc)
                m = res["merged"]
                want_e = {e["id"] for e in phone_doc["entries"]} | {e["id"] for e in doc["entries"]}
                want_f = {f["id"] for f in phone_doc["foods"]} | {f["id"] for f in doc["foods"]}
                m_e, m_f = [e["id"] for e in m["entries"]], [f["id"] for f in m["foods"]]
                new_e = [e["id"] for e in doc["entries"][len(D0["entries"]):]]
                new_f = [f["id"] for f in doc["foods"][len(D0["foods"]):]]
                check("browser: a phone document without the inbox entries, merged with the repo document that has them (changed = {}), keeps all "
                      "of them and the phone's own entry, with no duplicates",
                      set(m_e) == want_e and len(m_e) == len(set(m_e)) and set(new_e) <= set(m_e) and "2026-10-20-ptest1" in m_e, (len(m_e), len(want_e)))
                check("browser: the merge keeps the inbox's new foods (source label, servings []) once each",
                      set(m_f) == want_f and len(m_f) == len(set(m_f)) and set(new_f) <= set(m_f)
                      and all(f["source"] == "label" for f in m["foods"] if f["id"] in new_f), (len(m_f), len(want_f)))
                kept = {e["id"]: e for e in m["entries"]}
                check("browser: the merged inbox entries are the repo's, field for field",
                      all(kept[e["id"]] == e for e in doc["entries"][len(D0["entries"]):]))
                eaten = day_eaten(m, TODAY)
                left = f"{2200 - math.floor(eaten + 0.5):,}"
                page.wait_for_timeout(200)
                check("browser: the app accepts the merged document (Pantry.change does not refuse it, problem null) and Today's total includes "
                      f"the inbox entries and the phone's own ({left} left)",
                      res["refused"] is None and res["problem"] is None and A.kcal_left(page) == left, (res["refused"], res["problem"], A.kcal_left(page)))
            ctx.close()
            browser.close()
    finally:
        srv.shutdown()
    check("browser: no console or page errors", not errors, "\n".join(errors[:5]))


def main():
    global BASE_BYTES, D0, FA, FNOPER, FMOZ
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    if not TOOL.is_file():
        check("tools/pantry_inbox.py exists", False, str(TOOL))
        return 1
    BASE_BYTES = build_base()
    D0 = json.loads(BASE_BYTES.decode("utf-8"))
    FA, FNOPER, FMOZ = D0["foods"][0], D0["foods"][1], D0["foods"][4]
    check("the base document from the fixture holds 9 entries and 7 foods; one food has no per100",
          len(D0["entries"]) == 9 and len(D0["foods"]) == 7 and "per100" not in FNOPER and "per100" in FA, (len(D0["entries"]), len(D0["foods"])))
    valid = guarded("valid request", scenario_valid)
    if valid:
        guarded("idempotence", scenario_idempotent, *valid)
    guarded("rejections", scenario_rejections)
    guarded("boundaries", scenario_boundaries)
    guarded("amount label", scenario_amount_label)
    guarded("reused foods", scenario_reuse)
    guarded("several requests", scenario_mixed)
    guarded("bad documents", scenario_bad_documents)
    guarded("ids", scenario_ids)
    fuzz = guarded("fuzz", scenario_fuzz)
    if valid and fuzz:
        # scenario_idempotent rewrote the valid case's data file; the document of the first run is rebuilt cleanly for the app
        c = Case("for-app")
        c.put("meal-1.json", valid[1])
        c.run()
        guarded("browser", browser_scenarios, c.data, valid[1], fuzz.data)
    else:
        skip("browser checks", "the valid-request or fuzz scenario did not run")
    print(f"{len(FAILS)} failed ({CASES[0]} cases in {WORK})")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
