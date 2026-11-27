/* Pure helpers for converting between the API's event shape and the event form.
 *
 * API contract (see app/schemas.py): all-day start/end are YYYY-MM-DD with an
 * EXCLUSIVE end; timed start/end are ISO 8601 with a UTC offset plus a time_zone.
 * The form shows all-day end dates INCLUSIVE, which is what people expect.
 */
(function (root) {
  'use strict';

  const pad = (n) => String(n).padStart(2, '0');

  // Date-only arithmetic in UTC so DST never shifts the result.
  function addDays(dateStr, n) {
    const d = new Date(dateStr + 'T00:00:00Z');
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  }

  // Local wall-clock value for <input type="datetime-local">: "YYYY-MM-DDTHH:mm".
  function localInputFromDate(d) {
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function toLocalInput(iso) {
    return localInputFromDate(new Date(iso));
  }

  // "YYYY-MM-DDTHH:mm" (local wall time) -> ISO 8601 string with the local UTC offset.
  function fromLocalInput(value) {
    const d = new Date(value);
    const offset = -d.getTimezoneOffset();
    const sign = offset >= 0 ? '+' : '-';
    const abs = Math.abs(offset);
    return `${value}:00${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
  }

  function apiToForm(ev) {
    const base = {
      title: ev.title,
      location: ev.location || '',
      notes: ev.notes || '',
      attendees: ev.attendees || [],
    };
    if (ev.allDay) {
      return { ...base, allDay: true, start: ev.start, end: addDays(ev.end, -1) };
    }
    return { ...base, allDay: false, start: toLocalInput(ev.start), end: toLocalInput(ev.end) };
  }

  function formToPayload(f, timeZone) {
    const payload = {
      title: f.title.trim(),
      all_day: f.allDay,
      start: f.start,
      end: f.end,
      location: f.location,
      notes: f.notes,
      attendees: f.attendees,
    };
    if (f.allDay) {
      payload.end = addDays(f.end, 1);
    } else {
      payload.start = fromLocalInput(f.start);
      payload.end = fromLocalInput(f.end);
      payload.time_zone = timeZone;
    }
    // stable key order is irrelevant to the API; keep it tidy for tests
    return payload;
  }

  // Convert the start/end input values when the "All day" box is toggled.
  function switchAllDay(values, toAllDay) {
    const convert = (v, defaultTime) => {
      if (!v) return '';
      return toAllDay ? v.slice(0, 10) : `${v.slice(0, 10)}T${defaultTime}`;
    };
    return { start: convert(values.start, '09:00'), end: convert(values.end, '10:00') };
  }

  function attendeesChanged(before, after) {
    const a = new Set(before);
    const b = new Set(after);
    if (a.size !== b.size) return true;
    for (const x of a) if (!b.has(x)) return true;
    return false;
  }

  // Default start/end for a new event. With a Date: the next whole hour for one hour.
  // With a "YYYY-MM-DD" day string (clicked in month view): 9:00 to 10:00 that day.
  function defaultTimes(now, dayStr) {
    if (dayStr) return { start: `${dayStr}T09:00`, end: `${dayStr}T10:00` };
    const start = new Date(now);
    start.setMinutes(0, 0, 0);
    start.setHours(start.getHours() + 1);
    const end = new Date(start);
    end.setHours(end.getHours() + 1);
    return { start: localInputFromDate(start), end: localInputFromDate(end) };
  }

  // One-hour slot starting at exactly the given Date (clicking a time slot in week view).
  function hourFrom(date) {
    const end = new Date(date);
    end.setHours(end.getHours() + 1);
    return { start: localInputFromDate(date), end: localInputFromDate(end) };
  }

  const api = {
    addDays, toLocalInput, fromLocalInput, localInputFromDate,
    apiToForm, formToPayload, switchAllDay, attendeesChanged, defaultTimes, hourFrom,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.EventLib = api;
})(typeof self !== 'undefined' ? self : globalThis);
