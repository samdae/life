# 32. App: 정부 혜택, the pipeline

Code: `life/apps/benefits/pipeline/` and `life/apps/benefits/prompts/`

The pipeline turns what was collected (chapter 31) into what the pages show (chapter 30): sections
into items, items into a verdict for each member, verdicts into the day's briefing. It is where the
app calls a model, so most of it is about calling as little as possible and never trusting what
comes back without a quote.

```
pending sections   -> gate -> extract -> quotes, resolve, upsert   -> items           (policy.db)
catalog entries    -> facts, household, screen -> items by code    -> items           (policy.db)
items + a profile  -> point -> match: prefilter, triage, judge, classify, questions
                                                                   -> matches, questions (member)
matches            -> brief (no model)                             -> briefing, push  (member)
```

## Modules

| module | job | model | public names |
|---|---|---|---|
| `gate.py` | what the extraction reads, decided by code | no | `reference_reason`, `line_hash`, `line_hashes`, `new_lines_view`, `compact`, `backfill_seen_lines`, `owner_terms`, `relevance`, `REFERENCE_TITLE`, `REFERENCE_SKIP_NOTE`, `SEEN_SKIP_NOTE`, `MIN_LINE_CHARS`, `PARTIAL_MAX_NEW`, `CONTEXT_LINES`, `GAP` |
| `extract.py` | reads pending sections into extracted items | normal | `extract_pending`, `DOMAIN_LABELS` |
| `quotes.py` | checks the quotes of an extracted item; a body's quotes as evidence rows | no | `verified_copy`, `evidence_rows` |
| `resolve.py` | which stored item an extracted item is | normal | `resolve`, `fallback_change_summary`, `MATCH_THRESHOLD`, `MAX_CANDIDATES` |
| `upsert.py` | writes extracted items: new, base, amendment | (resolve) | `upsert_extracted`, `MAX_AMENDMENTS`, `OTHER_PART_NOTE` |
| `lifecycle.py` | statuses that follow from the calendar | no | `refresh_item_statuses`, `upcoming_dues`, `ENDED_REASON` |
| `catalog_facts.py` | a 정부24 service's region and codes | no | `facts`, `region_map`, `sido_key`, `squash`, `split_kinds`, `SIDO`, `LOCAL_TYPES`, `GENDER`, `INCOME`, `TARGET`, `FAMILY`, `BUSINESS`, `NONE_OF_THESE`, `CODE_LABELS`, `PERSONAL_KINDS` |
| `catalog_household.py` | the household as the codes see it | no | `Household`, `Trait`, `AGE_DEPS`, `CODE_FIELDS` |
| `catalog_screen.py` | whether a service may apply | no | `screen`, `Screen`, `dep_keys` |
| `catalog_items.py` | a service as an item | no | `materialize`, `render_text`, `detail_url`, `change_summary`, `TEXT_PARTS`, `DETAIL_URL` |
| `catalog.py` | the whole catalog for one member, and the decisive questions | no | `refresh`, `prefilter`, `blocking_report`, `QUESTION_TEXT`, `QUESTION_WHY`, `ENDED_REASON` |
| `point.py` | POINT, the memo the judge reads | high | `ensure_point`, `profile_json_text`, `unknown_fields_text`, `plain_profile_list` |
| `triage.py` | the fast first look at catalog items | normal | `triage`, `brief_of`, `profile_lines`, `views` |
| `match.py` | judges which items apply; opens questions | high | `match_all`, `pending_count`, `is_valid`, `todo_out_of_date`, `source_text_for_item`, `open_questions` |
| `classify.py` | grade facts and use pattern of a shown benefit | normal | `classify_shown`, `grade_of`, `chips_of`, `card_of`, `normalize_until`, `job_seeking`, `hidden_kinds`, `set_kind_hidden`, `interests_text`, `PATTERNS`, `BASES`, `HEALTH`, `KINDS`, `KIND_LABELS`, `HIDEABLE_KINDS`, `SHOWN_VERDICTS` |
| `arrange.py` | tiers, categories, what is left out, the first button | no | `tier_of`, `category_of`, `group_by_category`, `left_out_reason`, `unsettled`, `period_end`, `period_ended`, `use_action`, `TIERS`, `TIER_IDS`, `FIELDS`, `DOMAIN_CATEGORIES`, `OTHER_CATEGORY`, `CATEGORY_ORDER`, `UNSETTLED`, `PERIOD_ENDED`, `LEFT_OUT_REASONS` |
| `brief.py` | the daily briefing | no | `build_briefing`, `entry_order`, `wallet_ending`, `SECTIONS` |
| `daily.py` | the daily run | | `run_daily`, `ready`, `ready_members`, `ALL_STEPS`, `MEMBER_STEPS`, `EXTRACT_SHARE` |
| `cli.py` | the commands `run-daily`, `extract`, `match`, `brief` | | `register`, `WAIT_POLL_SECONDS` |

What the refactor's stage 1 split (the code is the same, proved by comparing every definition):

- `catalog.py` (855 lines) → `catalog_facts.py`, `catalog_household.py`, `catalog_screen.py`,
  `catalog_items.py` and `catalog.py`. The first three read nothing from a database.
- `upsert.py` (443 lines) → `quotes.py`, `resolve.py` and `upsert.py`.

`match.py` (330 lines), `classify.py` (257) and `daily.py` (238) stay whole: each does one job from
its first line to its last (`match.py`: one judging run; `classify.py`: the tags and the grade
computed from them; `daily.py`: the steps of one run).

The pipeline uses from the core (chapters 10 and 11): `life.core.llm.provider` (`LLMProvider`,
`Budget`, `render_prompt`, `load_schema`, `LLMError`, `LLMOutputError`, `LLMQuotaError`,
`BudgetExhausted`; the grades `high` and `normal`), `life.core.evidence` (`quote_in_text`,
`evidence_windows`), `life.core.profile.fields` and `life.core.profile.eval`
(`evaluate_conditions`, `snapshot_deps`, `deps_unchanged`), `life.core.push`. The modules that log
do so under `life.pipeline`.

## The stored item

An item's `body` is the extracted item without the keys that are columns (`title`, `aliases`,
`kind`, `summary`, `status`, `confirmed`, `effective_from`, `effective_to`, `tax_year`): `audience`,
`conditions`, `benefit`, `actions`, `changes`, `source_note`, with a `quote_verified` boolean on
every condition, on `benefit`, on every action and every change; plus
`base: {document_id, section_id, source_id, doc_url, as_of}` and `amendments: [...]`. An item made
from the 정부24 catalog also has `catalog: {...}` (below).

An item has a **base** (the body extracted from one document) and **amendments** (what later
documents said about the same item). A press release or a government proposal usually covers only
part of a rule, so it must not replace the detailed base that came from a guide or a booklet, and a
proposal must not flip the status of a rule that is in force. The base is replaced only by a newer
version of the document family it came from.

## Extraction (`extract.py`) and the gate (`gate.py`)

```python
def extract_pending(policy_conn, provider, *, budget: Budget, limit: int | None = None,
                    document_id: int | None = None, profile: dict | None = None,
                    profiles: list[dict] | None = None) -> dict
```

For each section with status `pending` (only those of `document_id` when it is given), after the
gate below: `budget.spend()`, render the `extract` prompt, run it with `schema=load_schema("extract")`
and `tier="normal"`, call `upsert_extracted`, set the section to `extracted`, record its line hashes
with `add_seen_lines` and call `refresh_document_extraction_status`.

**The gate.** Government material says the same thing many times: a booklet, its detailed edition,
a Q&A and an infographic next to a summary; this year's guide repeating most of last year's; a
press release for every group of taxpayers. So code decides what the model reads. Before the loop,
`gate.backfill_seen_lines` records the lines of every section extracted before line tracking existed
(only while `seen_lines` is empty; catalog documents are left out). Then, per section, in this
order:

1. **Reference editions.** `gate.reference_reason`: a document whose title matches `REFERENCE_TITLE`
   (책자, 상세본, 상세 설명, 문답, Q&A, 질의응답, 인포그래픽, 카드뉴스, 영문, English) is set to
   `skipped` with `REFERENCE_SKIP_NOTE` when its source has another current document (not
   superseded, not skipped) whose title does not match. The parentless HTML page that links the
   files does not count as that other document. Board sources are never skipped this way. Counted
   in `skipped_reference`.
2. **Lines already read.** A line counts when it has at least 8 characters after NFKC and
   whitespace folding (`gate.line_hash`); shorter lines (bullets, numbers) are neither seen nor new.
   `gate.new_lines_view(text, seen)` gives `(text to read, new lines, counted lines)`:
   - no counted line is new → `skipped` with `SEEN_SKIP_NOTE` (counted in `skipped_seen`);
   - more than 0.6 of the counted lines are new (`PARTIAL_MAX_NEW`) → the whole section is read;
   - otherwise only the new lines with 2 lines of context on each side (`CONTEXT_LINES`), the pieces
     joined by `\n[…]\n` (a **partial** read, counted in `partial`). The heading sent to the model
     gets ` (이미 읽은 부분은 […]로 줄였습니다)`, and `upsert_extracted` gets `partial=True`.

   A section with no counted line at all is read whole.
3. **News that says nothing about the family.** Only with a profile, only for board sources:
   `gate.relevance(title, text, terms)` counts the distinct owner words in the title and the first
   4000 characters, where `terms` is the union of `gate.owner_terms(profile, today)` over `profile`
   and every one of `profiles` (the daily run passes the profiles of the members whose benefits are
   searched, so a post goes on when it speaks to any of them). Below `settings().extract_min_score`
   the section stays `pending` (counted in `deferred`) and is scored again on the next run, so a
   profile change can bring it in. `owner_terms` adds the words of every possibility for each
   unknown value, so an empty profile lets every post through; a few words (지원금, 바우처, 누구나,
   모든 국민, 전 국민) are always in.
4. **Noise.** `gate.compact` removes page-number lines, table-of-contents leader lines and short
   lines (8 to 60 characters) repeated as running headers, and folds blank runs. The compacted text
   is what the model reads and what quotes are checked against.

Measured on the owner's data on 2026-12-07: of 815,203 pending characters, 179,962 are read;
reference editions skipped account for 603,808 characters, and 4 news posts wait.

- **Order.** Reference material first, so that an item gets its base from the detailed source and
  news about it arrives as an amendment: by the kind of the document's source (`file`, then `page`,
  then `board`), then document id, then seq. `limit` cuts this list.
- A section whose document has been superseded by a newer version is set to `skipped` ("더 새로운
  버전의 문서가 수집되어 읽지 않습니다") without a call; so is one whose text file is missing or
  empty ("본문 파일이 없거나 비어 있습니다"). A section whose document or source is gone is `error`.
- `LLMOutputError` → the section is `error` with the detail; the next section goes on. An exception
  while storing → `error` ("저장 중 오류: …"), and the next goes on.
- `LLMQuotaError`, `BudgetExhausted` or any other `LLMError` → stop and return with `stopped` set to
  `"quota"`, `"budget"` or `"llm_error"`. The section stays `pending`.
- Prompt placeholders: `doc_title`, `doc_publisher`, `doc_published_at`, `doc_basis`, `domain`,
  `section_heading`, `today`, `field_dictionary` (`fields.describe_for_llm()`), `section_text`. A
  missing title, publisher, date or heading is rendered as `미상`. `domain` is rendered in Korean
  (`DOMAIN_LABELS`: `tax` 세금, `benefit` 지원금·복지, `realestate` 부동산·대출, `business` 사업자).
  `doc_basis`: `"<tax_year>년 귀속 자료 (전년도 기준)"` when `document.meta.basis ==
  "previous_year"` (`"전년도 기준 자료"` when the meta has no tax year), otherwise `"현행"`.
- Returns `{'sections': n, 'items_new': n, 'items_updated': n, 'errors': n, 'stopped': str | None,
  'skipped_reference': n, 'skipped_seen': n, 'partial': n, 'deferred': n}`.

Three rules of the `extract` prompt matter to the later steps. For a "전년도 기준" document the
dates printed in it are last round's, so they go to `due_text` (for example "전년도 기준
2026.2.28.까지") with `due` null, while the recurring procedure and the things to prepare are still
extracted. For a "현행" document one-off filing or payment dates that have already passed are not
extracted, and a schedule with several dates lists only the ones still to come. In a schedule table
(one line per month, day and event, such as the tax calendar) events of the same kind become one
item with one dated action per remaining date, and nothing that is not for corporations only may be
left out, monthly events included. Without the last rule the whole-year calendar, read in January,
came back without several monthly filings (14 items); with it they are all there (22 items with
about 150 quotes, every one verified, in one call of five to six minutes). An item with many dates
is what judging and the briefing expect: the verdict names the next date, and is written again when
that date has passed.

## From extracted to stored (`quotes.py`, `resolve.py`, `upsert.py`)

```python
def upsert_extracted(policy_conn, provider, extracted_items: list[dict], *, document: dict,
                     section: dict | None, section_text: str, domain: str,
                     budget: Budget, partial: bool = False) -> dict
    # {'new': n, 'updated': n, 'verified': n, 'stale': n}
    # partial: the section was read as its new lines only. An `update` of an item that is not
    # revived is then always an amendment: the base came from a whole text, and the new lines
    # alone would lose the rest. New items and `same` are handled as usual.
def verified_copy(item: dict, section_text: str) -> dict        # quotes.py
def evidence_rows(body: dict) -> list[dict]                     # quotes.py
def resolve(policy_conn, provider, items: list[dict], domain: str, budget: Budget) -> list[dict]
    # resolve.py: one decision per item: {'kind': new|same|update|different, 'cand', 'summary'}
def fallback_change_summary(old: dict, new: dict) -> str        # resolve.py
```

Per call (the items of one section):

1. **Evidence** (`quotes.verified_copy`). Every quote is checked against `section_text`
   (`quote_in_text`) and `quote_verified` is recorded on the element. A condition whose quote is not
   verified gets `hard = False` (it can no longer reject anyone automatically).
   **Proposals.** When `document.meta.proposal` is true, every item of the call gets
   `confirmed = False`, and a status of `시행중` or `시행예정` becomes `예고`, whatever the model
   wrote: what a government proposal says is never final.
2. **Resolve** (`resolve.resolve`; it writes nothing). Candidates =
   `search_items(title, domain=domain, limit=5, statuses=None)`, also trying each alias, keeping the
   best score per candidate.
   - No candidate at or above `MATCH_THRESHOLD` (0.35) → `new`.
   - A candidate with score 1.0 whose comparable content equals the extracted one → `same`, no
     call. Comparable content: status, confirmed, effective dates, tax_year, the three benefit
     texts, and the sorted lists of (condition field, op, value_json, text) and (action text, due).
   - Otherwise the item needs a decision: a 1.0 candidate whose content differs (a real change, or
     only different wording?) or candidates between 0.35 and 1.0. All such items of the call are
     decided in **one** `resolve` run (`tier="normal"`, one `budget.spend()`). Each pair carries a
     compact description of both sides: title, aliases, kind, summary, status, confirmed, effective
     dates, tax_year, the benefit texts, the condition texts with their values and the action texts
     with their due dates; a candidate that has amendments also lists their `as_of` and
     `change_summary`. The prompt placeholder `pairs_json` is
     `[{"new_index": <index in the items>, "new": {...}, "candidates": [{"key": ..., ...}]}]` with
     at most `MAX_CANDIDATES` (3) candidates per item. A decision whose `match_key` is not among
     that item's candidates is treated as `different`, and so is an item the model returned no
     decision for. `LLMOutputError` on the run → all the ambiguous items are `different` (a
     duplicate is better than a wrong merge). `LLMQuotaError`, any other `LLMError` and
     `BudgetExhausted` go up to the caller, and nothing of this call has been applied at that
     point: everything is resolved before anything is applied.
3. **Apply** (`upsert.py`).
   `doc_as_of = document.meta.get("as_of") or document.published_at or document.fetched_at[:10]`.
   - `new` or `different` → `insert_item` with `unique_item_key` (this document becomes the base;
     `as_of = doc_as_of`), then `add_evidence`.
   - `same` → `touch_item_verified`, with `stale=True` when `doc_as_of < (item.as_of or "")`. The
     stored wording stays as it is. (Not for a revived item, see below.)
   - `update` from **another part of the base document** (the same document row, another section;
     not for a revived item) → nothing is thrown away. A booklet names a deduction in its list of
     changes, in the chapter about it and again among the questions, and each part says something
     the others do not. The part that says more carries the base: compare `_weight` = the total
     length of the condition texts, the action texts and the three benefit texts (`changes` is left
     out: a list of changes is short on the rule itself). When the new part is heavier, it becomes
     the base and the item's columns come from it, and what the base said until now is kept as an
     amendment (its own section id, `change_summary` = `OTHER_PART_NOTE`, "같은 문서의 다른 부분에
     나온 내용입니다."; an amendment this same section left earlier is dropped). Otherwise the new
     part is added as an amendment like any other. Either way a new version is written.
   - `update` from a **restatement** of the base → when `doc_as_of >= (item.as_of or "")`:
     `update_item` with the new extraction as the base (`as_of = doc_as_of`; only the amendments
     whose `as_of` is later than `doc_as_of` are kept), then `add_evidence`. When the document is
     older: `touch_item_verified(stale=True)`, content unchanged. A document is a restatement when
     it has the same URL as the base document (a newer version of that address, or the base's own
     section read again), or it comes from the same source as the base document, that source's
     kind is `page` or `file`, and the two documents have the same **title family**: the title
     after NFKC and lower-casing, keeping only Hangul syllables and ASCII letters. One page source
     carries several different files (a booklet, leaflets, a summary of changes), and each year's
     edition has a new URL and a new year in its title; only a new edition of the same kind of
     document replaces the base (`2025년 … 신고안내(책자)` → `2026년 … 신고안내(책자)`).
   - **Revived item.** When the stored item has status `종료` and the extracted one has another
     status, the item starts over from this document, whatever its source and whether the decision
     was `same` or `update`: it is applied like a restatement (and, like one, only when the document
     is not older than the item's `as_of`). A yearly deadline that ended last year comes back this
     way when the next calendar is published.
   - `update` from any other document, and every `update` from a partial read → an **amendment**:
     `{document_id, section_id, doc_url, doc_title, as_of, change_summary, summary, status,
     confirmed, effective_from, effective_to, tax_year, conditions, benefit, actions, changes}` is
     added to `body["amendments"]`, sorted by `as_of`, keeping the newest `MAX_AMENDMENTS` (10). It
     replaces an amendment with the same `doc_url` when that one came from the same section or from
     an older version of the document; amendments from other sections of the same document stay.
     Then `update_item` with the item's columns unchanged (title, aliases, summary, kind, status,
     confirmed, dates, tax_year, basis_note, as_of) and the new body, then `add_evidence`.
   - `change_summary` comes from the resolve decision. Where there is none,
     `resolve.fallback_change_summary` builds a short Korean line in code naming what differs
     (status, confirmed or not, the start and end dates, the tax year, the three benefit texts:
     "상태 시행예정 → 시행중, 한도 … → …"), or "조건이나 세부 내용이 보완되었습니다." when none of
     those differ.
   - The evidence rows of a new version are always rebuilt from the whole body, base and
     amendments (`quotes.evidence_rows`), so that the current version's evidence is complete: one
     row per element that has a quote, `field` is the path (`conditions[0]`, `benefit`,
     `actions[1]`, `changes[0]`, `amendments[2].conditions[0]`), `claim` is the element's text (the
     quote when it has none), `verified` its `quote_verified`, and `document_id` / `section_id`
     come from `base` or from the amendment.
4. **Basis note.** It follows the base: when the base document has
   `meta.basis == "previous_year"` the note is `"<tax_year>년 귀속 자료 기준입니다. 올해 개정 여부는
   확인이 필요합니다."` (the year is the item's `tax_year`, else the document's; without a year the
   note starts `"전년도 자료 기준입니다."`), otherwise `None`. An amendment leaves the note as it is.

## Statuses by the calendar (`lifecycle.py`)

```python
def refresh_item_statuses(policy_conn, *, today: date | None = None) -> dict   # {'started': n, 'ended': n}
def upcoming_dues(body: dict, day: str) -> list[str]
    # the action dates of the base and the amendments that are on `day` or later, earliest first
```

Status changes that follow from the calendar alone; no model. For every item with status `시행중`
or `시행예정`:

- **One-off items end.** An item of kind `deadline` or `procedure` without a `basis_note`, whose
  base actions all have a `due` date, ends the day after its last date: the latest of the base
  action dues, the dated action dues and `effective_to` of its amendments, and the item's
  `effective_to`. `end_item(ended_at=today, reason="기한이 지났습니다.")`. An item with an undated
  base action, or with no date at all, is left alone, and so is everything extracted from last
  year's material (its dates are not in `due`).
- **Scheduled items start.** A confirmed `시행예정` item (one that has a base document) whose
  `effective_from` is today or earlier becomes `시행중` through `update_item` (a new version with
  the change summary "시행일(<date>)이 되어 시행 중으로 바뀌었습니다."), so it is judged again and
  the briefing shows it as changed.
- A rule or benefit whose `effective_to` has passed is **not** ended automatically: it still
  matters for the year-end settlement that follows.

`match` and `brief` (the steps and the commands) call `refresh_item_statuses` first.

## The 정부24 catalog (`catalog*.py`; no model)

The catalog lists about 11,000 services, far too many to read. Code rules out what certainly does
not concern the household, makes items of the rest, and asks the few profile values that many
services wait on.

**Facts of a service** (`catalog_facts.facts(entry, regions) -> dict`, kept in the item body):
`{local, sido, sigungu, region_known, agency, kinds, codes, age_from, age_to}`.

- `local`: the agency type is one of `LOCAL_TYPES` (광역시도, 시군구, 교육청, 지방공기업,
  지방출자_출연기관). Its province and city come from the agency name (`sido_key` knows the 17
  provinces under their current and former names, `SIDO`), and for local corporations and
  foundations from `region_map(entries)`: agency code → region, built from the governments in the
  catalog. `region_known` is false when neither tells.
- `codes`: the condition codes marked `"Y"`, without the age range (`JA0110`, `JA0111` → `age_from`,
  `age_to`). `kinds`: 사용자구분 split on `||` or `,` (`split_kinds`). The code groups are the tuples
  `GENDER`, `INCOME`, `TARGET`, `FAMILY`, `BUSINESS`; `CODE_LABELS` names the codes in Korean.

**The household** (`catalog_household.Household(profile, as_of)`). `traits[code] = (value, ask,
deps)`: `value` is True when someone in the household has the trait or may have it, False when the
profile rules it out, None when unknown; `ask` are the input fields that would settle an unknown;
`deps` the values a "no" rests on. Traits it cannot see in the profile (신규전입, 난임 of a married
couple up to 45) are True. `alone()` and `ages()` (age spans of the owner, spouse, children, an
expected baby and dependent parents) serve the gender, one-person and age checks. `AGE_DEPS` and
`CODE_FIELDS` say which profile values the age range and each code are read from.

**The screen** (`catalog_screen.screen(f, profile, as_of, *, house=None) -> Screen(result, reasons,
deps, missing)`). It is lenient on purpose: a service fails only when the profile shows for certain
that nobody in the household fits. Checks:

- region: a local service of another province, or of another city in the owner's province, fails;
  an unknown own region is `unknown`; a local service whose region cannot be told is `skip` (not
  made into an item; 0 such services on 2026-12-07);
- business: a service only for businesses (by 사용자구분, or only business codes) fails when the
  owner is certainly not in business and plans no 창업;
- age: fails when no household member's age span meets `age_from`–`age_to`;
- code groups (gender, income band, target, family type): a group passes when none or all of its
  codes are marked, or one of the marked codes is "해당사항없음" (`NONE_OF_THESE`: `JA0322`,
  `JA0410`), or any marked trait is True; it fails when every marked trait is False.

A fail anywhere wins, then skip, then unknown (with the union of the fields to ask).
`dep_keys(f)` lists every profile value the screen of a service reads (the region when local,
`AGE_DEPS` when it has an age range, business fields, `CODE_FIELDS` of each marked code); a verdict
on a catalog item rests on them too, so a move to another region, or a change of a value a
service's codes rest on, judges the service again.

**Items** (`catalog_items.materialize(conn, entry, f) -> 'new' | 'updated' | 'same'`). The service
text is rendered by code (`render_text`: name, agency, then `[지원 대상]`, `[선정 기준]` and the
other parts of `TEXT_PARTS`) and stored as a document of the source (`raw/<source key>/...txt`, one
section, both marked extracted, `meta.catalog` set, `as_of` = the date of 수정일시). The item
(domain `benefit`, or `business` for a business-only service; kind `benefit`; status 시행중;
confirmed) gets `audience` = 지원대상, one text condition = 선정기준 (never hard), `benefit` =
지원내용, one action from 신청방법 and 신청기한 (`due_text`), each with the first line of its part
as the quote, checked against that text, and `body.catalog = {source, service_id, agency,
agency_type, support_type, field, url, views, facts, digest}` (`url` is the service's own
상세조회URL, else the plus.gov.kr detail page, `detail_url`). `same` when the entry's `content_hash`
equals the hash stored on the link (`catalog_entries.item_hash`) and the item has not ended. An
update keeps only the amendments newer than the listing, and its change summary names the parts
that changed (`change_summary`: "정부24에서 지원 내용이(가) 바뀌었습니다.", or "정부24 서비스 정보가
갱신되었습니다." when none of the text parts did); a service that comes back after leaving the list
gets "정부24 목록에 다시 올라왔습니다.".

**Decisive questions** (`catalog.py`). For every `unknown` service the missing fields are counted.
A field that at least `settings().catalog_question_min` services wait on, that has a text in
`QUESTION_TEXT`, is not in the profile and was not dismissed before, is asked as an item-less
question (`why` = `QUESTION_WHY`, "정부24 혜택 N건이 이 답에 따라 갈려요"), most-waited first, until
`settings().max_open_questions` are open. An open item-less question whose field nothing waits on
any more is deleted. A field the member dismissed is waived: services waiting only on it pass.

`catalog.refresh(policy_conn, me_conn, *, as_of) -> {entries, pass, fail, unknown, waiting, skip,
new_items, updated_items, ended_items, questions}` (`unknown` stays 0: an unknown service is counted
as `pass` or `waiting`; `questions` is the number opened now):

1. End the items of entries that left the catalog (`ENDED_REASON`, "정부24 서비스 목록에서
   빠졌습니다.").
2. Screen every active entry with the member's profile; count what the unknown ones wait on.
3. Ask (above).
4. An unknown service that waits on nothing being asked counts as `pass` (the triage looks at it);
   one that waits on an asked field counts as `waiting`.
5. Materialize every `pass` entry and every entry that already has an item (so an item stays
   current even when a profile change rules it out now; judging marks it 비해당 from the same
   facts).

`catalog.prefilter(item, profile, as_of, *, house=None)` returns `(why, snapshot_deps(deps))` when
the screen of the item's facts fails, else `None`. `catalog.blocking_report` gives counts only (how
the catalog screens for a profile and which fields block); nothing calls it today.

Measured on 2026-12-07 with a made-up profile (one employee in 경기도 고양시, married, one small
child, income band given): 458 of 10,899 services pass.

## POINT (`point.py`)

```python
def ensure_point(me_conn, provider, *, budget: Budget) -> str
def profile_json_text(profile) -> str      # fields.profile_for_llm as JSON
def unknown_fields_text(profile) -> str    # one "- key: label" line per unknown input field, or 없음
def plain_profile_list(profile) -> str     # "- label: value" lines of the known values
```

POINT is a memo for the judge about what to watch for this profile; the member never sees it. An
empty profile → `""` without a call. Otherwise the stored point for the current profile hash is
returned, or one is made with the `point` prompt (`tier="high"`, one `budget.spend()`; placeholders
`today`, `profile_json`, `unknown_fields`) and saved. On any `LLMError` or `BudgetExhausted` it
returns `plain_profile_list(profile)` and does not save it.

## Judging (`match.py`)

```python
def match_all(policy_conn, me_conn, provider, *, budget: Budget, as_of: date | None = None,
              force: bool = False) -> dict
    # {'kept': n, 'prefiltered': n, 'triaged': n, 'triaged_out': n, 'judged': n, 'classified': n,
    #  'questions': n, 'pending': n, 'stopped': str | None, 'skipped': str | None, 'catalog': {...}}
def pending_count(policy_conn, me_conn, *, as_of: date | None = None) -> int
    # current items whose match is missing or no longer valid; 0 for an empty profile
def is_valid(match: dict | None, profile: dict, as_of: date) -> bool
def todo_out_of_date(match: dict, day: str) -> bool
def source_text_for_item(policy_conn, item: dict, *, max_chars: int) -> tuple[str, str]
    # (windows, full): the text shown to the model and the full text quotes are checked against
def open_questions(policy_conn, me_conn, *, as_of: date | None = None) -> int   # the number opened
```

There is one match row per item version. A row is **valid** (`is_valid`) while both hold:

- `deps_unchanged(match.deps, profile, as_of=...)`. `deps` records the profile values the verdict
  rested on, so a profile change re-judges only the items that depended on the changed fields, and
  answering one question does not throw every verdict away.
- not `todo_out_of_date(match, day)`: no dated step of the verdict has gone by since the verdict
  was written (`judged day <= due < day`, the judged day being the Asia/Seoul date of
  `created_at`). A verdict names dates in its headline and its steps: the monthly return due on the
  10th, the first of two instalments. The day after such a date the item is judged again, so the
  briefing never carries a headline about a date that is past. A date that was already past when
  the verdict was written does not count, so that judging again cannot repeat itself.

`source_text_for_item`: the sections named by the item's current-version evidence rows (when there
are none, the sections of its non-stale `item_sources`), in id order. `full` is their texts joined
with a blank line. `windows` is `evidence_windows` applied per section with that section's verified
quotes, sharing `max_chars` evenly between the sections.

`match_all`, in order:

- Empty profile → `{'skipped': 'empty_profile', ...}`.
- `stats['catalog'] = catalog.refresh(policy_conn, me_conn, as_of=...)`: the 정부24 services that
  may concern the member become items, and decisive questions are opened. A `Household(profile,
  as_of)` is built once for the prefilter.
- For every current item (`list_items()`), with `m = get_match(item_id, current_version)`:
  - `m` is valid and `force` is false → counted in `kept`.
  - **Prefilter.** A catalog item (`body.catalog` is set) that `catalog.prefilter` rules out, or an
    item read from documents whose body has no amendments (an amendment may have loosened a
    condition, so such items always go to the model) and for which
    `evaluate_conditions(body.conditions, profile, as_of=...)` returns `fail` →
    `save_match(verdict='비해당', stage='prefilter', importance=3, why=..., deps=...)`, where `why`
    names the failed condition and the profile value ("조건 '…'을(를) 충족하지 않습니다 (프로필
    <label>: <value>)") and `deps` is `snapshot_deps` over the fields it rested on.
  - otherwise it waits for the model. Items with no match for their current version go first, then
    the ones to judge again, each group by item id.
- Items read from documents are queued as they are. Catalog items first go through `triage.triage`
  (`tier="normal"`); the ones it keeps are queued after the document items, most viewed first. When
  triage stopped with `quota` or `llm_error`, nothing is judged in this call.
- **Packs.** The queue is judged in packs: at most `settings().judge_batch` items, and a new pack
  starts when the source windows plus the item JSON of the next item would push the pack over
  `settings().judge_batch_chars` (a pack always has at least one item). Source text is read only
  when its pack is next. One `budget.spend()` and one `tier="high"` run of the `judge` prompt per
  pack. Placeholders: `today`; `profile_json` (`profile_json_text`); `unknown_fields`
  (`unknown_fields_text`); `answered_questions` (answered questions that have no `field_key`, newest
  30, as `- 질문: … / 답: …` lines, or `없음`); `point_md` (the stored POINT, or `없음`);
  `source_index` (one `- <item key>: sources/<n>.txt` line per item); `items_json` (per item: key,
  title, summary, kind, status, confirmed, tax_year, basis_note and the body; for a catalog item
  only key, title, summary, agency, support_type, `source: "정부24 서비스 목록"` and its amendments,
  because its source file already holds the service text). `files` holds `sources/<n>.txt` per
  item: the `windows` text from `source_text_for_item(..., max_chars=settings().judge_source_chars)`.
- For each result with a known `item_key`: its `quotes` are checked against that item's `full`
  source text; `unverified` = any quote failed, and every todo entry is marked with it; `deps =
  snapshot_deps(used_fields ∪ the fields of the item's conditions ∪ the fields in missing ∪
  catalog_screen.dep_keys(body.catalog.facts) for a catalog item)`; `save_match(stage='llm', ...)`.
  Results for unknown keys are ignored. Items the model left out stay without a valid match and are
  retried on the next run.
- `LLMOutputError` on a pack → skip the pack. `LLMQuotaError`, `BudgetExhausted` or any other
  `LLMError` → stop, with `stopped` set to `"quota"`, `"budget"` or `"llm_error"`.
- Unless triage or judging stopped with `quota` or `llm_error`: `classify.classify_shown(...)` gives
  the shown verdicts that have none their tags; `stats['classified']` is the number tagged.
- **Questions** are opened at the end of every call, also when nothing was judged
  (`open_questions`, reported as `questions`), a few at a time:
  - Only the `missing` entries of valid verdicts `정보부족` or `불확실` count: an answer could
    change those.
  - First, an open question that belongs to an item and that no such verdict asks any more (by its
    `field_key`, or by its text when it has none) is deleted (`delete_question`): the item was
    judged again without it, or has ended. The questions of items that are waiting to be judged
    (again) stay, and so do questions without an item.
  - Then questions are opened until `settings().max_open_questions` are waiting, taking the items
    by importance and then id: `open_question` (`field_key` only when it is a known input field;
    `why` = the item title; `item_id` set). What does not fit is opened by a later call, once the
    member has answered or dismissed some.

  The first real run, before these rules, opened 33 questions for 29 items, most of them about
  things that plainly did not concern the profile. The limit is the backstop; the `judge` prompt
  carries the rules that prevent it (below).
- `pending` = items still without a valid match when the function returns.

What the `judge` prompt asks for, in short, because the rest of the app leans on it:

- `해당` when the person belongs to the group the item is for and meets every condition the profile
  can show. Details the profile cannot hold (the size of the rented home, whose name is on the
  contract, whether the employer pays an allowance) do not block the verdict: they go into `todo`
  as things to check.
- `비해당` when a condition fails, and also when the profile shows the person is not in the group
  at all: someone who only works as an employee has none of the filing duties of a business,
  someone with no home pays no tax on homes. Rare exceptions are not chased with questions.
- Optional schemes most people are not in (a particular fund, a special career) are `비해당` when
  the profile has no sign of them, with the one case in which they would apply written in `why`.
  They show up on the 걸러낸 것 page, which is where a miss can be caught.
- `정보부족` only when the person is in the group and one or two facts decide it, at most two
  questions per item, preferably about a profile field that is still unknown. A question asks what
  the person did, in plain words instead of tax terms ("did you sign a purchase contract or a loan
  agreement", not "did you draw up a taxable document").
- What nobody can know yet (an amount that only the year-end settlement will produce) is not asked:
  the item is `해당` and the check goes into `todo`.
- A `정보부족` or `불확실` item that probably does not apply has importance 3, so its question waits
  behind the others (`open_questions` takes items by importance).
- A general rule that is the same for everybody is `해당` with importance 3.
- Steps whose date is before `today` (= `as_of`) are left out, and a step that recurs on other
  dates is given for the nearest round only.

Measured on 2026-12-03 with the same 29 items and the same test profile (an employee who rents, one
small child): before these rules `정보부족` 25, `비해당` 3, `해당` 1 and 33 questions; after them
`비해당` 17, `해당` 7, `정보부족` 5 and 5 questions, with the same 17 items filtered out in two runs
in a row. Three batches, about 160 seconds.

## Triage (`triage.py`): the fast first look at catalog items

The screen leaves a few hundred services. Judging each in full with the smart model would cost more
than a day's tokens, so the 일반-grade model first sees a short card per service, many at a time, and
drops what plainly does not concern the household.

```python
def brief_of(item: dict) -> dict      # {key, title, agency, type?, summary (120 chars), for? (지원대상, 160 chars)}
def profile_lines(profile, as_of) -> str   # known values only, one `- key: value` line each (no memo fields,
                                           # no focus_areas: what one cares about is no condition)
def views(item: dict) -> int               # body.catalog.views
def triage(me_conn, provider, items, profile, phash, as_of, budget, stats, *, force=False) -> list[dict]
```

- An item with a stored triage (`get_triage` for its current version) whose `deps` are unchanged is
  not sent again: kept → returned; dropped → the `비해당` verdict is written again (it may have
  been cleared by an answer that did not touch the triage's deps). `force` sends every item again.
- The rest, most viewed first, go in batches of `settings().triage_batch` to the `triage` prompt
  (`tier="normal"`, one `budget.spend()` per batch; placeholders `today`, `profile_lines`,
  `items_json`). The prompt: keep what may plausibly apply, drop only what is clearly for others or
  only a procedure; an unknown value means keep; when in doubt keep.
- Each result: `deps = snapshot_deps(used_fields ∪ catalog_screen.dep_keys(facts))`,
  `save_triage(keep, why, deps)` (`why` is "간단 검토에서 제외" when the model gave none). A dropped
  item gets `save_match(verdict='비해당', stage='triage', why='간단 검토: <why>', importance=3)`, so
  it shows on the 걸러낸 것 page. Counted in `triaged` and `triaged_out`.
- `LLMOutputError` skips the batch; `BudgetExhausted`, `LLMQuotaError` and other `LLMError` stop
  with `stopped` set. Items not looked at wait for the next run.
- Returns the kept items, most viewed first.

A drop stands until one of its deps changes or `match --force` is run.

## Tags and the grade (`classify.py`)

About half of what the judge shows is the same for everybody (the judge rule above gives such items
`해당` with importance 3), and job programs pass on age alone. To sort them without judging again,
every shown verdict gets **tags** from the 일반-grade model: facts only, from which the code computes the
grade (asking a model "is this important" drifts from call to call; facts drift less). The same
call gives the use pattern: "applied" fits a one-off step, not a benefit that is used again and
again for a while (parking for pregnant drivers, a train discount). The judge prompt and its output
stay as they are, so verdicts made before this existed need no new judging.

```python
PATTERNS = ("once", "repeat", "yearly", "ongoing")
KINDS = ("support", "duty", "job", "program", "counsel", "facility", "other")
KIND_LABELS = {"support": "받는 혜택", "duty": "해야 할 일", "job": "일자리", "program": "교육·체험",
               "counsel": "상담·안내", "facility": "시설 이용", "other": "그 밖"}
HIDEABLE_KINDS = ("job", "program", "counsel", "facility", "other")
def card_of(item: dict, match: dict) -> dict
    # {key, title, type? (catalog support_type), agency?, summary (160), for? (body.audience, 160),
    #  benefit (body.benefit.text, 400), apply (the body.actions texts with their due_text,
    #  joined with " / ", 300), mine (match.headline)}
def interests_text(profile: dict) -> str
    # the profile's focus_areas (관심 분야, 없음 left out), focus_note, planned_events and
    # planned_events_note as lines, or 없음
def normalize_until(value: str | None) -> str | None
    # 'YYYY-MM-DD' kept when it is a real date, 'YYYY-MM' -> the last day of that month, else None
def classify_shown(policy_conn, me_conn, provider, *, budget: Budget, as_of: date | None = None,
                   stats: dict | None = None) -> int     # the number of matches given tags
def job_seeking(profile: dict) -> bool | None
    # True when employment_types has "무직·구직 중" or planned_events has "이직·퇴사";
    # None when employment_types is unknown; else False
def grade_of(tags: dict | None, profile: dict, hidden: Iterable[str] = (),
             category: str | None = None) -> int | None
def chips_of(tags: dict | None, profile: dict | None = None,
             category: str | None = None) -> list[str]  # ["내 조건", "돈", "건강", "관심사"], those that hold
FOCUS_CATEGORIES: dict[str, tuple[str, ...]]     # 관심 분야 → the categories (arrange.category_of) it takes in
def focus_categories(profile: dict) -> set[str]  # the categories of the profile's focus_areas
def interest_of(tags: dict, profile: dict | None, category: str | None) -> bool
    # tags.interest, or `category` is one of focus_categories(profile)
def hidden_kinds(me_conn) -> list[str]          # kv 'hidden_kinds' (a JSON list), unknown kinds dropped
def set_kind_hidden(me_conn, kind: str, hidden: bool) -> list[str]   # ValueError unless in HIDEABLE_KINDS
```

- Candidates: current items whose current-version match is valid (`match.is_valid`), has verdict
  `해당` or `불확실`, and has no `tags`; by importance, then item id.
- Batches of `settings().classify_batch` to the `classify` prompt (`tier="normal"`, one
  `budget.spend()` per batch; placeholders `today`, `profile_lines` = `triage.profile_lines`,
  `interests` = `interests_text`, `items_json` = the cards). Result per item (`classify.json`):
  `item_key`, `pattern`, `how`, `until`, `until_text`, `basis` (`mine` | `anyone`), `money` (bool),
  `health` (`benefit` | `desk` | `none`), `kind` (one of `KINDS`), `interest` (bool).
- `basis`: `mine` when the person gets it because of conditions they meet (age, household, income,
  work, housing, a status); `anyone` when anybody gets it, also when living in the region is the
  only condition. `money`: money changes hands (a grant, an allowance, a reduction, a discount, a
  deduction, a refund, a tax to file or pay). `health`: `benefit` for a health service the person
  receives (a check-up, a vaccination, help with medical costs), `desk` for a health counselling or
  information desk. `interest`: it ties in with the profile's `focus_areas`, `focus_note` or
  `planned_events`.
- Pattern: `once` one application or filing and it is over; `repeat` registered or issued once,
  then received each time it is used for a period (a discount, reserved parking, priority use);
  `ongoing` applied for once, then received regularly while eligible (an allowance, a standing
  reduction); `yearly` done again every year. `how`: for `repeat` what to do each time, for
  `ongoing` how it arrives, only from the material; otherwise empty. `until`: the last day for this
  person when the profile lets it be counted, else null. `until_text`: the period as the material
  states it, or empty.
- Each result with a known key and valid enum values: `set_match_tags(match id, {pattern, how
  (stripped), until: normalize_until(until), until_text (stripped), basis, money, health, kind,
  interest})`. Results with unknown keys or values are ignored; those matches stay without tags and
  are tried again on the next run.
- `BudgetExhausted`, `LLMQuotaError`, `LLMError` stop the pass (`stats['stopped']` set the way
  `match_all` sets it, when `stats` is given and nothing stopped before); `LLMOutputError` skips
  the batch.

`grade_of`:

- `None` when `tags` is `None`.
- 3 when `tags.kind` is in `hidden`, or `tags.kind == "job"` and `job_seeking(profile)` is `False`
  (unknown does not lower it).
- `mine = basis == "mine"`; `strong = money or health == "benefit" or interest_of(tags, profile,
  category)`: a benefit whose category (`arrange.category_of(item)`, given by the callers) is one the
  member's 관심 분야 take in is of interest whatever the model said, so picking a 관심 분야 raises
  those benefits at once, with no new model call. 노후·연금 takes in no category (the model reads it).
  `chips_of` puts 관심사 by the same rule.
- 1 when `mine and strong`; 2 when `mine or strong`; else 3.

## Layout (`arrange.py`): tiers, categories, what is left out, the first button

Pure code with no model and no database behind it; `brief.py` and the pages (`views.py`) use it.

```python
FIELDS = ("생활안정", "주거·자립", "보육·교육", "고용·창업", "보건·의료", "행정·안전", "임신·출산",
          "보호·돌봄", "문화·환경", "농림축산어업")          # 정부24 서비스분야
DOMAIN_CATEGORIES = {"tax": "세금", "realestate": "부동산·대출", "business": "사업자"}
OTHER_CATEGORY = "기타"
def category_of(item: dict | None) -> str        # domain category, else body.catalog.field, else 기타
def group_by_category(rows, category) -> list[dict]   # [{'name', 'rows'}], biggest first, ties in
                                                       # CATEGORY_ORDER; rows keep their order
TIERS = ({id:'mine', title:'나한테 해당하는 것'}, {id:'maybe', title:'해당할 수도 있는 것'},
         {id:'worth', title:'챙겨볼 만한 것'}, {id:'reference', title:'참고', folded: True})  # with hints
def tier_of(verdict, grade) -> str   # grade 3 -> reference; 불확실 -> maybe; grade 1/None -> mine; else worth
UNSETTLED = "확정 안 됨"; PERIOD_ENDED = "신청 기한 지남"
def unsettled(item) -> bool          # status '예고' or not confirmed
def period_end(text) -> str | None   # last day of a period written with its year
def period_ended(item, day) -> bool  # every undated step's due_text is such a period, all before day
def left_out_reason(item, day) -> str | None   # PERIOD_ENDED, then UNSETTLED, else None
def use_action(tags) -> dict         # {'state', 'label', 'again', 'note'}
```

Lists read in two levels: first how useful an item is (a tier, from the verdict and the grade), then
what it is about (a category). Two kinds of item are not shown at all: ones whose content is not
settled yet and 정부24 services whose application period names a year and has ended. Both come back
by themselves when the item changes, because a new version is judged again.

- `period_end` finds the dates that carry a year (`2026.3.31`, `2026-03-31`, `2026년 3월 31일`,
  `2026. 3월`, `2026.03`; a month alone means its last day). It reads the text as a period only when
  what is left after removing those dates is connecting words (부터, 까지, 마감, 신청, 접수, 기간,
  모집, 중순, 초순, 하순) and punctuation; a single date with 부터 or a trailing `~`/`-` is an open
  start, not an end. Anything else is `None` and the item stays: "상시신청", "11월", "사업공고에
  따름", "2026.1.1부터", and "채취일로부터 6개월 (2025.1.1. 이후 채취한 자)", whose date is a
  condition. Steps with a `due` are left to `lifecycle.py`.
- `use_action`: kind `other` → 확인함 (`done`, `again` when yearly, note "확인했다고 표시했어요.");
  kind `duty` → 올해 함 when yearly (`again`), 하고 있어요 when ongoing (`done`, not the wallet),
  else 했어요; any other kind → 쓰는 중 (`using`, repeat), 받는 중 (`using`, ongoing), 올해 함
  (`done`, `again`, yearly), else 신청함 (note "신청했다고 표시했어요."). `note` is `None` where the
  front end's own note fits (using, the yearly note).

## The briefing (`brief.py`)

```python
def build_briefing(policy_conn, me_conn, *, day: date | None = None) -> dict
def entry_order(entry: dict) -> tuple      # grade (1, then none and 2, then 3), importance, due, title
def wallet_ending(policy_conn, states, day) -> list[dict]
```

There is no weekly list (it was removed on 2026-12-08 with the past-briefing pages, the only place
it showed); what was filtered out is on the 걸러낸 것 page at any time. Past daily briefings stay in
the table only to tell what is new or changed and what to count.

`build_briefing` saves and returns `{'id', 'day', 'title', 'body', 'entry_count', 'notify_count'}`.
No model. Entries come from the match of the current version of each current item, with verdict
`해당` or `불확실`, minus the items the member's mark hides (`state_hides`: `ignored`, `using`,
`done` except those whose `until_day` is today or earlier, `later` while snoozed). When the current
version has no match yet, the entry is built from `latest_match_for_item` (the verdict on an older
version). An entry whose match is no longer valid (the profile changed, or one of its dates has gone
by), or belongs to an older version, is still shown, with `stale: true`, until the item is judged
again. Items for which `arrange.left_out_reason(item, day)` gives a reason are left out of the
entries and the counts; `body.left_out` says how many.

`body`:

```json
{
  "day": "2026-12-03",
  "generated_at": "2026-12-02T22:30:00Z",
  "notify_count": 3,
  "open_questions": 2,
  "left_out": 2,
  "sections": [
    {"id": "urgent",    "title": "기한이 가까운 것",          "entries": []},
    {"id": "new",       "title": "새로 해당되는 것",          "entries": []},
    {"id": "changed",   "title": "바뀐 것",                  "entries": []},
    {"id": "uncertain", "title": "해당 여부가 불확실한 것",    "entries": []},
    {"id": "ongoing",   "title": "계속 해당되는 것",          "entries": []},
    {"id": "reference", "title": "참고",                     "entries": []}
  ],
  "wallet": {"using": 2, "ending": [{"item_id": 7, "title": "...", "until": "2026-12-09"}]}
}
```

Entry:

```json
{
  "item_id": 12, "item_key": "tax.월세액-세액공제", "title": "월세액 세액공제",
  "headline": "...", "why": "...", "verdict": "해당", "status": "시행중", "confirmed": true,
  "importance": 1, "due": "2026-12-31", "unverified": false,
  "todo": [{"text": "...", "due": "2026-12-31", "documents": ["..."], "unverified": false}],
  "change_summary": null, "basis_note": null, "stale": false, "item_version": 3,
  "tags": {"pattern": "repeat", "how": "...", "until": "2028-03-31", "until_text": "...",
           "basis": "mine", "money": true, "health": "none", "kind": "support", "interest": false},
  "grade": 1, "fresh": false, "changed": true, "category": "세금"
}
```

- `fresh` = the previous daily briefing did not have the item; `changed` = it had it with a lower
  `item_version` (then `change_summary` is filled from `item_versions`, whatever the section);
  `category` = `arrange.category_of(item)`. Briefings built before these keys existed are read
  (`views.briefing_view`) with `fresh = section == 'new'`, `changed = section == 'changed'`.
- `tags` are the match's tags, or `null` when it has none yet; `grade` is
  `classify.grade_of(tags, profile, hidden_kinds, arrange.category_of(item))` (`null` without tags).
- `wallet`: the number of items in state `using`, and those of them whose `until_day` is between
  today and `settings().wallet_notice_days` days ahead (`wallet_ending`).
- `todo` = the steps of the verdict, without the dated steps whose date has passed. When that would
  leave nothing, the steps are kept as they are: they are all the verdict has.
- `due` = the earliest todo due date that is today or later. When there is none and the verdict is
  out of date (`match.todo_out_of_date`: not judged again yet because the run had no calls left),
  `due` is the item's own next date, `lifecycle.upcoming_dues(body, day)[0]`, if it has one.
  Otherwise `null`: a verdict written after its dates had passed is taken at its word, because the
  item's other dates may be for somebody else (the later deadline for businesses under 성실신고확인,
  for example).
- An entry goes to exactly one section, first match wins: `reference` (grade 3), `urgent` (due
  within `settings().urgent_days`), `changed`, `new`, `uncertain` (verdict `불확실`), `ongoing`. "In
  the previous briefing" looks at every section, `reference` included.
- Inside a section the entries are sorted by `entry_order`.
- `notify_count` counts only entries whose grade is 1 or `null`: entries in `new` + entries in
  `changed` + urgent entries that were not urgent in the previous briefing or are due within 3
  days; plus questions opened since the previous briefing + `wallet.ending` items that the previous
  briefing's `wallet.ending` did not have.
- Sections decide the notify count only. The pages do not draw them: they draw tiers and categories
  (`views.briefing_view`, chapter 30), working the grade out again with the hidden kinds and the
  profile of the moment, so hiding a kind takes effect without building the briefing again.
- Title: `"M월 D일 브리핑"`.

## The daily run (`daily.py`)

```python
ALL_STEPS = ("collect", "parse", "extract", "point", "match", "brief", "push")
MEMBER_STEPS = ("point", "match", "brief", "push")
def ready(profile: dict) -> bool          # fields.completeness(profile)["enough"]: the 30% rule
def ready_members(family_conn) -> list[dict]   # active members that are ready, each with "profile"
def run_daily(*, steps: Sequence[str] = ALL_STEPS, provider: LLMProvider | None = None,
              max_llm_calls: int | None = None) -> dict
```

- The run works on a family connection (`runs` is the family's). `collect`, `parse` and `extract`
  run once. `point`, `match`, `brief` and `push` run for each ready member in turn (a member whose
  own fields are filled under 30% gets no benefit search, no briefing and no benefit push), on that
  member's connection, with a sub-budget of an equal share of the calls and tokens left (the last
  member gets whatever remains); what a member's sub-budget used is added to the run's budget. The
  stats keep `steps[name]` for each step: for a member step it is that member's result when one
  member is ready, `{"members": {name: result}}` when several are, `{"skipped":
  "no_member_ready"}` when none is; `members` lists the ready members' names; an error of a member
  step carries `member`.
- It refuses to start when `has_running_run('daily')`: `{'skipped': 'already_running'}`.
- One `Budget(max_llm_calls or settings().max_llm_calls_per_run)` is shared by all model steps; its
  token limit is what is left of today's cap (`max_llm_tokens_per_day`). When `match` is among the
  steps, `extract` runs with a sub-budget of at most half the run's calls and half the tokens left
  (`EXTRACT_SHARE = 0.5`, at least 1 call), so that a large backlog of documents cannot keep the
  verdicts from being made; what it does not use goes back to the shared budget. Without `match` it
  may use everything.
- `extract` gets the ready members' profiles (`profiles=`) for the news gate; with no ready member
  there is no gate.
- Each step is wrapped: an exception in one step is logged and recorded in the stats
  (`errors: [{step, error, member?}]`), and the remaining steps still run. After a step stopped for
  `quota` or `llm_error`, later model steps are skipped (recorded as `{"skipped": <reason>}`) but
  `brief` and `push` still run. A step that stopped because its budget ran out does not skip the
  later steps.
- `collect` also calls `seed_sources`. `match` and `brief` first call
  `lifecycle.refresh_item_statuses`. The `point` step records `{"chars": n}`, the `brief` step
  `{"entries": n, "notify_count": n}`, the others what their function returns. `collect`, `parse`
  and `push` record `{"skipped": "not_available"}` when their module cannot be imported.
- `push`: when today's daily briefing has `notify_count > 0` and `pushed_at` is null, it sends
  `life.apps.benefits.pushes.send_briefing_push(me_conn, briefing)` and calls `mark_briefing_pushed` (when
  something was sent or nothing failed). It skips with `nothing_to_send`, with `no_subscriptions`,
  or with `left_to_morning_push` while `push.digest_pending(me_conn, now)` says the day's morning
  push has not gone yet: the morning push carries the benefits together with the day's to-dos. A
  run that ends after the morning push, or at night, pushes on its own. The words of the push are
  in `life/core/push.py`.
- The run is recorded in `runs`: status `error` when every step that ran failed, `partial` when a
  step failed or a model step stopped (quota, budget or an LLM error), else `ok`. The stats also
  carry `stopped`, `llm_calls`, `status` and `unknown_steps` (names that are not steps). The stats
  dict is returned. An exception outside the steps finishes the run as `error` and is raised.

The scheduled runs are two tasks of `scripts\register-tasks.ps1` (the shell's), on weekdays: "Life
Collect" at 03:00 (`run-daily --steps collect,parse,extract --wait 60`) and "Life Judge" at 05:00
(`run-daily --steps point,match,brief,push --wait 120`). They run at dawn so that their model calls
do not hold up the chat by day (one call at a time), and each has the per-run call cap. The run
started by hand from the server is chapter 30 ("The run started by hand").

## Commands (`cli.py`)

`register(subparsers)` adds:

- `run-daily [--steps a,b | --steps a b] [--max-llm-calls N] [--wait MINUTES]`: both spellings of
  `--steps` work, because PowerShell turns an unquoted `a,b` into two arguments; an unknown step
  is refused ("알 수 없는 단계입니다: …"). `--wait` first waits, looking once a minute
  (`WAIT_POLL_SECONDS`), until no daily run is going, and gives up with exit 1 "앞의 작업이 N분 안에
  끝나지 않아 시작하지 않았습니다." after that long: the dawn judging run waits so for the
  collecting run. Exit 1 also when a run is already going or the run's status is `error`.
- `extract [--limit N] [--doc ID] [--all-news] [--max-llm-calls N]`: passes the first member's
  profile for the news gate unless `--all-news` or `--doc` is given, and prints the gate counts
  (reference editions and already-read sections skipped, partial reads, news posts waiting).
- `match [--force] [--max-llm-calls N]`: `refresh_item_statuses`, `ensure_point`, `match_all` for
  the first member (`connect_me()`); prints one line for the catalog (entries, possible, ruled out
  by code, waiting on an answer, items made, changed and ended) and the counts of the run.
- `brief`: `refresh_item_statuses`, `build_briefing` for the first member; prints the sections with
  their headlines.

When a step stops on its budget the command says that the call count or today's token cap was used
up and that the rest continues on the next run. The first ingestion of the seed sources is about 50
sections (47 on 2026-12-03), more than one daily run's 40 calls: either let the daily runs work
through it, or run `extract --max-llm-calls N` by hand once. `ask` is the chat's command now
(`life.assistant.chat.cli`, chapter 41).

## Prompts

In `life/apps/benefits/prompts/`, each an `.md` (the text, with `{{name}}` placeholders) and a
`.json` (the schema of the answer). They are found by name (`render_prompt("judge")`,
`load_schema("judge")`), so the calling code can move without them.

| prompt | called by | tier | placeholders | answer |
|---|---|---|---|---|
| `extract` | `extract.extract_pending` | normal | `doc_title`, `doc_publisher`, `doc_published_at`, `doc_basis`, `domain`, `section_heading`, `today`, `field_dictionary`, `section_text` | `items[]` (`title`, `aliases`, `kind`, `summary`, `audience`, `status`, `confirmed`, `effective_from`, `effective_to`, `tax_year`, `conditions`, `benefit`, `actions`, `changes`, `source_note`), `notes` |
| `resolve` | `resolve.resolve` | normal | `pairs_json` | `decisions[]` (`new_index`, `relation`, `match_key`, `change_summary`) |
| `point` | `point.ensure_point` | high | `today`, `profile_json`, `unknown_fields` | `point_md` |
| `triage` | `triage.triage` | normal | `today`, `profile_lines`, `items_json` | `results[]` (`item_key`, `keep`, `why`, `used_fields`) |
| `judge` | `match.match_all` | high | `today`, `profile_json`, `unknown_fields`, `answered_questions`, `point_md`, `source_index`, `items_json`; files `sources/<n>.txt` | `results[]` (`item_key`, `verdict`, `headline`, `why`, `importance`, `used_fields`, `todo`, `missing`, `quotes`) |
| `classify` | `classify.classify_shown` | normal | `today`, `profile_lines`, `interests`, `items_json` | `results[]` (`item_key`, `basis`, `money`, `health`, `kind`, `interest`, `pattern`, `how`, `until`, `until_text`) |

A prompt's text changes what the model does: move it freely, reword it only on purpose.

## Settings it reads

`settings()` (chapter 10): `max_llm_calls_per_run` (40), `max_llm_tokens_per_day` (400,000),
`extract_min_score` (2), `judge_batch` (12), `judge_batch_chars` (30,000), `judge_source_chars`
(4,000), `triage_batch` (40), `classify_batch` (25), `max_open_questions` (7),
`catalog_question_min` (10), `urgent_days` (14), `wallet_notice_days` (7).

## Tests

`tests/apps/benefits/pipeline/`, all with `FakeProvider` and a temporary data home:

| file | checks |
|---|---|
| `test_gate.py` | reference editions, lines already read, a partial read, news about others, the owner's words, `compact`, the backfill |
| `test_extract.py` | the extraction loop: order, skips, errors, stops, the stats |
| `test_upsert.py` | new, same, restatement, another part of the base document, amendment, revived item, proposals, the resolve run and its failures, evidence (`upsert.py`, `resolve.py`, `quotes.py`) |
| `test_lifecycle.py` | one-off items ending, scheduled items starting |
| `test_catalog.py` | a service's facts and region, the household, the screen, items, decisive questions, `refresh` |
| `test_triage.py` | the fast first pass, and judge packs by size |
| `test_point.py` | the stored point, the fallback list |
| `test_match.py` | validity (deps, dates gone by), the prefilter, judging and what is saved, the queue order, questions, stops, `source_text_for_item` |
| `test_classify.py` | tags, the grade, hidden kinds, and how the briefing uses them |
| `test_arrange.py` | tiers, categories, periods, what is left out, the first button |
| `test_brief.py` | sections and their order, the notify count, the member's marks, stale entries, dates gone by, what is left out |
| `test_daily.py` | the steps, budgets and shares, members, statuses, the push step |
| `test_cli.py` | the commands (it also holds two tests of the chat's `ask` command, which belong in `tests/assistant/chat`) |

Shared fixtures: `tests/support/pipeline.py` (`mk_doc`, `put_item`, `extracted` / `make_extracted`,
`budget`).
