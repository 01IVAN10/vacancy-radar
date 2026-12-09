# Testing

The suite runs against real PostgreSQL and Redis (`CLAUDE.md`, "Code rules"),
and CI requires 90% line coverage of `domain/`. Coverage only says that a line
ran, not that a test would notice if it were wrong, so three more kinds of
tests check the tests themselves and the inputs no example lists.

## Mutation testing

[mutmut](https://github.com/boxed/mutmut) makes small changes to the code of
`domain/` (a `<` for a `<=`, a constant changed, a line removed), one at a
time, and runs the domain tests against each. A change the tests do not
notice ("a surviving mutant") is either a gap in the tests or a change that
cannot alter behaviour (an equivalent mutant).

```bash
uv run mutmut run          # about 2 minutes, mutants are written to mutants/
uv run mutmut results      # the survivors
uv run mutmut show <name>  # the diff of one
```

Run it with `TZ=UTC`, as CI does: `normalize.kyiv_date` converts to Kyiv
time, and on a machine already in Kyiv a mutant that drops the conversion
survives.

The workflow `mutation.yml` runs weekly and on demand and fails below a
mutation score of 95%. The score counts mutants that some test reaches;
mutmut reports the ~26 mutants of patterns compiled at import time as having
no tests, because they run before it can tell which test reached them.

The first run, on 2026-12-09, at 99.8% line coverage:

|                                      | Before | After |
|--------------------------------------|-------:|------:|
| Mutants                              |  1 552 | 1 552 |
| Killed (incl. 1 timeout)             |  1 417 | 1 499 |
| Survived                             |    109 |    27 |
| Mutation score (mutants tests reach) |  92.9% | 98.2% |

The new tests sit at the end of each domain test file under the heading
"found by mutation testing". Most pin a boundary: the lowest and highest
plausible salary, a page number equal to `MAX_PAGE`, a text of exactly
`MIN_SHINGLES` shingles, a similarity equal to the threshold. Others check
an error message, or a branch no example reached, such as a period kept on
an open salary range.

Of the 27 survivors, 25 are equivalent, for example:

- `_hash` with another digest size or byte order: every shingle changes,
  but the similarity of two texts does not.
- `_next_month` adding 5 days instead of 4 to the 28th: still next month.
- A value returned after a field error, such as `"newest"` in `_sort`:
  the form raises, so nothing reads it.
- `_context` returning `"PAY"`: callers only compare with `"not_pay"`.

The other two are a page number with a leading zero (`?page=050`) and a
replacement string in `skills._without_excludes`, both left as they are.

## Property-based tests

`tests/domain/test_properties.py` uses
[Hypothesis](https://hypothesis.readthedocs.io/) to check rules that must
hold for any input:

- the salary parser never crashes, and `find_salary` returns only plausible
  monthly amounts;
- a range written as `$1,200–3,400`, `15 000 – 20 000 грн` or `$5k–7k` reads
  back as the numbers it was written from;
- conversion to dollars keeps open bounds open and the bounds in order;
- the text measures are symmetric and between 0 and 1, and `same_job` does
  not depend on the order of the pair;
- any search, subscription or analytics form, however tampered, gives either
  a result or field errors, never another exception.

The default profile is derandomized, so CI is repeatable. A longer search:

```bash
HYPOTHESIS_PROFILE=thorough uv run pytest tests/domain/test_properties.py
```

## Contract testing

`tests/api/test_contract.py` uses
[Schemathesis](https://schemathesis.readthedocs.io/) to generate requests
from the app's OpenAPI schema for every operation and checks that none ends
in a server error. The requests are anonymous and carry no CSRF token, so
forms are checked up to the point where they are refused.

The first run against a running app (3 373 requests) found no server error.
It found one defect: an empty multi-value parameter, as in `?skills=`, was
refused with "Unknown skills: ." Empty values now choose nothing. The other
reports are about the schema, not the app: FastAPI documents the HTML pages
as JSON and leaves out 303 and 403, and `POST /subscriptions/new` reaches the
update route with the id `new`. The schema is off in production, so these
are left as they are.

## A test that failed on its own

`tests/notify/test_tasks.py::test_a_duplicate_of_a_matched_vacancy_queues_nothing`
mixed the real clock with the factories' fixed `NOW` (2026-11-08). Once the
real date was more than `CANDIDATE_WINDOW` (30 days) past it, the two
vacancies fell outside each other's window and the test failed with no
change to the code. Both vacancies now take their time from the same clock.
