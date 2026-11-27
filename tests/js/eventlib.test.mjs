// Run with: TZ=America/New_York node --test tests/js/eventlib.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const L = createRequire(import.meta.url)("../../static/eventlib.js");

test("addDays handles month and year boundaries", () => {
  assert.equal(L.addDays("2026-12-31", 1), "2027-01-01");
  assert.equal(L.addDays("2026-03-01", -1), "2026-02-28");
  assert.equal(L.addDays("2028-02-28", 1), "2028-02-29");
});

test("addDays is not fooled by DST changes", () => {
  assert.equal(L.addDays("2026-03-07", 1), "2026-03-08"); // US spring-forward day
  assert.equal(L.addDays("2026-11-01", 1), "2026-11-02"); // US fall-back day
});

test("toLocalInput converts an offset ISO string to local wall time", () => {
  assert.equal(L.toLocalInput("2026-12-01T09:00:00-05:00"), "2026-12-01T09:00");
  assert.equal(L.toLocalInput("2026-12-01T14:00:00Z"), "2026-12-01T09:00");
  assert.equal(L.toLocalInput("2026-12-01T06:00:00-08:00"), "2026-12-01T09:00");
});

test("fromLocalInput adds the local UTC offset, including DST", () => {
  assert.equal(L.fromLocalInput("2026-12-01T09:00"), "2026-12-01T09:00:00-05:00");
  assert.equal(L.fromLocalInput("2026-07-01T09:00"), "2026-07-01T09:00:00-04:00");
});

test("apiToForm shows an all-day end as inclusive", () => {
  const f = L.apiToForm({ title: "B", allDay: true, start: "2026-12-05", end: "2026-12-06", location: "", notes: "", attendees: [] });
  assert.equal(f.allDay, true);
  assert.equal(f.start, "2026-12-05");
  assert.equal(f.end, "2026-12-05"); // one-day event: start == inclusive end
});

test("apiToForm for a multi-day all-day event", () => {
  const f = L.apiToForm({ title: "Trip", allDay: true, start: "2026-12-05", end: "2026-12-09", attendees: [] });
  assert.equal(f.end, "2026-12-08");
});

test("apiToForm for a timed event uses local input values", () => {
  const f = L.apiToForm({ title: "T", allDay: false, start: "2026-12-01T09:00:00-05:00", end: "2026-12-01T10:30:00-05:00", location: "Main St", notes: "n", attendees: ["dad@gmail.com"] });
  assert.deepEqual(f, { title: "T", allDay: false, start: "2026-12-01T09:00", end: "2026-12-01T10:30", location: "Main St", notes: "n", attendees: ["dad@gmail.com"] });
});

test("formToPayload sends an exclusive all-day end and no time zone", () => {
  const p = L.formToPayload({ title: " B ", allDay: true, start: "2026-12-05", end: "2026-12-05", location: "", notes: "", attendees: [] }, "America/New_York");
  assert.deepEqual(p, { title: "B", all_day: true, start: "2026-12-05", end: "2026-12-06", location: "", notes: "", attendees: [] });
});

test("formToPayload for timed events includes offset and time zone", () => {
  const p = L.formToPayload({ title: "T", allDay: false, start: "2026-12-01T09:00", end: "2026-12-01T10:00", location: "x", notes: "y", attendees: ["a@b.com"] }, "America/New_York");
  assert.equal(p.start, "2026-12-01T09:00:00-05:00");
  assert.equal(p.end, "2026-12-01T10:00:00-05:00");
  assert.equal(p.time_zone, "America/New_York");
  assert.equal(p.all_day, false);
});

test("hostile text passes through untouched (rendering escapes it)", () => {
  const p = L.formToPayload({ title: "<b>x</b>", allDay: true, start: "2026-12-05", end: "2026-12-05", location: "", notes: "<script>", attendees: [] }, "UTC");
  assert.equal(p.title, "<b>x</b>");
  assert.equal(p.notes, "<script>");
});

test("switchAllDay converts input values both ways", () => {
  assert.deepEqual(L.switchAllDay({ start: "2026-12-01T09:00", end: "2026-12-01T10:00" }, true), { start: "2026-12-01", end: "2026-12-01" });
  assert.deepEqual(L.switchAllDay({ start: "2026-12-01", end: "2026-12-03" }, false), { start: "2026-12-01T09:00", end: "2026-12-03T10:00" });
  assert.deepEqual(L.switchAllDay({ start: "", end: "" }, false), { start: "", end: "" });
});

test("attendeesChanged compares as sets", () => {
  assert.equal(L.attendeesChanged(["a@x.com", "b@x.com"], ["b@x.com", "a@x.com"]), false);
  assert.equal(L.attendeesChanged(["a@x.com"], ["a@x.com", "b@x.com"]), true);
  assert.equal(L.attendeesChanged([], []), false);
});

test("defaultTimes rounds up to the next hour and lasts one hour", () => {
  const d = new Date("2026-12-01T09:20:00-05:00");
  assert.deepEqual(L.defaultTimes(d), { start: "2026-12-01T10:00", end: "2026-12-01T11:00" });
});

test("defaultTimes for a clicked day starts at 9am", () => {
  assert.deepEqual(L.defaultTimes(null, "2026-12-05"), { start: "2026-12-05T09:00", end: "2026-12-05T10:00" });
});

test("hourFrom gives a one-hour slot starting exactly at the clicked time", () => {
  const d = new Date("2026-12-01T14:30:00-05:00");
  assert.deepEqual(L.hourFrom(d), { start: "2026-12-01T14:30", end: "2026-12-01T15:30" });
});

test("hourFrom crosses midnight", () => {
  const d = new Date("2026-12-01T23:30:00-05:00");
  assert.deepEqual(L.hourFrom(d), { start: "2026-12-01T23:30", end: "2026-12-02T00:30" });
});
