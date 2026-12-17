// Liverpool FC Tracker alerts (Cloudflare Worker). The logic and its notes are in lib.js.
import { handle, scheduled, json, cors } from "./lib.js";
export default {
  fetch: (req, env) => handle(req, env).catch(() => json({ error: "server" }, 500, cors(req))),
  scheduled: (ev, env, ctx) => ctx.waitUntil(scheduled(env, ev.scheduledTime)),
};
