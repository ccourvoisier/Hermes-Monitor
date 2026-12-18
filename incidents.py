"""Local incident journal. Store aliases, bounded status codes and times only."""
import sqlite3
import time
from contextlib import contextmanager

from slack_alerts import EVENTS, observations

DAY = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents(
    id INTEGER PRIMARY KEY, host TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL,
    started INTEGER NOT NULL, ended INTEGER, acknowledged INTEGER, reason TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_open ON incidents(host,event) WHERE ended IS NULL;
CREATE TABLE IF NOT EXISTS maintenance(host TEXT PRIMARY KEY, until INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS deliveries(
    at INTEGER NOT NULL, host TEXT NOT NULL, event TEXT NOT NULL, kind TEXT NOT NULL, ok INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS spans(host TEXT, start INTEGER, stop INTEGER, online INTEGER);
CREATE INDEX IF NOT EXISTS span_lookup ON spans(host,stop);
"""


class IncidentStore:
    def __init__(self, path):
        self.error = ""
        self.last = {}
        self.stopped = set()
        self.last_prune = 0
        self.db = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(path, timeout=0.25)
            self.db.executescript(SCHEMA)
        except (OSError, sqlite3.Error):
            if self.db:
                self.db.close()
            self.db = sqlite3.connect(":memory:")
            self.db.executescript(SCHEMA)
            self.error = "Historique indisponible sur disque. Suivi temporaire en mémoire."
        self.db.row_factory = sqlite3.Row
        self.pauses = dict(self.db.execute("SELECT host, until FROM maintenance"))
        self.acked = set()
        self.reload()

    def reload(self):
        self.active = {(r["host"], r["event"]): r for r in
                       self.db.execute("SELECT * FROM incidents WHERE ended IS NULL")}
        self.acked = {pair for pair, row in self.active.items() if row["acknowledged"] is not None}

    @contextmanager
    def transaction(self):
        try:
            with self.db:
                yield
        except sqlite3.Error:
            self.error = "Écriture de l’historique impossible. Vérifie le disque et les droits."
            self.last.clear()
            try:
                self.reload()
            except sqlite3.Error:
                pass

    def maintenance(self, host, minutes):
        until = int(time.time()) + minutes * 60 if minutes else 0
        with self.transaction():
            self.db.execute("INSERT OR REPLACE INTO maintenance VALUES (?,?)", (host, until))
        self.pauses[host] = until

    def muted(self, host):
        return self.pauses.get(host, 0) > time.time()

    def acknowledge(self, ident):
        with self.transaction():
            self.db.execute("UPDATE incidents SET acknowledged=? WHERE id=? AND ended IS NULL AND acknowledged IS NULL",
                            (int(time.time()), ident))
            self.reload()

    def delivered(self, entries, ok):
        stamp = int(time.time())
        with self.transaction():
            self.db.executemany("INSERT INTO deliveries VALUES (?,?,?,?,?)",
                                [(stamp, h, e, kind, int(ok)) for h, e, kind in entries])

    def sample(self, host, online, stamp, interval):
        # Credit only the gap between consecutive readings in this process.
        prior = self.last.get(host)
        rowid = None
        if prior:
            then, was_online, rowid = prior
            if 0 < stamp-then <= interval + 15:
                if rowid is None:
                    rowid = self.db.execute("INSERT INTO spans VALUES (?,?,?,?)",
                                            (host, then, stamp, was_online)).lastrowid
                else:
                    self.db.execute("UPDATE spans SET stop=? WHERE rowid=?", (stamp, rowid))
            elif stamp != then:
                rowid = None
            if online != was_online:
                rowid = None
        self.last[host] = stamp, online, rowid

    def observe(self, records, cfg):
        stamp = int(time.time())
        self.stopped.clear()
        monitored = {h["name"] for h in cfg.get("hosts", [])}
        if cfg.get("local"):
            monitored.add("LOCAL")
        samples = {h: r for h, r in records.items() if h in monitored}
        self.last = {h: v for h, v in self.last.items() if h in samples}
        with self.transaction():
            if stamp - self.last_prune >= 3600:
                self.db.execute("DELETE FROM incidents WHERE ended < ?", (stamp-90*DAY,))
                self.db.execute("DELETE FROM deliveries WHERE at < ?", (stamp-90*DAY,))
                self.db.execute("DELETE FROM spans WHERE stop < ?", (stamp-8*DAY,))
                self.db.execute("DELETE FROM maintenance WHERE until <= ?", (stamp,))
                self.last_prune = stamp
            for host, record in samples.items():
                self.sample(host, "data" in record, stamp, cfg.get("interval", 30))
            for host, event, problem, detail in observations(samples, cfg):
                if problem:
                    # Detail comes only from the fixed vocabulary in observations.
                    self.db.execute("""INSERT INTO incidents(host,event,detail,started) VALUES (?,?,?,?)
                        ON CONFLICT(host,event) WHERE ended IS NULL DO UPDATE SET detail=excluded.detail
                        WHERE detail<>excluded.detail""", (host, event, detail or EVENTS[event][0], stamp))
                else:
                    self.finish(host, event, stamp, "Résolu")
            for host, event in self.active:
                data = samples.get(host, {}).get("data")
                if host not in monitored or (data and disabled(host, event, data, cfg)):
                    self.finish(host, event, stamp, "Suivi arrêté")
                    self.stopped.add((host, event))
            self.reload()

    def finish(self, host, event, stamp, reason):
        self.db.execute("UPDATE incidents SET ended=?,reason=? WHERE host=? AND event=? AND ended IS NULL",
                        (stamp, reason, host, event))

    def availability(self, host, window, stamp=None):
        stamp = int(time.time()) if stamp is None else stamp
        start = stamp - window
        totals = dict(self.db.execute("""SELECT online, sum(min(stop,?)-max(start,?)) FROM spans
                     WHERE host=? AND stop>? AND start<? GROUP BY online""", (stamp, start, host, start, stamp)))
        covered = sum(totals.values())
        return (totals.get(1, 0)/covered if covered else None), covered

    def history(self, table, host=None):
        if table == "incidents":
            order = "ended IS NULL DESC, started DESC, id DESC"
        elif table == "deliveries":
            order = "at DESC, rowid DESC"
        else:
            raise ValueError("Invalid history")
        query = "SELECT * FROM "+table+(" WHERE host=?" if host else "")+" ORDER BY "+order+" LIMIT 500"
        return list(self.db.execute(query, (host,) if host else ()))


def disabled(host, event, data, cfg):
    if event in ("internet", "dns"):
        return event not in data
    if event == "proxy":
        return data.get("proxy") == "disabled"
    if event == "cron":
        return data.get("cron_enabled") is False
    if event in ("gateway", "degraded"):
        agents = data.get("agents", [])
        return bool(agents) and all(a.get("gateway") == "disabled" for a in agents)
    if event == "console":
        required = (cfg.get("require_local_console") if host == "LOCAL" else
                    data.get("require_console") or any(h["name"]==host and h.get("require_console")
                                                      for h in cfg.get("hosts", [])))
        return not required or (data.get("console_session") or {}).get("state") == "disabled"
    return False
