# Notes

The first file of the project and the one place for ideas. Nothing here is binding; what holds
becomes Blueprint. Dump freely, then sort: v1 is the simplest complete version, and everything it
doesn't need moves to the *Backlog*. Eko points out when the v1 list grows past that.

Started 2026-10-20 from a TarikOS session; background and sources in
`D:/TarikOS/knowledge/concepts/hermes-ile-market-alisverisi-fizibilite.md`.

## Goal
Tarık's own food log, built from the MyNetDiary features he actually uses, that also knows what
is in his kitchen: what he bought (Coles receipts) minus what he logged eating. Once a week Hermes
posts a visual "running out this week" list to Discord. Built for Tarık, public since 2026-10-24 (any stranger can use it). The workout app
(`D:/Projects/Calisthenics-App`) stays separate (Tarık 2026-10-24: the workout app stays a separate app, built the Pantry way).

## Riskiest assumption
Bought − logged gives a stock number close enough to trust. Logging is ~80% accurate (near 100% in
training periods), meals out are not from the kitchen, and a receipt line ("Coles Tuna Chunks
185g ×4") must map to a log line ("Tuna chunks with olive oil blend, 140 g"). Cheapest test:
backfill 2–3 weeks of real Coles receipts and real log entries, compute stock, and ask Tarık what
is actually in the kitchen.

## Acceptance
- <to fill with Tarık>
- (eye) <to fill with Tarık>

## What we know (2026-10-20)
- **Barcodes and per 100 g values are online for both stores (checked 2026-10-20 in Opera):**
  Woolworths `GET /apis/ui/product/detail/{stockcode}` returns `Barcode` (EAN-13) and
  `NutritionalInformation` per serving and per 100 g; its search API also returns `Barcode`.
  Coles product pages carry `gtin` and a "Per 100g/ml" nutrition table in `__NEXT_DATA__`
  (search results do not). Unofficial endpoints, fetched from a normal browser session; they may change.
- **Coles receipts, in-store and online, item by item:** coles.com.au/account/orders → "Instore
  purchases" (Flybuys-linked), 6 pages × 20 receipts, all Coles Darwin; every receipt lists product,
  quantity and price. The page loads them as JSON from
  `GET /api/bff/orders?status=in-store&pageNumber=N&pageSize=20`; a bare `fetch` returned 401
  "missing subscription key" (the site adds a key header), so it needs a logged-in browser session.
  Online order confirmation mails in Gmail (no-reply@coles.com.au) also list every item.
  Woolworths: Tarık shops there too (2026-10-21); past orders incl. in-store exist (route in
  `reports/2026-10-21-woolworths-research.md`).
- **MyNetDiary today:** free version on his phone; Tarık created an account on 2026-10-20 (backup,
  web access; free yearly Excel export per MyNetDiary help, untested). No export in the app menu.
  Log entries carry brand, store and amount: "Australian mozzarella cheese shredded by Coles, 150g",
  "Washed white potato by Woolworths, 350g", "Margherita family pizza by McCain, 500g".
- **Barcode data:** Open Food Facts is free but thin for Australia (Coles eggs and tuna found,
  McCain family pizza not). Since Tarık eats the same things, a personal product list seeded from
  Coles receipts, each label read once, covers most of it.
- **No official cart or checkout API** at Coles or Woolworths; auto-checkout is out (see Backlog).

## How Tarık logs today (screen recording, `references/mynetdiary-logging-2026-10-20.mp4`)
1. Dashboard: calorie budget 2,200, eaten / over, per-meal totals (Breakfast, Lunch, Dinner,
   Snacks), carbs / protein / fat bars with grams and "over/left", a 7-day bar strip.
2. Tap a meal → "Search and Log Food" (also: Copy From Yesterday's Lunch, Meal Scan, Suggest Meals).
3. The search screen opens on **"Frequent lunch foods"** (his staples, per meal) and
   **"Latest foods"**; each row shows kcal for its last amount ("590cals / 1000 g").
4. Tap a food → amount in grams with **preset chips from the pack size** (350g, 500g, 1000g, g,
   serving) and live kcal → Save. Toast "logged to Lunch on 19 Oct".
5. Barcode button exists; not used in the recording.
So the core loop is: meal → pick a frequent food → grams → save. Few taps, no typing.

Tarık's own rules (2026-10-20): a product (or a meal) is scanned by barcode **once**, then always
picked from the frequent list; a food he logged before offers its earlier grams, otherwise he types
them. He logs the **raw** weight, and the cooking oil as its own line. So foods carry raw per-100 g
values, no cooked conversion is needed, and raw grams subtract straight from pack stock.

## Ideas
- Frequent foods per meal + gram chips are the whole logging UI; search and barcode for new items.
- New product without data: photo of the nutrition panel, a model reads it once.
- Stock per product = bought (receipts) − eaten (log, converted to the pack unit).
- Weekly Discord image from Hermes: items with days left, react to correct ("ran out" / "still have").

## Decided (Tarık, 2026-10-20)
- **Stack:** single-file PWA like Calisthenics-App (index.html + sw.js, localStorage, GitHub
  sync, GitHub Pages); Android only, "hafif". Camera barcode via Chrome Android's built-in
  `BarcodeDetector` (HTTPS, `ean_13`), no library (works on his phone, Tarık 2026-11-15). Open-sourcing is
  just a public repo. Native (Kotlin/Flutter) rejected: an APK to build and sideload.
- **Calorie math:** raw weight + oil as its own line (above).
- **Eating out:** left out of v1, or logged loosely by ingredients. History shows he has logged
  restaurant meals as one item ("Whopper junior by Burger King", "2X Chicken Royale and 2X Medium
  Chips"), so such foods simply never touch kitchen stock.
- **v1 = the food log app** (MyNetDiary replacement). Stock from receipts and the weekly Discord
  list are 1.1.0, after a spike tests "bought − logged" on 2–3 real weeks (riskiest assumption).
- **Data:** on the phone (localStorage), synced to a private GitHub data repo with a fine-grained
  token, the way Calisthenics-App syncs to Calisthenics-Data. App repo "Pantry" private with
  GitHub Pages, like Calisthenics-App; made public when Tarık open-sources it. (The planned 1.2.0 merge
  was dropped on 2026-10-24: Calisthenics-App stays its own repo.)
- **History:** all 464 MyNetDiary days are imported, so past days are real in the day strip.
- **New product:** scan → look up the barcode in a catalogue built from Coles and Woolworths
  product data → Open Food Facts → else type the label's per 100 g values once. Label photo read by
  a model: not planned (maybe 1.3.0, Tarık).
- **Acceptance (Eko's proposal, Tarık did not object):** a full week logged only in Pantry; a
  frequent food takes ≤ 3 taps; any past day opens from the strip with its overage right; (eye) the
  screen matches the final prototype on the phone.
- **UI language:** English (Tarık, 2026-10-20); food names are English already and the repo may go public.

## MyNetDiary history (pulled 2026-10-20)
`references/mynetdiary-history-2026-10-20.json` (gitignored, personal data): every day from
2025-07-14 to 2026-10-20, **464 days, 0 gaps, 2,722 entries, 115 distinct foods**. Each entry:
meal, food name and brand, amount as typed ("185 g", "4 eggs", "2 scoops"), grams, kcal, ~24
nutrients (protein, fat, carbs, fiber, sodium…) and the food's serving list. 137 entries have no
grams (ml drinks, restaurant "servings") but still carry kcal. Pulled from the signed-in web app's
`GET /muiGetMeals.do?date=YYYY-MM-DD` (free account, one call per day, ~2 s each, in Opera).
So v1 starts with his real food list, per-meal frequent lists and last grams; nothing to type in.
Coverage per entry: kcal, protein, carbs, fat, sugars, sat fat and sodium on ~98 %; fiber 83 %;
vitamins, minerals and cholesterol only on ~20 % (generic foods, not Coles labels). Not in it:
water (no such trackable), barcodes, body weight history (another endpoint), steps (Samsung Health), the 100+ other nutrients
MyNetDiary lists (only what the food's label carries). Targets read: 2,200 kcal, carbs 45 %,
protein 20 %, fat 35 %, salt 5.8 g.
Top staples: butter 5 g (316×), Coles tuna 185 g (225×), chicken breast raw 350 g, Coles basmati
100 g, iceberg blend 300 g, tzatziki 125 g.

## Open questions
- Where it runs: Coles session lives in Tarık's Opera on the PC; can Hermes (Azure) fetch receipts?

## Screens
Tarık uses one screen in MyNetDiary: the calorie budget, the list of foods to add, and the amount
screen a tap opens. Prototype v2 `design/screens.html` (2026-10-20), after his notes on v1 ("biraz
fazla kalabalık", MyNetDiary-like but original, illustrations welcome, visuals over text, only
protein / carbs / fat up front, "o alttaki bar hoşuma gidiyordu"):
1. **Bugün:** the anchor box holds a plate ring (kcal left, orange) and the four meals with their
   kcal; three macro bars; the last 7 days as bars against the 2,200 line, today orange; a bottom
   "Akşama ekle" button and a barcode button.
2. **Meal list:** search + barcode, his frequent foods for that meal, each with a food drawing,
   "350 g, 378 kcal" and a **+** that logs the last amount in one tap.
3. **Gram sheet:** drawing, his most used amounts as chips, grams, kcal, the food's protein / carbs
   / fat as one split bar; salt, sugar, fiber, sat fat and the rest under "Tüm besinler".
Open: the drawing style (A thin line, B flat greys, C flat natural colours), Tarık picks.
No stock screen in v1: the weekly Discord list covers stock (Tarık, 2026-10-20).

## Dot inbox (2026-12-12)
Eko's phone agent logs a meal only when Tarık asks in words: it writes `inbox/<name>.json` to Pantry-Data, whose `inbox` Action runs `tools/pantry_inbox.py` (format in its docstring; tests `tests/test_inbox.py`). New foods it makes use source `label` and brand "Dot estimate"; the app's sync merges them by id.

## Backlog
Not scheduled yet, in order: the first item is the first candidate for the next wave. A scheduled wave
is in `docs/TASKS_INDEX.md`, what shipped is in `CHANGELOG.md`.

- 2026-10-20: stock (bought − logged) and Hermes' weekly Discord list: 1.1.0, after the spike in Blueprint.
- 2026-10-20: new product from a photo of its label read by a model: maybe 1.3.0 (Tarık).
- 2026-10-20: water, steps: not tracked in v1.
- 2026-10-20: adding to the Coles/Woolworths trolley; no official API, browser automation is fragile.
- 2026-10-20: body weight, not in v1 (Tarık no longer weighs in); it was to come with the workout-app merge, so
  since 2026-10-24 it stays an open idea on its own.
- 2026-10-21: the full Coles and Woolworths catalogue (95 Coles product pages behind the bot check, 22 open Woolworths
  lines in `.tmp/purchases/woolworths-review.json`): a later version, not a priority; scanning already works (Tarık
  tried cacık and tuna). 68 products went to Pantry-Data's catalogue on 2026-10-21.
- 2026-10-21: an APK (TWA or Capacitor): not now; the installed PWA already runs as an app. Revisit if the web barcode reader fails his five packs (Tarık).

### Not doing
- 2026-10-20: auto-checkout with a virtual card; saves one tap, adds the riskiest step. Payment stays with Tarık.
- 2026-10-20: merge with the workout app (1.2.0, Tarık). 2026-10-24: merge dropped (Tarık 2026-10-24: the workout app
  stays a separate app).
