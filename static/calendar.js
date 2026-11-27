(function () {
  'use strict';

  const L = window.EventLib;
  const app = document.getElementById('app');
  const members = JSON.parse(app.dataset.members);
  const colorOf = Object.fromEntries(members.map((m) => [m.email, m.color]));
  const NO_OWNER_COLOR = '#6b7280';
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const $ = (id) => document.getElementById(id);

  const dialog = $('event-dialog');
  const form = $('event-form');
  const startInput = $('event-start');
  const endInput = $('event-end');
  const allDayInput = $('event-all-day');

  // ---------- API ----------
  class ApiError extends Error {}

  async function errorText(res) {
    try {
      const body = await res.json();
      if (typeof body.detail === 'string') return body.detail;
      if (Array.isArray(body.detail) && body.detail.length) {
        return body.detail.map((d) => String(d.msg || '').replace(/^Value error, /, '')).join(' ');
      }
    } catch (_) { /* not JSON */ }
    return 'Something went wrong. Please try again.';
  }

  async function api(method, url, body) {
    let res;
    try {
      res = await fetch(url, {
        method,
        credentials: 'same-origin',
        headers: { 'X-CSRF-Token': csrf, ...(body ? { 'Content-Type': 'application/json' } : {}) },
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch (_) {
      throw new ApiError("Couldn't reach the server. Check your connection and try again.");
    }
    if (res.status === 401) {
      window.location.href = '/login';
      throw new ApiError('Your sign-in expired. Redirecting to sign in…');
    }
    if (!res.ok) throw new ApiError(await errorText(res));
    return res.status === 204 ? null : res.json();
  }

  // ---------- attendees checkboxes (built with DOM APIs, never innerHTML) ----------
  const attendeeBoxes = [];
  for (const m of members) {
    const label = document.createElement('label');
    label.className = 'check';
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.value = m.email;
    const dot = document.createElement('span');
    dot.className = 'dot';
    dot.style.background = m.color;
    label.append(box, dot, document.createTextNode(' ' + m.email));
    $('event-attendees').append(label);
    attendeeBoxes.push(box);
  }

  // ---------- form state ----------
  let editing = null; // { id, familyAttendees } while editing, null when creating

  function showError(message) {
    const p = $('event-error');
    p.textContent = message;
    p.hidden = !message;
    if (message) p.scrollIntoView({ block: 'nearest' });
  }

  function setAllDayUI(isAllDay, values) {
    allDayInput.checked = isAllDay;
    startInput.type = isAllDay ? 'date' : 'datetime-local';
    endInput.type = isAllDay ? 'date' : 'datetime-local';
    startInput.value = values.start;
    endInput.value = values.end;
  }

  function openForm({ heading, values, id, createdBy }) {
    showError('');
    $('event-heading').textContent = heading;
    $('event-title').value = values.title;
    $('event-location').value = values.location;
    $('event-notes').value = values.notes;
    setAllDayUI(values.allDay, { start: values.start, end: values.end });
    const familyAttendees = values.attendees.filter((e) => colorOf[e]);
    for (const box of attendeeBoxes) box.checked = familyAttendees.includes(box.value);
    editing = id ? { id, familyAttendees } : null;
    $('event-delete').hidden = !id;
    const creator = $('event-creator');
    creator.textContent = createdBy ? `Added by ${createdBy}` : '';
    creator.hidden = !createdBy;
    dialog.showModal();
    $('event-title').focus();
  }

  function openCreate(times) {
    openForm({
      heading: 'New event',
      values: { title: '', allDay: false, location: '', notes: '', attendees: [], ...times },
    });
  }

  function readForm() {
    return {
      title: $('event-title').value,
      allDay: allDayInput.checked,
      start: startInput.value,
      end: endInput.value,
      location: $('event-location').value,
      notes: $('event-notes').value,
      attendees: attendeeBoxes.filter((b) => b.checked).map((b) => b.value),
    };
  }

  allDayInput.addEventListener('change', () => {
    setAllDayUI(allDayInput.checked, L.switchAllDay({ start: startInput.value, end: endInput.value }, allDayInput.checked));
  });

  function setBusy(busy) {
    $('event-save').disabled = busy;
    $('event-delete').disabled = busy;
  }

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    showError('');
    const f = readForm();
    if (!f.title.trim()) return showError('Please enter a title.');
    if (!f.start || !f.end) return showError('Please choose a start and end.');
    setBusy(true);
    try {
      const payload = L.formToPayload(f, timeZone);
      if (editing) {
        // Don't rewrite the guest list (it may include non-family guests) unless the user changed it.
        if (!L.attendeesChanged(editing.familyAttendees, f.attendees)) delete payload.attendees;
        await api('PATCH', `/api/events/${encodeURIComponent(editing.id)}`, payload);
      } else {
        await api('POST', '/api/events', payload);
      }
      dialog.close();
      calendar.refetchEvents();
    } catch (err) {
      showError(err instanceof ApiError ? err.message : 'Something went wrong. Please try again.');
    } finally {
      setBusy(false);
    }
  });

  $('event-delete').addEventListener('click', async () => {
    if (!editing || !window.confirm('Delete this event?')) return;
    setBusy(true);
    try {
      await api('DELETE', `/api/events/${encodeURIComponent(editing.id)}`);
      dialog.close();
      calendar.refetchEvents();
    } catch (err) {
      showError(err instanceof ApiError ? err.message : 'Something went wrong. Please try again.');
    } finally {
      setBusy(false);
    }
  });

  $('event-cancel').addEventListener('click', () => dialog.close());
  $('new-event').addEventListener('click', () => openCreate(L.defaultTimes(new Date())));

  // ---------- calendar ----------
  const banner = $('banner');

  async function loadEvents(info) {
    const qs = `from=${encodeURIComponent(info.startStr)}&to=${encodeURIComponent(info.endStr)}`;
    try {
      const data = await api('GET', `/api/events?${qs}`);
      banner.hidden = true;
      return data.events.map((ev) => {
        const color = colorOf[ev.createdBy] || NO_OWNER_COLOR;
        return {
          id: ev.id, title: ev.title, start: ev.start, end: ev.end, allDay: ev.allDay,
          backgroundColor: color, borderColor: color, extendedProps: { raw: ev },
        };
      });
    } catch (err) {
      banner.textContent = err instanceof ApiError ? err.message : "Couldn't load events.";
      banner.hidden = false;
      return [];
    }
  }

  const narrow = window.matchMedia('(max-width: 699px)').matches;
  const calendar = new FullCalendar.Calendar($('calendar'), {
    initialView: narrow ? 'timeGridWeek' : 'dayGridMonth',
    headerToolbar: {
      left: narrow ? 'prev,next' : 'prev,next today',
      center: 'title',
      right: 'dayGridMonth,timeGridWeek',
    },
    height: 'auto',
    nowIndicator: true,
    dayMaxEvents: true,
    events: loadEvents,
    dateClick(info) {
      openCreate(info.allDay ? L.defaultTimes(null, info.dateStr) : L.hourFrom(info.date));
    },
    eventClick(info) {
      const ev = info.event.extendedProps.raw;
      openForm({ heading: 'Edit event', values: L.apiToForm(ev), id: ev.id, createdBy: ev.createdBy });
    },
  });
  calendar.render();
})();
