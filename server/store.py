"""SQLite: historico de conferencias, alertas, alvos e cupons."""
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SEED_PATH = os.environ.get("PLAYFRAME_SEED", os.environ.get("CHECKPOINT_SEED", os.path.join(BASE_DIR, "seed_catalog.json")))
DB_PATH = os.environ.get("PLAYFRAME_DB", os.environ.get("CHECKPOINT_DB", os.path.join(BASE_DIR, "playframe.db")))
MANUAL_COUPONS_PATH = os.path.join(BASE_DIR, "coupons.json")

_lock = threading.Lock()


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect(db_path=None):
    conn = sqlite3.connect(db_path or DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT NOT NULL, store TEXT NOT NULL, url TEXT,
    checked_at TEXT NOT NULL, status TEXT NOT NULL,
    primary_pix REAL, primary_list REAL,
    secondary_pix REAL, rental_pix REAL, rental_days INTEGER,
    available INTEGER, error TEXT, primary_url TEXT, opens_on TEXT
);
CREATE INDEX IF NOT EXISTS idx_checks_offer ON checks(game_id, store, id);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL, game_id TEXT, store TEXT,
    created_at TEXT NOT NULL, message TEXT NOT NULL,
    old_price REAL, new_price REAL, details TEXT
);
CREATE TABLE IF NOT EXISTS targets (
    game_id TEXT PRIMARY KEY, target_pix REAL NOT NULL,
    created_at TEXT NOT NULL, last_hit_price REAL, last_hit_at TEXT
);
CREATE TABLE IF NOT EXISTS coupons (
    store TEXT NOT NULL, code TEXT NOT NULL,
    description TEXT, valid_until TEXT, checked_at TEXT, source TEXT,
    PRIMARY KEY (store, code)
);
"""


def load_seed(seed_path=None):
    with open(seed_path or SEED_PATH, encoding="utf-8") as f:
        return json.load(f)


def init_db(db_path=None, seed_path=None):
    """Cria tabelas e, na primeira vez, importa o seed como historico
    inicial (precos com a data em que foram conferidos) e os cupons."""
    with _lock, connect(db_path) as conn:
        conn.executescript(SCHEMA)
        # Bancos antigos: colunas da URL da primaria / licenca de abertura.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(checks)")}
        for col in ("primary_url", "opens_on"):
            if col not in cols:
                conn.execute(f"ALTER TABLE checks ADD COLUMN {col} TEXT")
        seed = load_seed(seed_path)
        if conn.execute("SELECT COUNT(*) FROM checks").fetchone()[0] == 0:
            items = list(seed["games"]) + [
                {**r, "id": "rel-" + r["id"]} for r in seed.get("releases", [])]
            for game in items:
                for offer in game["offers"]:
                    p, s, r = offer.get("primary"), offer.get("secondary"), offer.get("rental")
                    conn.execute(
                        "INSERT INTO checks (game_id, store, url, checked_at, status,"
                        " primary_pix, primary_list, secondary_pix, rental_pix, rental_days)"
                        " VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (game["id"], offer["store"], offer["url"], offer["checked_at"],
                         offer.get("status", "ok"),
                         p and p.get("pix"), p and p.get("list"),
                         s and s.get("pix"), r and r.get("pix"), r and r.get("days")))
        # Jogos/lancamentos adicionados depois: importa o preco do seed se
        # ainda nao houver conferencia deles (banco ja existente).
        extra_items = list(seed["games"]) + [
            {**r, "id": "rel-" + r["id"]} for r in seed.get("releases", [])]
        for rel in extra_items:
            gid = rel["id"]
            for offer in rel["offers"]:
                if conn.execute(
                        "SELECT COUNT(*) FROM checks WHERE game_id=? AND store=?",
                        (gid, offer["store"])).fetchone()[0]:
                    continue
                p, s, r = offer.get("primary"), offer.get("secondary"), offer.get("rental")
                conn.execute(
                    "INSERT INTO checks (game_id, store, url, checked_at, status,"
                    " primary_pix, primary_list, secondary_pix, rental_pix, rental_days)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (gid, offer["store"], offer["url"], offer["checked_at"],
                     offer.get("status", "ok"),
                     p and p.get("pix"), p and p.get("list"),
                     s and s.get("pix"), r and r.get("pix"), r and r.get("days")))
        for coupon in seed.get("coupons", []):
            conn.execute(
                "INSERT OR IGNORE INTO coupons VALUES (?,?,?,?,?,?)",
                (coupon["store"], coupon["code"], coupon.get("description"),
                 coupon.get("valid_until"), coupon.get("checked_at"), "seed"))
        _import_manual_coupons(conn)
    return seed


def _import_manual_coupons(conn):
    """Cupons cadastrados a mao em server/coupons.json (lista no schema do seed)."""
    if not os.path.exists(MANUAL_COUPONS_PATH):
        return
    try:
        with open(MANUAL_COUPONS_PATH, encoding="utf-8") as f:
            coupons = json.load(f)
    except (ValueError, OSError):
        return
    for c in coupons:
        conn.execute(
            "INSERT OR REPLACE INTO coupons VALUES (?,?,?,?,?,?)",
            (c["store"], c["code"], c.get("description"), c.get("valid_until"),
             c.get("checked_at") or now_iso(), "manual"))


def last_good(conn, game_id, store):
    return conn.execute(
        "SELECT * FROM checks WHERE game_id=? AND store=? AND status='ok'"
        " AND primary_pix IS NOT NULL ORDER BY id DESC LIMIT 1",
        (game_id, store)).fetchone()


def latest_check(conn, game_id, store):
    return conn.execute(
        "SELECT * FROM checks WHERE game_id=? AND store=? ORDER BY id DESC LIMIT 1",
        (game_id, store)).fetchone()


def record_check(conn, game_id, store, url, status, result=None, error=None,
                 checked_at=None):
    result = result or {}
    p, s, r = result.get("primary"), result.get("secondary"), result.get("rental")
    available = result.get("available")
    conn.execute(
        "INSERT INTO checks (game_id, store, url, checked_at, status, primary_pix,"
        " primary_list, secondary_pix, rental_pix, rental_days, available, error,"
        " primary_url, opens_on)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (game_id, store, url, checked_at or now_iso(), status,
         p and p.get("pix"), p and p.get("list"), s and s.get("pix"),
         r and r.get("pix"), r and r.get("days"),
         None if available is None else int(bool(available)), error,
         result.get("primary_url"), result.get("opens_on")))


def add_alert(conn, type_, game_id, store, message, old=None, new=None, details=None):
    conn.execute(
        "INSERT INTO alerts (type, game_id, store, created_at, message,"
        " old_price, new_price, details) VALUES (?,?,?,?,?,?,?,?)",
        (type_, game_id, store, now_iso(), message, old, new,
         json.dumps(details, ensure_ascii=False) if details else None))


def catalog(db_path=None, seed_path=None):
    """Schema do seed, com o preco mais recente por oferta. Se a ultima
    conferencia falhou, mantem o ultimo preco bom e a data dele, com
    status 'error' e o erro/last_attempt_at explicitos."""
    seed = load_seed(seed_path)

    def merged_offers(conn, game_id, offers):
        out = []
        for offer in offers:
            latest = latest_check(conn, game_id, offer["store"])
            good = last_good(conn, game_id, offer["store"])
            merged = {"store": offer["store"], "url": offer["url"],
                      "primary_url": offer.get("primary_url"),
                      "opens_on": offer.get("opens_on")}
            if good is None:
                merged.update(status="unchecked", checked_at=None,
                              primary=None, secondary=None, rental=None)
            else:
                merged.update(
                    status="ok" if latest and latest["status"] == "ok" else "error",
                    checked_at=good["checked_at"],
                    primary={"pix": good["primary_pix"], "list": good["primary_list"]},
                    secondary={"pix": good["secondary_pix"]} if good["secondary_pix"] else None,
                    rental=({"pix": good["rental_pix"], "days": good["rental_days"]}
                            if good["rental_pix"] else None),
                    available=(None if good["available"] is None
                               else bool(good["available"])))
                if good["primary_url"]:
                    merged["primary_url"] = good["primary_url"]
                if good["opens_on"]:
                    merged["opens_on"] = good["opens_on"]
                if merged["status"] == "error" and latest:
                    merged["error"] = latest["error"]
                    merged["last_attempt_at"] = latest["checked_at"]
            out.append(merged)
        return out

    games = []
    releases = []
    with _lock, connect(db_path) as conn:
        for game in seed["games"]:
            games.append({**{k: game.get(k) for k in
                             ("id", "title", "platform", "genre", "cover_url", "kind",
                              "baseGameId", "baseTitle", "coop", "couple", "hltbHours", "metacritic")},
                          "offers": merged_offers(conn, game["id"], game["offers"])})
        for rel in seed.get("releases", []):
            releases.append({
                **{k: rel.get(k) for k in
                   ("id", "title", "platforms", "release_date", "date_label",
                    "source", "note", "cover_url")},
                "offers": merged_offers(conn, "rel-" + rel["id"], rel["offers"])})
        coupons = [dict(r) for r in conn.execute(
            "SELECT store, code, description, valid_until, checked_at FROM coupons"
            " ORDER BY store, code")]
    store_names = {s["id"]: s["name"] for s in seed.get("stores", [])}
    for c in coupons:
        c["store_name"] = store_names.get(c["store"], c["store"])
    return {"checked_at": now_iso(), "stores": seed.get("stores", []),
            "coupons": coupons, "games": games, "releases": releases}


def alerts(db_path=None, limit=100):
    with _lock, connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?",
                            (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["details"] = json.loads(d["details"]) if d["details"] else None
        out.append(d)
    return out


def history(game_id, db_path=None, limit=200):
    with _lock, connect(db_path) as conn:
        rows = conn.execute(
            "SELECT game_id, store, url, checked_at, status, primary_pix,"
            " primary_list, secondary_pix, rental_pix, rental_days, error"
            " FROM checks WHERE game_id=? ORDER BY id DESC LIMIT ?",
            (game_id, limit)).fetchall()
    return [dict(r) for r in rows]


def lowest(db_path=None):
    """Menor primária já vista por jogo e se o preço atual é esse menor
    (novo menor preço) — só com histórico real de conferências ok.
    Exige pelo menos 2 conferências em momentos distintos para o selo,
    para a primeira leitura não virar "novo menor" sozinha."""
    with _lock, connect(db_path) as conn:
        rows = conn.execute(
            "SELECT game_id, MIN(primary_pix) AS lowest_pix,"
            " COUNT(DISTINCT checked_at) AS checks"
            " FROM checks WHERE status='ok' AND primary_pix IS NOT NULL"
            " GROUP BY game_id").fetchall()
        out = {}
        for r in rows:
            cur = conn.execute(
                "SELECT MIN(primary_pix) AS pix FROM checks WHERE game_id=?"
                " AND status='ok' AND checked_at=("
                "  SELECT MAX(checked_at) FROM checks WHERE game_id=? AND status='ok')",
                (r["game_id"], r["game_id"])).fetchone()
            current = cur["pix"] if cur else None
            out[r["game_id"]] = {
                "lowest_pix": r["lowest_pix"],
                "current_pix": current,
                "checks": r["checks"],
                "is_new_low": bool(current is not None and r["checks"] >= 2
                                   and current <= r["lowest_pix"] + 0.001),
            }
    return out


def coupons(db_path=None):
    with _lock, connect(db_path) as conn:
        _import_manual_coupons(conn)
        conn.commit()
        rows = conn.execute(
            "SELECT store, code, description, valid_until, checked_at, source"
            " FROM coupons ORDER BY store, code").fetchall()
    return [dict(r) for r in rows]


def set_target(game_id, target_pix, db_path=None):
    with _lock, connect(db_path) as conn:
        conn.execute(
            "INSERT INTO targets (game_id, target_pix, created_at) VALUES (?,?,?)"
            " ON CONFLICT(game_id) DO UPDATE SET target_pix=excluded.target_pix,"
            " last_hit_price=NULL, last_hit_at=NULL",
            (game_id, float(target_pix), now_iso()))
        conn.commit()
    return {"game_id": game_id, "target_pix": float(target_pix)}


def targets(db_path=None):
    with _lock, connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM targets ORDER BY game_id").fetchall()
    return [dict(r) for r in rows]
