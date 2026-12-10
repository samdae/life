# 31. App: 정부 혜택, collecting

Code: `life/apps/benefits/collect/` (and the two repo modules it fills, `repo/documents.py` and
`repo/catalog_entries.py`)

Collecting is the part without a model. Every run it reads the public sources and leaves two things
for the pipeline (chapter 32): the **sections** of new documents (status `pending`) and the
**catalog entries** of 정부24. Two steps of the daily run do it: `collect` (fetch) and `parse` (text,
sections, the income year). Nothing here knows a member: the policy database holds public data only.

## Modules

| module | job | public names |
|---|---|---|
| `sources.py` | the seed sources and registering them | `SEED_SOURCES`, `NTS_INCOME_PAGES`, `NTS_CONTENT_URL`, `nts_content_page`, `seed_sources` |
| `fetched.py` | a fetched document, and which kind of file some bytes are | `Fetched`, `sniff_format`, `unwrap_archive`, `classify`, `response_filename`, `split_ext`, `SUPPORTED_FORMATS`, `KNOWN_EXTENSIONS`, `MAX_ARCHIVE_MEMBER_BYTES` |
| `attachments.py` | choosing and downloading the attachments of a page or post | `fetch_attachments`, `FORMAT_PREFERENCE`, `DEFAULT_MAX_ATTACHMENTS` |
| `adapters.py` | one adapter for each kind of source | `discover`, `ADAPTERS` |
| `run.py` | the collection run: discover, keep the raw bytes, insert documents | `collect_all`, `content_hash_for` |
| `parse.py` | text, sections, the income year of yearly material | `parse_pending`, `split_sections`, `target_tax_year`, `cycle_tax_year`, `HEADING_MAX_CHARS` |
| `gov24.py` | the 정부24 service catalog through the 공공데이터포털 API | `sync`, `to_rows`, `entry_hash`, `api_key`, `NoKey` |
| `cli.py` | the commands `collect`, `parse`, `sources` | `register` |

`adapters.py` was one file of 513 lines until the refactor; it is now `fetched.py`, `attachments.py`
and `adapters.py` (the code is the same). `parse.py` (277 lines) and `sources.py` stay whole: each
does one job.

The HTTP client is `life.core.http` (`PoliteClient`, `FetchError`) and the text extraction
`life.core.doctext` (`html_to_text`, `pdf_to_text`, `hwpx_to_text`, `hwp_to_text`,
`UnreadableDocument`, `MIN_TEXT_CHARS` = 200): chapter 10.

## Sources (`sources.py`)

```python
SEED_SOURCES: list[dict]                       # key, name, domain, kind, url, config
def seed_sources(conn) -> None
    # upserts all seeds, then disables (never deletes) every source that is not a seed
def nts_content_page(key, title, mi, cntnts_id, *, domain="tax") -> dict   # one 국세청 guide page
```

| key | adapter | url | notes |
|---|---|---|---|
| `nts.yearend.guide` | `page` | `https://www.nts.go.kr/nts/cm/cntnts/cntntsView.do?mi=2304&cntntsId=238938` | 연말정산 종합안내. `cycle: yearend`, `min_chars: 1000` (the page itself is a list of links). Attachments whose link is a file download (`attachment_href: nttFileDownload`) and whose text matches `책자`, `월세액`, `리플릿` or `개정세법`. The booklet is found here each year (its download is a zip holding the PDF), not through a fixed file URL |
| `nts.press` | `nts_board` | `https://www.nts.go.kr/nts/na/ntt/selectNttList.do?mi=2201&bbsId=1028` | The list links are JavaScript; a post is read with `selectNttInfo.do?mi=2201&bbsId=1028&nttSn=<data-id of the list link>`. `since_days: 60`, `max_pages: 5`, `max_attachments: 6` |
| `korea.tax-reform` | `korea_press` | `https://www.korea.kr/briefing/pressReleaseView.do?newsId=156773219` | 2026년 세제개편안 (2026-08-03, 재정경제부). `meta: {proposal: true}`: nothing in it is final |
| `nts.tax-calendar` | `page` | `https://www.nts.go.kr/nts/ad/taxSchdul/selectList.do?mi=&taxMonth=&taxYear={year}` | 세무일정, this year. Title `국세청 세무일정 {year}`. `min_chars: 1500` |
| `nts.tax-calendar.next` | `page` | `...&taxYear={next_year}` | 세무일정, next year. `min_chars: 1500`: the page exists all year but holds only its frame (about 800 characters) until the schedule is published, and is skipped as too short until then |
| `gov24.services` | `gov24` | `https://api.odcloud.kr/api/gov24/v3/serviceList` | The 정부24 catalog (below). Domain `benefit`, kind `board`, config `{adapter: gov24, per_page: 1000, publisher: 행정안전부(정부24)}` |
| `nts.income.*`, `nts.eitc.*` | `page` | `NTS_CONTENT_URL` = `https://www.nts.go.kr/nts/cm/cntnts/cntntsView.do?mi={mi}&cntntsId={cntnts_id}` | 국세청 guide pages, made with `nts_content_page` and listed in `NTS_INCOME_PAGES`, which `SEED_SOURCES` ends with. Config `{adapter: page, title, publisher: 국세청, selectors: ['#contents']}`, name `국세청 <title>`, no attachments. The title is set because a page's `<title>` is often the first entry of its menu |

The 국세청 guide pages (`mi`, `cntntsId`):

| key | title | mi | cntntsId | domain |
|---|---|---|---|---|
| `nts.income.overview` | 종합소득세 개요(신고·납부 기한과 납부기한 연장) | 2224 | 7664 | tax |
| `nts.income.refund` | 종합소득세 모두채움 신고 안내(환급) | 41095 | 239072 | tax |
| `nts.income.prefilled` | 종합소득세 모두채움 신고 안내(납부) | 40483 | 238978 | tax |
| `nts.income.bookkeeping` | 종합소득세 기장의무와 경비율 판단 | 2230 | 7669 | tax |
| `nts.income.simple-books` | 간편장부 안내 | 2231 | 7670 | tax |
| `nts.income.interim` | 종합소득세 중간예납 안내 | 2236 | 7673 | tax |
| `nts.income.interim-estimate` | 종합소득세 중간예납추계액 신고 안내 | 2238 | 7675 | tax |
| `nts.income.housing-rent` | 주택임대소득 과세대상과 비과세 | 2251 | 7682 | tax |
| `nts.eitc.intro` | 근로장려금 소개 | 2450 | 7781 | benefit |
| `nts.eitc.child` | 자녀장려금 소개 | 2451 | 7782 | benefit |
| `nts.eitc.eligibility` | 근로·자녀장려금 신청자격 | 2452 | 7783 | benefit |

Every seed URL was fetched and its structure checked on 2026-12-03 (the guide pages on 2026-12-07:
each parsed into one section of 540 to 7,000 characters; the zoom box line `글자크기 가 가 가 가` at
the top of the text is harmless).

`nts.press` keywords: include `연말정산`, `종합소득세`, `부가가치세`, `세액공제`, `소득공제`, `장려금`,
`신고`, `납부`, `환급`, `개정`, `간이과세`, `원천징수`; exclude `간담회`, `업무협약`, `MOU`, `인사`, `방문`,
`세무조사`, `국제회의`.

## A fetched document and its format (`fetched.py`)

```python
@dataclass
class Fetched:
    url: str                       # canonical URL used for de-duplication
    title: str
    format: str                    # 'html' | 'pdf' | 'hwpx' | 'hwp' | 'txt'
    content: bytes
    publisher: str | None = None
    published_at: str | None = None
    meta: dict = field(default_factory=dict)
    children: list["Fetched"] = field(default_factory=list)   # attachments

def sniff_format(content: bytes, content_type: str | None = None) -> str | None
    # 'pdf', 'hwpx', 'hwp', 'html', 'txt', 'zip' (a plain archive) or None
def unwrap_archive(content: bytes) -> tuple[str, bytes] | None
    # the document inside a zip: the biggest PDF, else the biggest HWPX; None when there is none
def classify(content: bytes, content_type: str | None) -> tuple[str, bytes] | None
    # (format, bytes) ready to store (a zip unwrapped), or None when the content cannot be used
def response_filename(response) -> str | None      # from Content-Disposition (filename*, then filename)
def split_ext(name: str) -> tuple[str, str | None]  # ('stem', 'pdf'); None unless a known extension
```

The format comes from the bytes first: the OLE header is `hwp`; a zip with a `mimetype` naming hwp or
a `Contents/` folder is `hwpx`, any other zip is `zip`; `%PDF` in the first 1024 bytes is `pdf`; a
doctype or `<html` is `html`; then the content type (`text/plain`, `text/html`). Container signatures
are looked at before `%PDF` because a stored PDF inside a zip would match it. A member of an archive
over `MAX_ARCHIVE_MEMBER_BYTES` (120 MB) is not taken.

## Attachments (`attachments.py`)

```python
def fetch_attachments(client, links: list[tuple[str, str]], *, referer: str, cfg: dict,
                      publisher: str | None, published_at: str | None, skipped: list[dict],
                      is_known: Callable[[str], bool] | None = None) -> list[Fetched]
```

`links` are `(absolute url, link text)` in page order. A link is a candidate when it matches
`cfg.attachment_href` (a regex on the URL, when given) and one of `cfg.attachment_patterns` (regexes
on the URL or the text, when given), and none of `cfg.attachment_exclude`; each URL once.

- **One format of each file.** When the same file (the same name without its extension) is offered
  in several formats one is kept, by `FORMAT_PREFERENCE`: PDF, then HWPX, then HWP. A file of
  another known extension (xlsx, jpg, ...) is left out with the reason `지원하지 않는 형식(.ext)`.
  A link with no extension, or a zip, is downloaded and looked at.
- At most `cfg.max_attachments` (default `DEFAULT_MAX_ATTACHMENTS` = 10) are downloaded; the rest
  are left out with `첨부 수 제한`.
- **A file whose URL is already stored (`is_known(url)`) is not downloaded again**: the year-end
  booklet alone is 36 MB, and the page is read every morning. The check comes after the format
  choice, so a stored PDF is not replaced by its HWP twin. A file replaced under the same URL is
  therefore not noticed.
- A download that answers 4xx is left out (`내려받을 수 없음`); any other failure fails the page. A
  download that is not a document (`classify` gives None, or it is a web page) is left out
  (`읽을 수 있는 형식이 아님`). A zip is unwrapped to the PDF (else the HWPX) it holds.
- What was left out is appended to `skipped` as `{title, reason}`; the adapter puts the list in the
  parent's `meta.skipped_attachments`.

## Adapters (`adapters.py`)

```python
def discover(source: dict, client: PoliteClient, *,
             is_known: Callable[[str], bool]) -> Iterator[Fetched]
ADAPTERS = {"page": ..., "file": ..., "nts_board": ..., "korea_press": ...}
```

`source["config"]["adapter"]` picks the adapter (an unknown name is a `ValueError`):

- `page`: fetch `source.url`; yield one `Fetched` (html) whose children are the attachments linked
  from the page. Attachments are taken only when `config.attachment_patterns` is given.
- `file`: fetch `source.url`; one `Fetched`, its format from `classify` (`FetchError` when the
  content cannot be used). Title from `config.title`, else the file name of the response, else the
  source's name.
- `nts_board`: fetch the list page(s) (`config.max_pages`, default 5; the page number goes in
  `config.page_param`, default `currPage`); for each post newer than `config.since_days` (default 60)
  whose title has any `config.include` keyword and no `config.exclude` keyword, skip it when
  `is_known(post_url)`, otherwise fetch the post and the attachments of its `.bbsV_atchmnfl` box. A
  post that is already known is not fetched again, so a later edit of a post is not noticed. Paging
  stops at the first page that reaches a post older than the cutoff. A post that fails is logged and
  the others still go on; the adapter raises `FetchError` at the end naming the failures.
  `meta` gets `post_id` and `department`.
- `korea_press`: one korea.kr press release page with its attachments (the `/download.do` links of
  its `.filedown` box); the publisher is the ministry named in the article head, the date the one
  printed there.

`{year}` and `{next_year}` in a source URL and in `config.title` are replaced by the current and the
next local year at fetch time (the tax calendar needs the year in its URL). `config.meta` (dict) is
merged into the `meta` of every `Fetched` and of its children; it is used for `proposal: true` on
government proposals. The income year of yearly material is not written in the seed: it is worked
out when the document is read (below).

## The run (`run.py`)

```python
def collect_all(conn, *, only: Sequence[str] | None = None,
                client: PoliteClient | None = None) -> dict
    # {'sources': n, 'new_documents': n, 'unchanged': n, 'errors': [{'source': key, 'error': str}]}
    # plus, when there are any: 'catalog': {source key: gov24.sync stats} and
    # 'notices': [{'source': key, 'notice': str}]
def content_hash_for(fetched: Fetched, selectors: Sequence[str] = ()) -> str
```

- Every enabled source in turn (`only`: these keys, enabled or not; an unknown key is an error
  entry "알 수 없는 소스입니다."). A source whose config has `"adapter": "gov24"` is read with
  `gov24.sync` instead of an adapter. `gov24.NoKey` is not an error of the source: it goes to
  `notices`, and the source is marked checked with the message as its error so that `life sources`
  shows it.
- Raw bytes are stored at `raw/<source_key>/<hash[:2]>/<hash>.<ext>` under the data folder. A
  document whose `(url, content_hash)` already exists is counted as unchanged (only documents that
  were fetched are counted; attachments left alone because their URL is stored are not). A new
  version of a URL is a new `documents` row, and the older row gets `superseded_by`.
- The content hash of an HTML document is the hash of its selected text (`html_to_text` with the
  source's `config.selectors`), so that changing page chrome (view counters, tokens) does not create
  a new version. Other formats hash their bytes.
- One failing source does not stop the others; the error is recorded with `mark_source_checked`.

## Parsing (`parse.py`)

```python
def split_sections(text: str, *, max_chars: int) -> list[tuple[str | None, str]]  # (heading, text)
def target_tax_year(today: date) -> int   # year - 1 in January..March, else the year
def cycle_tax_year(title: str, text: str) -> int | None
def parse_pending(conn) -> dict           # {'parsed': n, 'skipped': n, 'errors': n}
```

- `split_sections`: cut at page markers and blank-line paragraph boundaries so that no section
  exceeds `max_chars` (`settings().section_chars`); a paragraph that is too long is cut between
  lines, and a line only when it alone is longer than `max_chars`. The heading is the first line
  that has a Hangul syllable or an ASCII letter, when it is under `HEADING_MAX_CHARS` (60)
  characters, else `None` (page numbers such as `55` or `- 26 -` are not headings).
- `parse_pending`: for documents with status `fetched`, parents before their attachments → write
  `text/<doc_id>.txt` and `text/<doc_id>/<seq:04d>.txt`, call `set_document_text` and
  `replace_sections`. A document becomes `skipped` (with a Korean detail) when:
  - a newer version of it was collected (`superseded_by` is set);
  - it cannot be read (`UnreadableDocument`: not an HWP 5 file, a password, a distribution document);
  - its text has fewer than 200 meaningful characters (a parent with little text of its own is
    skipped this way; its attachments are parsed on their own). A source can ask for more with
    `config.min_chars`, which applies to its top-level documents only: a guide page that is just a
    list of links, or next year's calendar before it is filled in, would otherwise cost an LLM call
    for nothing;
  - it is an attachment that repeats its parent: at least 0.9 of its 6-character shingles (text
    reduced to Hangul, ASCII letters and digits) occur in the parent's text. A press release is
    usually posted as a page and again as a PDF, and reading both doubles the LLM cost.

  The other way round, when an attachment contains at least 0.9 of its parent's shingles and the
  parent was parsed in the same call, the parent and its sections are set to `skipped` and only the
  attachment is read. Any other failure sets the document to `error` and the others go on.
- **Yearly editions.** For a source whose config has `"cycle": "yearend"`, `parse_pending` writes
  the income year into the document's meta, unless the meta already has `tax_year`:
  `tax_year = cycle_tax_year(title, text)`, `as_of = "<tax_year>-12-31"`, and `basis` =
  `"previous_year"` when `tax_year < target_tax_year(today_local())`, else `"current"`.
  `cycle_tax_year` looks for `20XX년 귀속` (or `'XX년 귀속`) in the title, then any `20XX년` in the
  title, then `20XX년 귀속` (or `'XX년 귀속`) in the first 3000 characters of the text. `basis` is
  decided once, when the document is read.

## The 정부24 service catalog (`gov24.py`)

Source `gov24.services`. It reads the 공공데이터포털 API "행정안전부_대한민국 공공서비스(혜택) 정보"
(`https://api.odcloud.kr/api/gov24/v3`): `serviceList` (one row per service with its text fields)
and `supportConditions` (the same services with condition codes `JA....`, each `"Y"` or null;
`JA0110`/`JA0111` are an age range). Checked on 2026-12-07: 10,899 services, the whole listing in
about 25 seconds.

```python
def api_key() -> str | None
    # settings().data_go_kr_key, else secrets_dir()/data_go_kr.key (BOM and quotes stripped)
def entry_hash(fields: dict, conds: dict) -> str   # 조회수, 수정일시, 등록일시 left out
def to_rows(services: list[dict], conditions: list[dict]) -> list[dict]   # rows for sync_catalog_entries
def sync(conn, source: dict, client: PoliteClient) -> dict
    # sync_catalog_entries stats plus 'listed'. Raises NoKey (no key) or FetchError
```

- The key goes in the header `Authorization: Infuser <key>`, never in the URL, and is never logged.
  Parameters: `page`, `perPage`, `returnType=JSON`; at most 40 pages per endpoint.
- Fewer rows than `totalCount` → `FetchError` (nothing stored).
- A listing below 0.8 of the active entries already stored is treated as a broken answer:
  `FetchError`, nothing stored, nothing marked gone.
- No LLM reads the catalog. Items are made from it by code (chapter 32, "The 정부24 catalog").

## Tables

In `policy.db` (the schema and every repo function are in chapter 30): `sources`, `documents`,
`sections` and `seen_lines` through `repo/documents.py`, `catalog_entries` through
`repo/catalog_entries.py`. Collecting writes `sources` (`seed_sources`, `mark_source_checked`),
`documents` (`insert_document`, the text and status in `parse_pending`), `sections`
(`replace_sections`) and `catalog_entries` (`sync_catalog_entries`). The files are under the data
folder: `raw/...` (what was fetched) and `text/...` (what was read out of it).

## Commands (`cli.py`)

`register(subparsers)` adds `collect [--only KEY ...]` (seeds the sources first; prints the counts,
each catalog as `목록 <source>: N건 (새로 a, 바뀜 b, 빠짐 c)`, each notice as `알림 - <source>:
<notice>` and each error; exit 1 when a source failed), `parse` (exit 1 when a document failed) and
`sources` (every source with 사용/중지, its documents and its last check and error).

## Prompts

None: collecting never calls a model.

## Tests

`tests/apps/benefits/collect/`: `test_fetched.py` (formats, the archive), `test_adapters.py` (the
four adapters with the attachments they pick, over a fake site), `test_run.py` (the run: versions,
unchanged documents, failing sources, the catalog source), `test_parse_text.py` (sections, headings,
the income year), `test_parse_pending.py` (what is skipped and why), `test_gov24.py` (the catalog
over a fake API), `test_cli.py` (the three commands). The repo functions:
`tests/apps/benefits/test_repo_policy.py`. Fixtures: `tests/support/collect.py` (a fake site over
`httpx.MockTransport`, PDF/HWPX/zip factories) and `tests/fixtures/collect/` (saved pages).
