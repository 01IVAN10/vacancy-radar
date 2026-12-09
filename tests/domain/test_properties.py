"""Property-based tests: rules that must hold for any input, not only the listed examples.

Hypothesis generates the inputs and shrinks any counterexample to its
simplest form. The example-based tests next to these pin known texts; these
check the invariants those texts are instances of.
"""

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from vacancy_radar.domain.analytics import (
    AnalyticsForm,
    InvalidAnalyticsError,
    build_analytics_query,
)
from vacancy_radar.domain.dedup import (
    MIN_SHINGLES,
    DedupFacts,
    same_job,
    text_containment,
    text_similarity,
)
from vacancy_radar.domain.money import to_monthly_usd
from vacancy_radar.domain.salary import (
    CURRENCIES,
    MONTHLY_BOUNDS,
    PERIODS,
    Salary,
    find_salary,
    parse_salary_phrase,
)
from vacancy_radar.domain.search import InvalidSearchError, SearchForm, build_search
from vacancy_radar.domain.subscriptions import (
    InvalidSubscriptionError,
    SubscriptionForm,
    build_subscription,
)

# --- strategies ------------------------------------------------------------------

# Pieces salary texts are made of, so generated text hits the parser's branches
# far more often than random characters would.
SALARY_TOKENS = [
    *"0123456789",
    "000",
    " ",
    ",",
    ".",
    "$",
    "€",
    "₴",
    "-",
    "–",
    "+",
    "/",
    "k",
    "K",
    "к",
    "тис.",
    "тисячі",
    "млн",
    "мільйона",
    "bn",
    "грн",
    "гривень",
    "USD",
    "євро",
    "доларів",
    "від ",
    "до ",
    "up to ",
    "from ",
    "month",
    "на місяць",
    "per year",
    "/hour",
    "/день",
    "зарплата ",
    "salary: ",
    "бюджет ",
    "bonus ",
]
salary_texts = st.lists(st.sampled_from(SALARY_TOKENS), max_size=12).map("".join)
amounts = st.integers(min_value=1, max_value=10_000_000)
currencies = st.sampled_from(CURRENCIES)
periods = st.sampled_from(PERIODS)


@st.composite
def salaries(draw: st.DrawFn) -> Salary:
    low = draw(st.none() | amounts)
    high = draw(amounts if low is None else st.none() | st.integers(low, 10_000_000))
    return Salary(low, high, draw(currencies), draw(periods))


def form_text() -> st.SearchStrategy[str]:
    """What a browser may send in a text field, including what no form offers."""
    return st.text(max_size=30) | st.sampled_from(["", "0", "1", "50", "007", "١", "3,000"])


# --- salary parsing --------------------------------------------------------------


@given(salary_texts)
def test_parse_salary_phrase_never_crashes_and_keeps_its_bounds_in_order(text: str) -> None:
    salary = parse_salary_phrase(text)  # Salary() itself refuses min > max

    assert salary is None or isinstance(salary, Salary)


@given(salary_texts | st.text(max_size=80))
def test_find_salary_returns_only_plausible_monthly_amounts(text: str) -> None:
    salary = find_salary(text)
    if salary is None:
        return
    low, high = MONTHLY_BOUNDS[salary.currency]
    factor = {"month": Decimal(1), "year": Decimal(1) / 12, "hour": Decimal(160)}[salary.period]
    for amount in (salary.min_amount, salary.max_amount):
        assert amount is None or low <= amount * factor <= high


@given(st.integers(1, 999_999), st.integers(0, 999_999))
def test_a_dollar_range_reads_back(low: int, extra: int) -> None:
    high = low + extra

    assert parse_salary_phrase(f"${low:,}–{high:,}") == Salary(low, high, "USD")
    assert parse_salary_phrase(f"{low} – {high} грн") == Salary(low, high, "UAH")


@given(st.integers(1, 999_999), st.integers(0, 999_999))
def test_a_range_with_spaces_between_thousands_reads_back(low: int, extra: int) -> None:
    text = f"{low:,} – {low + extra:,} грн".replace(",", " ")

    assert parse_salary_phrase(text) == Salary(low, low + extra, "UAH")


@given(st.integers(1, 99), st.integers(0, 99))
def test_a_multiplier_scales_both_bounds(low: int, extra: int) -> None:
    high = low + extra

    assert parse_salary_phrase(f"${low}k–{high}k") == Salary(low * 1000, high * 1000, "USD")
    assert parse_salary_phrase(f"{low}–{high} тис. грн") == Salary(low * 1000, high * 1000, "UAH")


@given(amounts)
def test_open_ranges_read_back(amount: int) -> None:
    assert parse_salary_phrase(f"від {amount:,} грн") == Salary(amount, None, "UAH")
    assert parse_salary_phrase(f"до €{amount}") == Salary(None, amount, "EUR")
    assert parse_salary_phrase(f"${amount}+") == Salary(amount, None, "USD")


# --- currency conversion ---------------------------------------------------------

rates = st.fixed_dictionaries(
    {
        "USD": st.decimals(min_value=Decimal(20), max_value=Decimal(80), places=4),
        "EUR": st.decimals(min_value=Decimal(20), max_value=Decimal(90), places=4),
    }
)


@given(salaries(), rates)
def test_conversion_keeps_open_bounds_open_and_the_order_of_bounds(
    salary: Salary, rate: dict[str, Decimal]
) -> None:
    usd = to_monthly_usd(salary, rate)  # type: ignore[arg-type]
    if salary.period == "hour":
        assert usd is None
        return

    assert usd is not None
    assert (usd.min_usd is None) == (salary.min_amount is None)
    assert (usd.max_usd is None) == (salary.max_amount is None)
    if usd.min_usd is not None and usd.max_usd is not None:
        assert usd.min_usd <= usd.max_usd


@given(salaries())
def test_a_monthly_dollar_salary_is_not_changed(salary: Salary) -> None:
    usd = to_monthly_usd(Salary(salary.min_amount, salary.max_amount, "USD"), None)

    assert usd is not None
    assert (usd.min_usd, usd.max_usd) == (salary.min_amount, salary.max_amount)


# --- deduplication ---------------------------------------------------------------

shingle_sets = st.frozensets(st.integers(0, 300), max_size=150)


@given(shingle_sets, shingle_sets)
def test_text_measures_are_symmetric_and_between_zero_and_one(
    a: frozenset[int], b: frozenset[int]
) -> None:
    assert 0.0 <= text_similarity(a, b) == text_similarity(b, a) <= 1.0
    assert 0.0 <= text_containment(a, b) == text_containment(b, a) <= 1.0
    assert text_similarity(a, b) <= text_containment(a, b)


@given(st.frozensets(st.integers(), min_size=MIN_SHINGLES))
def test_a_text_is_the_same_as_itself(a: frozenset[int]) -> None:
    assert text_similarity(a, a) == text_containment(a, a) == 1.0


@st.composite
def dedup_facts(draw: st.DrawFn) -> DedupFacts:
    return DedupFacts.of(
        source=draw(st.sampled_from(["djinni", "dou"])),
        title=draw(st.sampled_from(["Python Developer", "Senior Python Developer", "QA", "C#"])),
        company=draw(st.sampled_from([None, "Acme", "acme", "Globex"])),
        cities=draw(st.sampled_from([(), ("Kyiv",), ("Lviv",), ("Kyiv", "Lviv")])),
        seniority=draw(st.sampled_from([(), ("senior",), ("middle", "senior")])),
        salary=draw(st.none() | salaries()),
        shingles=draw(shingle_sets),
    )


@given(dedup_facts(), dedup_facts())
def test_same_job_does_not_depend_on_the_order_of_the_pair(a: DedupFacts, b: DedupFacts) -> None:
    assert same_job(a, b) == same_job(b, a)


# --- form parsing ----------------------------------------------------------------
# A tampered form must get field errors, never a crash: the pages turn
# FormError into a 400 response, and anything else into a 500.


@given(
    st.builds(
        SearchForm,
        q=form_text(),
        skills=st.frozensets(form_text(), max_size=3),
        skills_match=form_text(),
        seniority=st.frozensets(form_text(), max_size=3),
        work_formats=st.frozensets(form_text(), max_size=3),
        min_salary_usd=form_text(),
        period=form_text(),
        sources=st.frozensets(form_text(), max_size=3),
        sort=form_text(),
        page=form_text(),
    )
)
def test_any_search_form_is_a_query_or_field_errors(form: SearchForm) -> None:
    try:
        query = build_search(form, sources=("djinni", "dou"))
    except InvalidSearchError as error:
        errors: dict[str, str] | None = error.errors
    else:
        errors = None
        assert query.page >= 1
    assert errors is None or errors


@given(
    st.builds(
        SubscriptionForm,
        name=form_text(),
        skills=st.frozensets(form_text(), max_size=3),
        skills_match=form_text(),
        seniority=st.frozensets(form_text(), max_size=3),
        work_formats=st.frozensets(form_text(), max_size=3),
        min_salary_usd=form_text(),
        include_unsalaried=st.booleans(),
    )
)
def test_any_subscription_form_is_a_draft_or_field_errors(form: SubscriptionForm) -> None:
    try:
        build_subscription(form)
    except InvalidSubscriptionError as error:
        errors: dict[str, str] | None = error.errors
    else:
        errors = None
    assert errors is None or errors


@given(st.builds(AnalyticsForm, month=form_text(), level=form_text()))
def test_any_analytics_form_is_a_query_or_field_errors(form: AnalyticsForm) -> None:
    try:
        build_analytics_query(form)
    except InvalidAnalyticsError as error:
        errors: dict[str, str] | None = error.errors
    else:
        errors = None
    assert errors is None or errors


@pytest.mark.parametrize("month", ["2026-1", "2026-011", "２０２６-11"])
def test_months_in_other_shapes_are_refused(month: str) -> None:
    with pytest.raises(InvalidAnalyticsError):
        build_analytics_query(AnalyticsForm(month=month))
