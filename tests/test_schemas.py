import pytest
from pydantic import ValidationError

from app.schemas import EventIn, EventPatch

TIMED = dict(
    title="Dentist",
    start="2026-12-01T09:00:00-05:00",
    end="2026-12-01T10:00:00-05:00",
    time_zone="America/New_York",
)
ALLDAY = dict(title="Birthday", all_day=True, start="2026-12-01", end="2026-12-02")


def make(**over):
    base = dict(TIMED)
    base.update(over)
    return EventIn(**base)


def test_valid_timed_event():
    e = make()
    assert e.title == "Dentist" and e.all_day is False and e.attendees == []


def test_valid_all_day_one_day_event():
    assert EventIn(**ALLDAY).end == "2026-12-02"


def test_valid_all_day_multi_day():
    assert EventIn(**{**ALLDAY, "end": "2026-12-05"})


def test_all_day_end_equal_start_rejected():
    with pytest.raises(ValidationError):
        EventIn(**{**ALLDAY, "end": "2026-12-01"})


def test_all_day_end_before_start_rejected():
    with pytest.raises(ValidationError):
        EventIn(**{**ALLDAY, "end": "2026-11-30"})


def test_timed_end_before_start_rejected():
    with pytest.raises(ValidationError):
        make(end="2026-12-01T08:00:00-05:00")


def test_timed_end_equal_start_rejected():
    with pytest.raises(ValidationError):
        make(end="2026-12-01T09:00:00-05:00")


def test_timed_naive_datetime_rejected():
    with pytest.raises(ValidationError):
        make(start="2026-12-01T09:00:00", end="2026-12-01T10:00:00")


def test_timed_z_suffix_accepted():
    assert make(start="2026-12-01T14:00:00Z", end="2026-12-01T15:00:00Z")


def test_timed_without_time_zone_rejected():
    with pytest.raises(ValidationError):
        make(time_zone=None)


def test_bad_time_zone_rejected():
    with pytest.raises(ValidationError):
        make(time_zone="Mars/Olympus")


def test_all_day_with_datetime_string_rejected():
    with pytest.raises(ValidationError):
        EventIn(**{**ALLDAY, "start": "2026-12-01T00:00:00Z"})


def test_timed_with_date_only_rejected():
    with pytest.raises(ValidationError):
        make(start="2026-12-01", end="2026-12-02")


def test_garbage_dates_rejected():
    with pytest.raises(ValidationError):
        make(start="tomorrow", end="later")


def test_title_whitespace_only_rejected():
    with pytest.raises(ValidationError):
        make(title="   ")


def test_title_stripped():
    assert make(title="  Dentist  ").title == "Dentist"


def test_title_200_ok_201_rejected():
    assert make(title="a" * 200)
    with pytest.raises(ValidationError):
        make(title="a" * 201)


def test_location_and_notes_limits():
    assert make(location="a" * 300, notes="b" * 5000)
    with pytest.raises(ValidationError):
        make(location="a" * 301)
    with pytest.raises(ValidationError):
        make(notes="b" * 5001)


def test_html_in_title_kept_literal():
    assert make(title="<script>x</script>").title == "<script>x</script>"


def test_attendees_normalized():
    e = make(attendees=[" Mom@Gmail.com ", "mom@gmail.com", "dad@gmail.com"])
    assert e.attendees == ["mom@gmail.com", "dad@gmail.com"]


def test_attendee_not_email_rejected():
    with pytest.raises(ValidationError):
        make(attendees=["not-an-email"])


def test_too_many_attendees_rejected():
    with pytest.raises(ValidationError):
        make(attendees=[f"u{i}@gmail.com" for i in range(21)])


def test_unknown_field_rejected():
    with pytest.raises(ValidationError):
        make(calendarId="evil")


def test_patch_title_only_ok():
    p = EventPatch(title="New")
    assert p.title == "New" and p.start is None


def test_patch_time_fields_all_or_nothing():
    with pytest.raises(ValidationError):
        EventPatch(start="2026-12-01", end="2026-12-02")  # all_day missing
    with pytest.raises(ValidationError):
        EventPatch(all_day=True, start="2026-12-01")  # end missing
    assert EventPatch(all_day=True, start="2026-12-01", end="2026-12-02")


def test_patch_time_group_validated_like_create():
    with pytest.raises(ValidationError):
        EventPatch(all_day=True, start="2026-12-02", end="2026-12-01")
    with pytest.raises(ValidationError):
        EventPatch(all_day=False, start="2026-12-01T09:00:00Z", end="2026-12-01T10:00:00Z")  # no tz


def test_patch_unknown_field_rejected():
    with pytest.raises(ValidationError):
        EventPatch(calendarId="evil")


def test_patch_title_whitespace_rejected():
    with pytest.raises(ValidationError):
        EventPatch(title="  ")
