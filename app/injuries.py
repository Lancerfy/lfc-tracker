"""Injuries and doubts from the Premier League, every hour, in plain code (no AI).

Reads Fantasy Premier League's public data (each player's status, news and chance of playing, updated by the
Premier League several times a day) and keeps data.json "out" in step: [name, "out"|"doubt"|"back", note].
The model reads "out" for every fixture, so the predicted XI drops injured players and lowers doubts on its own.
A researched note is kept while it agrees with the Premier League's status; otherwise the Premier League's note
is used. Players the Premier League no longer lists come off (a researched "back" note stays for context).
Run: python3 -I injuries.py
"""
import json, pathlib, re, html, subprocess, unicodedata, datetime as dt

D = pathlib.Path(__file__).parent
FPL = "https://fantasy.premierleague.com/api/bootstrap-static/"


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn").lower()


def clean(t, n=200):
    t = html.unescape(re.sub(r"<[^>]*>", " ", str(t if t is not None else "")))
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f<>]", " ", t)).strip()[:n]


def fpl_out(fpl):
    """Liverpool players the Premier League lists as injured, suspended, unavailable or doubtful (not loans/departures)."""
    team = next((t.get("id") for t in fpl.get("teams") or [] if isinstance(t, dict) and t.get("name") == "Liverpool"), None)
    out = []
    if team is None: return out
    for p in fpl.get("elements") or []:
        if not isinstance(p, dict) or p.get("team") != team: continue
        st, ch, news = p.get("status"), p.get("chance_of_playing_next_round"), clean(p.get("news"), 160)
        if st not in ("i", "d", "s", "n") or not news: continue
        if re.search(r"\b(has joined|on loan|permanently|left the club)\b", news, re.I): continue
        ch = ch if isinstance(ch, int) and 0 <= ch <= 100 else None
        kind = "doubt" if st == "d" or (ch is not None and ch >= 50) else "out"
        out.append({"name": clean(f"{p.get('first_name', '')} {p.get('second_name', '')}", 50), "web": clean(p.get("web_name"), 30),
                    "kind": kind, "chance": ch, "news": news, "added": clean(p.get("news_added"), 10)})
    return out


def merge_out(old, auto):
    def key(n):
        w = norm(n).split()
        return w[-1] if w else ""
    old = [r for r in (old or []) if isinstance(r, list) and len(r) >= 3 and all(isinstance(x, str) for x in r[:3])]
    prev = {key(r[0]): r for r in old}
    rows = []
    for a in auto:
        r = prev.get(key(a["name"])) or prev.get(key(a["web"]))
        note = a["news"] + (f" (Premier League, {a['added']})" if a["added"] else " (Premier League)")
        if r and r[1] == a["kind"] and (r[2] == note or (a["news"] and a["news"] in r[2] and "Premier League" in r[2])):
            rows.append([r[0], a["kind"], r[2]])
        elif r and r[1] == a["kind"] and len(r[2]) > 10:
            base = re.sub(r" Latest from the Premier League.*$", "", r[2])
            rows.append([r[0], a["kind"], base + (f" Latest from the Premier League ({a['added']}): {a['news']}." if a["news"] else "")])
        else: rows.append([r[0] if r else a["name"], a["kind"], note])
    have = {key(r[0]) for r in rows}
    rows += [r for r in old if r[1] == "back" and key(r[0]) not in have][:3]
    return rows


def main():
    raw = subprocess.run(["curl", "-sL", "--compressed", "-m", "30", "-A", "lfc-tracker (+https://lancerfy.github.io/lfc-tracker/)", FPL], capture_output=True).stdout
    try: fpl = json.loads(raw)
    except ValueError: print("injuries skipped: no data from the Premier League"); return
    auto = fpl_out(fpl)
    if not auto and not any(isinstance(t, dict) and t.get("name") == "Liverpool" for t in fpl.get("teams") or []):
        print("injuries skipped: Liverpool not in the data"); return
    data = json.loads((D / "data.json").read_text())
    new = merge_out(data.get("out"), auto)
    # notes written before a game that has now been played ("before Spurs", "out tonight") are trimmed
    import sys; sys.path.insert(0, str(D))
    import stale
    hist = D / "history" / "games.json"
    games = list(json.loads(hist.read_text()).values()) if hist.exists() else []
    probe = dict(data, out=new)
    trimmed = stale.prune(probe, games)
    new = probe["out"]
    if trimmed or new != data.get("out"):
        data["out"] = new
        data["outUpdated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        (D / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    for r in new: print(" ", r[1], r[0], "|", r[2][:70])


if __name__ == "__main__":
    main()
