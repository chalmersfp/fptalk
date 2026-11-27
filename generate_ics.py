import os.path
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator
from zoneinfo import ZoneInfo

import frontmatter
import markdown
from bs4 import BeautifulSoup
from icalendar import Calendar, Event, vText

TZ = ZoneInfo("Europe/Stockholm")
NO_VALUE = object()
ID = lambda x: x


class Seminar:

    def __init__(self, path: Path):
        self.path: Path = path
        self.post: frontmatter.Post = frontmatter.load(path)
        self.metadata: dict[str, object] = self.post.metadata

    def _meta[A](self, key: str, default: A = NO_VALUE, transform: Callable = ID) -> A:
        value = self.metadata.get(key, default)
        if value is NO_VALUE:
            raise RuntimeError(f'Missing required metadata {key}')
        return transform(value)

    @property
    def body_html(self) -> str:
        return markdown.markdown(self.post.content)

    @property
    def body_plain(self) -> str:
        return self.post.content

    @property
    def title_html(self) -> str:
        return self._meta('title', transform=markdown_inline)

    @property
    def title_plain(self) -> str:
        return plainify(self.title_html)

    @property
    def speaker_html(self) -> str:
        return self._meta('speaker', transform=markdown_inline)

    @property
    def speaker_plain(self) -> str:
        return plainify(self.speaker_html)

    @property
    def place(self) -> str:
        return self._meta('place')

    @property
    def start_time(self) -> datetime:
        return self._meta('date', transform=with_tz).astimezone(timezone.utc)

    @property
    def end_time(self) -> datetime:
        duration = timedelta(minutes=self._meta('duration', default=60))
        return self.start_time + duration

    @property
    def lastchange(self) -> datetime:
        return datetime.fromtimestamp(os.path.getmtime(self.path))

    @property
    def announced_start(self) -> str:
        return self.start_time.astimezone(TZ).strftime('%H:%M (%Z) on %B %d')

    def announced_place(self, html: bool) -> str:
        place: str = self.place
        if online := self._meta('online', None):
            place += ' or online '
            place += f'<a href="{online}">{online}</a>' if html else online
            place += ' (Password: fptalk)'
        return place


def plainify(html: str) -> str:
    """Extract plain text from html."""
    return BeautifulSoup(html, "html.parser").get_text("\n", strip=True)


def urlify(s: str) -> str:
    """Turn string into url-compatible string."""

    def transform(c: str) -> str:
        if not c.isascii():
            return ''
        elif c.isalnum():
            return c.lower()
        return '-'

    return ''.join(map(transform, s))


def markdown_inline(source: str) -> str:
    """Render inline Markdown without the surrounding paragraph."""
    soup = BeautifulSoup(markdown.markdown(source), 'html.parser')

    paragraph, *other = soup.contents
    if other or getattr(paragraph, 'name') != 'p':
        raise ValueError('Expected a single paragraph of inline Markdown.')

    return paragraph.decode_contents()


def with_tz(d: datetime) -> datetime:
    return datetime(
        d.year,
        d.month,
        d.day,
        d.hour,
        d.minute,
        tzinfo=TZ,
    )


def iterate_events(directory: Path) -> Iterator[Path]:
    for subdir, _, events in directory.walk():
        # Skip special pages that are not talk collections from a specific year.
        if not subdir.name.isnumeric():
            continue

        for event in events:
            event = subdir / event
            if event.is_file() and event.suffix == '.md':
                yield event


def generate_event(seminar: Seminar) -> Event:
    event = Event()
    event.uid = f'{urlify(seminar.title_plain)}@fp.chalmers.se'
    event.summary = f'FP-Talk {seminar.speaker_plain}'
    event.location = seminar.place

    event.start = seminar.start_time
    event.end = seminar.end_time
    event.stamp = seminar.lastchange

    event.description = f"""
Time: {seminar.announced_start}
Place: {seminar.place}
Speaker: {seminar.speaker_plain}

{seminar.title_plain}
{seminar.body_plain}
    """.strip()

    html_description = f"""
    <html>
    <body>
    <p>
        Time: {seminar.announced_start}<br>
        Place: {seminar.announced_place(html=True)}<br>
        Speaker: {seminar.speaker_html}
    </p>
    <p><b>{seminar.title_html}</b></p>
    <div style="font-style: italic;">
        {seminar.body_html}
    </div>
    </body>
    </html>    
    """.strip()
    event.add(
        'X-ALT-DESC',
        vText(html_description, params={'FMTTYPE': 'text/html'}),
        encode=False,
    )

    return event


def generate_calendar(events: list[Event]) -> Calendar:
    cal = Calendar()

    cal.version = '2.0'
    cal.prodid = '-//Functional Programming Seminar//EN'
    cal.calscale = 'GREGORIAN'

    for event in sorted(events, key=lambda e: e.start, reverse=True):
        cal.add_component(event)
    return cal


def write_calendar_file(path: Path, events: list[Event]):
    cal = generate_calendar(events)
    path.write_bytes(cal.to_ical())


def convert_all(src: Path, dst: Path):
    all_events = []

    for path in iterate_events(src):
        try:
            event = generate_event(Seminar(path))
            all_events.append(event)

            parent_dir = dst / path.relative_to(src).parent / path.stem.lower()
            write_calendar_file(parent_dir / 'event.ics', [event])
        except Exception as e:
            print(f'{path}: {e}')

    print(f'Wrote {len(all_events)} event calendars.')
    write_calendar_file(dst / 'calendar.ics', all_events)


if __name__ == '__main__':
    convert_all(Path('talks'), Path('public'))
