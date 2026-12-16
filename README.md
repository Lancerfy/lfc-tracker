# LFC Tracker

A fan-made Liverpool app: predicted line-ups for the next three games, deep stats (xG, pressing, ball carrying, workload), news, transfer rumours rated by source credibility, fixtures with UK TV channels and ticket notes, and a live match panel.

- Live scores, events, stats, line-ups and commentary come from ESPN's free public match feed, fetched by the page every minute during a game. No AI and no API key.
- Everything else lives in `data.json`, which is refreshed daily. The page picks up a new `data.json` on load, on Refresh, and every 15 minutes while open.

Unofficial and not affiliated with Liverpool FC.
