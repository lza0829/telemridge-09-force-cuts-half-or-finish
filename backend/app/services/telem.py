from __future__ import annotations
import hashlib
import json
import sqlite3
from app.services.common import now

MODE_INTERRUPT = "急抛打断"
MODE_SETTLE_FIRST = "半缓先完成"
HALF_MODES = (MODE_INTERRUPT, MODE_SETTLE_FIRST)


class DropNotConfirmed(Exception):
    """The force drop could not be confirmed; the transaction must roll back."""


def get_policy(conn: sqlite3.Connection) -> sqlite3.Row:
    return conn.execute("SELECT * FROM policy WHERE id=1").fetchone()


def canonical_mode(value: str | None) -> str:
    return MODE_INTERRUPT if (value or "").strip() == MODE_INTERRUPT else MODE_SETTLE_FIRST


def active_depth(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM buffer_rows WHERE status IN ('在缓','待补')"
    ).fetchone()
    return int(row["c"] or 0)


def device_depth(conn: sqlite3.Connection, device_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM buffer_rows WHERE device_id=? AND status IN ('在缓','待补')",
        (device_id,),
    ).fetchone()
    return int(row["c"] or 0)


def next_seq(conn: sqlite3.Connection, device_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(seq),0) AS m FROM buffer_rows WHERE device_id=?",
        (device_id,),
    ).fetchone()
    return int(row["m"] or 0) + 1


def add_event(conn: sqlite3.Connection, device_id: int | None, kind: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
        (device_id, kind, detail, now()),
    )


def refresh_verify(conn: sqlite3.Connection) -> None:
    pol = get_policy(conn)
    depth = active_depth(conn)
    online = conn.execute("SELECT COUNT(*) AS c FROM devices WHERE online='是'").fetchone()["c"]
    pending = conn.execute("SELECT COALESCE(SUM(pending),0) AS c FROM disconnects").fetchone()["c"]
    acked = conn.execute("SELECT COUNT(*) AS c FROM acks").fetchone()["c"]
    proj = (
        f"深度={depth}/{pol['buffer_cap']};软={pol['soft_water']};硬={pol['hard_water']};"
        f"背压={pol['backpressure']};稀样每{pol['downsample_n']}条;"
        f"同拍收口听法={pol['half_close_beat']};"
        f"在线端={online};断线积压={pending};回执数={acked}"
    )
    conn.execute("DELETE FROM verify_proj")
    conn.execute(
        "INSERT INTO verify_proj(kind, projection, at) VALUES (?,?,?)",
        ("综合", proj, now()),
    )


def should_downsample(conn: sqlite3.Connection, device_id: int, seq: int) -> bool:
    pol = get_policy(conn)
    n = max(1, int(pol["downsample_n"]))
    if pol["backpressure"] != "降采样":
        return False
    return seq % n != 1


def admit_sample(
    conn: sqlite3.Connection, device_id: int, payload: str, half_id: int | None = None
) -> dict:
    """Unchanged admission semantics; bound half admissions carry half_id."""
    pol = get_policy(conn)
    if pol["frozen"] == "是":
        return {"ok": False, "reason": "策略冻结", "status": "拒收"}
    depth = active_depth(conn)
    seq = next_seq(conn, device_id)
    disc = conn.execute(
        "SELECT since FROM disconnects WHERE device_id=?", (device_id,)
    ).fetchone()
    offline = disc and disc["since"]

    if depth >= int(pol["hard_water"]):
        mode = pol["backpressure"]
        if mode == "丢弃":
            add_event(conn, device_id, "背压丢弃", f"seq={seq}|depth={depth}")
            refresh_verify(conn)
            return {"ok": False, "reason": "硬水位丢弃", "status": "丢弃", "seq": seq}
        if mode == "降采样" and should_downsample(conn, device_id, seq):
            add_event(conn, device_id, "稀样跳过", f"seq={seq}")
            refresh_verify(conn)
            return {"ok": False, "reason": "稀样跳过", "status": "稀样", "seq": seq}
        if mode == "拒收":
            add_event(conn, device_id, "背压拒收", f"seq={seq}|depth={depth}")
            refresh_verify(conn)
            return {"ok": False, "reason": "硬水位拒收", "status": "拒收", "seq": seq}

    status = "待补" if offline else "在缓"
    conn.execute(
        "INSERT INTO buffer_rows(device_id, seq, payload, status, at, half_id) VALUES (?,?,?,?,?,?)",
        (device_id, seq, payload, status, now(), half_id),
    )
    if offline:
        conn.execute(
            "UPDATE disconnects SET pending=pending+1 WHERE device_id=?",
            (device_id,),
        )
    add_event(conn, device_id, "入缓", f"seq={seq}|{status}|half={half_id}")
    refresh_verify(conn)
    return {
        "ok": True,
        "reason": "已入缓",
        "status": status,
        "seq": seq,
        "depth": active_depth(conn),
        "half_id": half_id,
    }


def half_detail(conn: sqlite3.Connection, half_id: int) -> dict:
    h = conn.execute("SELECT * FROM half_ingest WHERE id=?", (half_id,)).fetchone()
    if not h:
        return {}
    d = dict(h)
    if h["buffer_seq"] is not None:
        row = conn.execute(
            "SELECT * FROM buffer_rows WHERE device_id=? AND seq=?",
            (h["device_id"], h["buffer_seq"]),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM buffer_rows WHERE half_id=? ORDER BY id DESC LIMIT 1", (half_id,)
        ).fetchone()
    d["buffer_row_status"] = row["status"] if row else None
    if d["buffer_seq"] is None and row is not None:
        d["buffer_seq"] = row["seq"]
    d["in_buffer"] = bool(row and row["status"] in ("在缓", "待补"))
    d["device_name"] = conn.execute(
        "SELECT name FROM devices WHERE id=?", (h["device_id"],)
    ).fetchone()["name"]
    if d.get("depth_after") is not None and d.get("depth_before") is not None:
        d["depth_delta"] = int(d["depth_after"]) - int(d["depth_before"])
    else:
        d["depth_delta"] = None
    return d


def half_rows(conn: sqlite3.Connection, device_id: int | None = None) -> list[dict]:
    if device_id is None:
        heads = conn.execute("SELECT id FROM half_ingest ORDER BY id DESC LIMIT 40").fetchall()
    else:
        heads = conn.execute(
            "SELECT id FROM half_ingest WHERE device_id=? ORDER BY id DESC LIMIT 40",
            (device_id,),
        ).fetchall()
    return [half_detail(conn, int(r["id"])) for r in heads]


def settle_half(conn: sqlite3.Connection, half_id: int, commit: bool) -> dict:
    row = conn.execute("SELECT * FROM half_ingest WHERE id=?", (half_id,)).fetchone()
    if not row:
        return {"http": 404, "detail": "无半缓"}
    if row["arbitration"] == MODE_INTERRUPT:
        if row["status"] == "进行中":
            conn.execute("UPDATE half_ingest SET status='已退回' WHERE id=?", (half_id,))
            add_event(conn, int(row["device_id"]), "半缓退回", f"id={half_id}|急抛打断")
        refresh_verify(conn)
        return {
            "http": 409,
            "detail": "已被急抛打断，本笔退回",
            "half": half_detail(conn, half_id),
        }
    if row["status"] != "进行中":
        return {"http": 400, "detail": "非进行中", "half": half_detail(conn, half_id)}
    if not commit:
        conn.execute("UPDATE half_ingest SET status='已回退' WHERE id=?", (half_id,))
        add_event(conn, int(row["device_id"]), "半缓回退", f"id={half_id}")
        refresh_verify(conn)
        return {"ok": True, "admit": None, "half": half_detail(conn, half_id)}
    dev_id = int(row["device_id"])
    depth_before_settle = device_depth(conn, dev_id)
    result = admit_sample(conn, dev_id, row["payload"], half_id=half_id)
    if result.get("ok"):
        conn.execute(
            "UPDATE half_ingest SET status='已收口', buffer_seq=?, depth_before=?, depth_after=? "
            "WHERE id=?",
            (result.get("seq"), depth_before_settle, device_depth(conn, dev_id), half_id),
        )
        add_event(conn, int(row["device_id"]), "半缓收口", f"id={half_id}|seq={result.get('seq')}")
    else:
        conn.execute("UPDATE half_ingest SET status='收口失败' WHERE id=?", (half_id,))
        add_event(conn, int(row["device_id"]), "半缓收口失败", f"id={half_id}|{result.get('reason')}")
    refresh_verify(conn)
    return {"ok": True, "admit": result, "half": half_detail(conn, half_id)}


def _half_buffer_row(conn: sqlite3.Connection, half: sqlite3.Row) -> sqlite3.Row | None:
    if half["buffer_seq"] is not None:
        return conn.execute(
            "SELECT * FROM buffer_rows WHERE device_id=? AND seq=? AND half_id=? "
            "AND status IN ('在缓','待补')",
            (half["device_id"], half["buffer_seq"], half["id"]),
        ).fetchone()
    return conn.execute(
        "SELECT * FROM buffer_rows WHERE half_id=? AND status IN ('在缓','待补') "
        "ORDER BY id DESC LIMIT 1",
        (half["id"],),
    ).fetchone()


def _same_beat_halves(conn: sqlite3.Connection, device_id: int) -> list[sqlite3.Row]:
    """Halves of this beat not yet adjudicated by any force drop: still in progress,
    or already settled but still sitting in the buffer."""
    rows = conn.execute(
        "SELECT * FROM half_ingest WHERE device_id=? AND arbitration IS NULL "
        "AND status IN ('进行中','已收口') ORDER BY id",
        (device_id,),
    ).fetchall()
    return [h for h in rows if h["status"] == "进行中" or _half_buffer_row(conn, h)]


def _settle_first_row_ids(conn: sqlite3.Connection, device_id: int) -> set[int]:
    """Rows already adjudicated 半缓先完成 and still in the buffer are never cleared."""
    rows = conn.execute(
        """
        SELECT b.id FROM buffer_rows b
        JOIN half_ingest h ON h.id=b.half_id
        WHERE b.device_id=? AND b.status IN ('在缓','待补')
          AND h.arbitration=? AND h.status='已收口'
        """,
        (device_id, MODE_SETTLE_FIRST),
    ).fetchall()
    return {int(r["id"]) for r in rows}


def _plan(conn: sqlite3.Connection, device_id: int) -> dict:
    pol = get_policy(conn)
    mode = canonical_mode(pol["half_close_beat"])
    halves = _same_beat_halves(conn, device_id)
    # A row whose half is already 已收口 must never be cleared by any drop: clearing
    # it would leave an 已收口 half with no buffer row — the forbidden mis-account.
    protected: set[int] = _settle_first_row_ids(conn, device_id)
    roles = []
    for h in halves:
        row = _half_buffer_row(conn, h)
        if mode == MODE_SETTLE_FIRST and row:
            protected.add(int(row["id"]))
        roles.append(
            {
                "half_id": int(h["id"]),
                "status": h["status"],
                "payload": h["payload"],
                "role": "打断" if mode == MODE_INTERRUPT else "保护",
                "buffer_row_id": int(row["id"]) if row else None,
                "buffer_seq": int(row["seq"]) if row else h["buffer_seq"],
            }
        )
    candidates = conn.execute(
        "SELECT * FROM buffer_rows WHERE device_id=? AND status IN ('在缓','待补') ORDER BY id",
        (device_id,),
    ).fetchall()
    # Under interrupt, a row left over from an interrupted half falls through to
    # `clearable` (it is never protected) and is cleared with the rest of the beat.
    clearable = [r for r in candidates if int(r["id"]) not in protected]
    # The press confirms against the listening rule it previewed under.  Everything
    # else (which rows exist, which halves are live) is arbitrated fresh under the
    # transaction lock, so a settle arriving mid-press never spoils the beat.
    token = hashlib.sha256(
        json.dumps({"device_id": device_id, "mode": mode}, sort_keys=True).encode("utf-8")
    ).hexdigest()[:24]
    return {
        "mode": mode,
        "token": token,
        "halves": roles,
        "clearable": [
            {"id": int(r["id"]), "seq": int(r["seq"]), "half_id": r["half_id"]}
            for r in clearable
        ],
        "protected_ids": sorted(protected),
    }


def force_drop_preview(conn: sqlite3.Connection, device_id: int) -> dict:
    if not conn.execute("SELECT 1 FROM devices WHERE id=?", (device_id,)).fetchone():
        raise LookupError("无此端")
    plan = _plan(conn, device_id)
    return {
        "ok": True,
        "device_id": device_id,
        "mode": plan["mode"],
        "token": plan["token"],
        "depth_before": active_depth(conn),
        "device_depth_before": device_depth(conn, device_id),
        "expected_dropped": len(plan["clearable"]),
        "clearable": plan["clearable"],
        "halves": plan["halves"],
        "touched_half": "是" if plan["halves"] else "否",
    }


def force_drop(conn: sqlite3.Connection, device_id: int, token: str | None = None) -> dict:
    """Same-beat force drop for one device, adjudicated by 同拍收口听法.

    Runs inside the caller's transaction.  If confirmation fails the caller rolls
    back, so buffer rows and half states return to the pre-press state together.
    """
    if not conn.execute("SELECT 1 FROM devices WHERE id=?", (device_id,)).fetchone():
        raise LookupError("无此端")

    plan = _plan(conn, device_id)
    if token is not None and token != plan["token"]:
        raise DropNotConfirmed("急抛未确认：同拍计划已变化，缓冲与半缓已回退")

    mode = plan["mode"]
    depth_before = active_depth(conn)
    device_depth_before = device_depth(conn, device_id)
    protected_ids = set(plan["protected_ids"])
    same_beat = _same_beat_halves(conn, device_id)
    interrupted: list[int] = []
    protected: list[int] = []

    for h in same_beat:
        hid = int(h["id"])
        if mode == MODE_INTERRUPT:
            conn.execute(
                "UPDATE half_ingest SET status='已退回', arbitration=?, beat_mode=?, "
                "depth_before=?, drop_id=NULL WHERE id=?",
                (mode, mode, device_depth_before, hid),
            )
            interrupted.append(hid)
        else:
            conn.execute(
                "UPDATE half_ingest SET arbitration=?, beat_mode=?, depth_before=? WHERE id=?",
                (mode, mode, device_depth_before, hid),
            )
            protected.append(hid)

    cleared = []
    for r in conn.execute(
        "SELECT * FROM buffer_rows WHERE device_id=? AND status IN ('在缓','待补') ORDER BY id",
        (device_id,),
    ).fetchall():
        if int(r["id"]) in protected_ids:
            continue
        conn.execute("UPDATE buffer_rows SET status='丢弃' WHERE id=?", (r["id"],))
        cleared.append(
            {"device_id": int(r["device_id"]), "seq": int(r["seq"]), "half_id": r["half_id"]}
        )

    pending = conn.execute(
        "SELECT COUNT(*) AS c FROM buffer_rows WHERE device_id=? AND status='待补'",
        (device_id,),
    ).fetchone()["c"]
    conn.execute("UPDATE disconnects SET pending=? WHERE device_id=?", (int(pending), device_id))

    depth_after = active_depth(conn)
    device_depth_after = device_depth(conn, device_id)

    for hid in interrupted + protected:
        conn.execute(
            "UPDATE half_ingest SET depth_after=? WHERE id=?", (device_depth_after, hid)
        )

    halfs_after = []
    cleared_by_half: dict[int, list[int]] = {}
    for c in cleared:
        if c["half_id"] is not None:
            cleared_by_half.setdefault(int(c["half_id"]), []).append(c["seq"])
    for h in same_beat:
        hid = int(h["id"])
        st = conn.execute("SELECT status FROM half_ingest WHERE id=?", (hid,)).fetchone()["status"]
        row = conn.execute(
            "SELECT status FROM buffer_rows WHERE half_id=? ORDER BY id DESC LIMIT 1", (hid,)
        ).fetchone()
        halfs_after.append(
            {
                "half_id": hid,
                "status_after": st,
                "role": "打断" if mode == MODE_INTERRUPT else "保护",
                "buffer_row_status": row["status"] if row else None,
                "in_buffer": bool(row and row["status"] in ("在缓", "待补")),
                # Did this very press clear the half's own buffer row?
                "cleared": "是" if cleared_by_half.get(hid) else "否",
                "cleared_seqs": cleared_by_half.get(hid, []),
                "depth_before": device_depth_before,
                "depth_after": device_depth_after,
            }
        )

    touched_half = "是" if same_beat else "否"

    record = {
        "device_id": device_id,
        "mode": mode,
        "depth_before": depth_before,
        "depth_after": depth_after,
        "depth_delta": depth_after - depth_before,
        "device_depth_before": device_depth_before,
        "device_depth_after": device_depth_after,
        "device_depth_delta": device_depth_after - device_depth_before,
        "dropped": len(cleared),
        "cleared_seqs": cleared,
        "halfs_interrupted": interrupted,
        "halfs_protected": protected,
        "halfs": halfs_after,
        "touched_half": touched_half,
        "confirmed": True,
        "at": now(),
    }

    cur = conn.execute(
        """
        INSERT INTO drop_log(device_id, mode, depth_before, depth_after,
          device_depth_before, device_depth_after, dropped, cleared_seqs,
          halfs_interrupted, halfs_protected, halfs_after, touched_half, at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            device_id,
            mode,
            depth_before,
            depth_after,
            device_depth_before,
            device_depth_after,
            len(cleared),
            json.dumps(cleared, ensure_ascii=False),
            json.dumps(interrupted, ensure_ascii=False),
            json.dumps(protected, ensure_ascii=False),
            json.dumps(halfs_after, ensure_ascii=False),
            touched_half,
            record["at"],
        ),
    )
    record["drop_id"] = cur.lastrowid
    for hid in interrupted + protected:
        conn.execute("UPDATE half_ingest SET drop_id=? WHERE id=?", (record["drop_id"], hid))

    add_event(
        conn,
        device_id,
        "急抛",
        "mode={}|dropped={}|depth={}->{}|cleared={}|interrupted={}|protected={}|touched_half={}".format(
            mode,
            len(cleared),
            depth_before,
            depth_after,
            [c["seq"] for c in cleared],
            interrupted,
            protected,
            touched_half,
        ),
    )
    refresh_verify(conn)

    # Post-check: the report must match the tables.
    for hid in interrupted:
        st = conn.execute("SELECT status FROM half_ingest WHERE id=?", (hid,)).fetchone()["status"]
        if st not in ("已退回", "收口失败"):
            raise DropNotConfirmed("打断侧最终态未落地，已回退")
        if conn.execute(
            "SELECT 1 FROM buffer_rows WHERE half_id=? AND status IN ('在缓','待补')", (hid,)
        ).fetchone():
            raise DropNotConfirmed("打断侧本笔仍在缓，已回退")
    for rid in protected_ids:
        if not conn.execute(
            "SELECT 1 FROM buffer_rows WHERE id=? AND status IN ('在缓','待补')", (rid,)
        ).fetchone():
            raise DropNotConfirmed("先完成侧本笔被清掉，已回退")
    if active_depth(conn) != depth_after:
        raise DropNotConfirmed("清空未确认：复读深度不一致，已回退")

    record["ok"] = True
    return record


def drop_records(conn: sqlite3.Connection, device_id: int | None = None) -> list[dict]:
    if device_id is None:
        rows = conn.execute("SELECT * FROM drop_log ORDER BY id DESC LIMIT 40").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM drop_log WHERE device_id=? ORDER BY id DESC LIMIT 40",
            (device_id,),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for key in ("cleared_seqs", "halfs_interrupted", "halfs_protected", "halfs_after"):
            try:
                d[key] = json.loads(d[key])
            except (TypeError, ValueError):
                d[key] = []
        d["depth_delta"] = int(d["depth_after"]) - int(d["depth_before"])
        d["device_depth_delta"] = int(d["device_depth_after"]) - int(d["device_depth_before"])
        out.append(d)
    return out
