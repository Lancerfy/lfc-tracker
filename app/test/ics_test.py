"""Checks the calendar feed: valid RFC 5545 shape, and hostile data can't break out of a field."""
import sys, re, pathlib, datetime as dt
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import ics

def check(text, want_events):
    assert text.endswith("\r\n") and "\n" not in text.replace("\r\n", ""), "lines must be CRLF only"
    for ln in text.split("\r\n"):
        assert len(ln.encode()) <= 75, "line too long: %r" % ln
    un = re.sub(r"\r\n ", "", text).split("\r\n")[:-1]
    assert un[0] == "BEGIN:VCALENDAR" and un[-1] == "END:VCALENDAR"
    props = [l.split(":", 1)[0].split(";")[0] for l in un]
    assert props.count("BEGIN") - 1 == props.count("END") - 1 == want_events, (props.count("BEGIN"), want_events)
    ok = {"BEGIN", "END", "VERSION", "PRODID", "CALSCALE", "METHOD", "X-WR-CALNAME", "X-WR-TIMEZONE", "REFRESH-INTERVAL",
          "X-PUBLISHED-TTL", "UID", "DTSTAMP", "SEQUENCE", "DTSTART", "DURATION", "SUMMARY", "LOCATION", "DESCRIPTION", "URL"}
    assert set(props) <= ok, "unexpected property (injection?): %s" % (set(props) - ok)
    for l in un:
        if l.split(":", 1)[0] in ("SUMMARY", "LOCATION", "DESCRIPTION"):
            v = l.split(":", 1)[1]
            assert not re.search(r"(?<!\\)[,;]", re.sub(r"\\\\", "", v)), "unescaped , or ; in %r" % l
    uids = [l for l in un if l.startswith("UID:")]
    assert len(uids) == len(set(uids)), "duplicate UID"
    return un

site = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "site")
real = (site / "fixtures.ics").read_bytes().decode("utf-8")
n = real.count("BEGIN:VEVENT")
assert n >= 1, "calendar feed has no games"
check(real, n)

evil = "Evil\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nSUMMARY:pwned;x,y\\ " + "é" * 80 + "\x00<script>"
cal = [{"id": "1", "ko": "2027-01-02T15:00:00Z", "opp": evil, "ha": "A", "comp": evil, "venue": evil, "tbc": True},
       {"id": "1", "ko": "2027-01-02T15:00:00Z", "opp": "Dup", "ha": "H"},
       {"id": "2;X", "ko": "2027-01-03T15:00:00Z", "opp": "Bad id"},
       {"id": "3", "ko": "not a date", "opp": "Bad date"},
       {"id": "4", "ko": "2027-01-04T20:00:00Z", "opp": "Spurs", "ha": "H", "comp": "Premier League", "venue": "Anfield"},
       "junk", None]
watch = {"2027-01-02": {"tv": [evil, 5]}, "2027-01-04": {"tv": ["Sky Sports"]}}
un = check(ics.make(cal, watch, dt.datetime(2026, 12, 17, tzinfo=dt.timezone.utc)), 2)
assert "SUMMARY:Liverpool v Spurs (Sky Sports)" in un
assert ics.make(None, None).count("VEVENT") == 0 and ics.make({"x": 1}, "x").count("VEVENT") == 0
print("ICS PASS", n, "games")
