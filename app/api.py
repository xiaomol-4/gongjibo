"""HTTP 接口层。

按业务域分组：患者 / 四诊 / 处方 / 药与方 / 知识库 / AI 助手 / 舌象。
路径统一前缀 /api，前端为同源静态页，无需处理跨域。
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from app import db, llm
from app.domain.interactions import check_prescription
from app.schemas import (
    AdviceIn, AdviceOut, EncounterIn, PatientIn,
    PrescriptionCheckIn, PrescriptionIn,
)

router = APIRouter(prefix="/api")

UPLOAD_DIR = Path(__file__).resolve().parent.parent / "data" / "uploads"


def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def _require_patient(conn, pid: int) -> dict:
    row = conn.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
    if not row:
        raise HTTPException(404, "患者不存在")
    return dict(row)


def _require_encounter(conn, eid: int) -> dict:
    row = conn.execute("SELECT * FROM encounters WHERE id=?", (eid,)).fetchone()
    if not row:
        raise HTTPException(404, "就诊记录不存在")
    return dict(row)


# ------------------------------------------------------------------ 健康检查
@router.get("/health")
def health():
    with db.get_conn() as conn:
        counts = {
            t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("patients", "encounters", "prescriptions", "herbs", "formulas", "knowledge")
        }
    llm_ready = bool(__import__("os").getenv("LLM_API_KEY"))
    return {"ok": True, "counts": counts, "llm_configured": llm_ready,
            "disclaimer": llm.DISCLAIMER}


# ------------------------------------------------------------------ 患者
@router.get("/patients")
def list_patients(q: str = Query("", max_length=40)):
    with db.get_conn() as conn:
        if q:
            cur = conn.execute(
                "SELECT * FROM patients WHERE name LIKE ? OR phone LIKE ? ORDER BY id DESC LIMIT 200",
                (f"%{q}%", f"%{q}%"))
        else:
            cur = conn.execute("SELECT * FROM patients ORDER BY id DESC LIMIT 200")
        return _rows(cur)


@router.post("/patients", status_code=201)
def create_patient(p: PatientIn):
    with db.get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO patients(name,gender,birth_date,phone,note,created_at) VALUES (?,?,?,?,?,?)",
            (p.name, p.gender, p.birth_date, p.phone, p.note, db.now_iso()))
        return _require_patient(conn, cur.lastrowid)


@router.get("/patients/{pid}")
def get_patient(pid: int):
    with db.get_conn() as conn:
        patient = _require_patient(conn, pid)
        patient["encounters"] = _rows(conn.execute(
            "SELECT * FROM encounters WHERE patient_id=? ORDER BY visit_at DESC", (pid,)))
    return patient


# ------------------------------------------------------------------ 就诊 / 四诊
@router.post("/patients/{pid}/encounters", status_code=201)
def create_encounter(pid: int, e: EncounterIn):
    with db.get_conn() as conn:
        _require_patient(conn, pid)
        cur = conn.execute(
            "INSERT INTO encounters(patient_id,visit_at,chief,four_dx,syndrome,principle,note,created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (pid, e.visit_at or db.now_iso(), e.chief,
             json.dumps(e.four_dx.model_dump(), ensure_ascii=False),
             e.syndrome, e.principle, e.note, db.now_iso()))
        row = _require_encounter(conn, cur.lastrowid)
    row["four_dx"] = json.loads(row["four_dx"])
    return row


@router.get("/patients/{pid}/encounters")
def list_encounters(pid: int):
    with db.get_conn() as conn:
        _require_patient(conn, pid)
        rows = _rows(conn.execute(
            "SELECT * FROM encounters WHERE patient_id=? ORDER BY visit_at DESC", (pid,)))
    for r in rows:
        r["four_dx"] = json.loads(r["four_dx"])
    return rows


@router.get("/encounters")
def list_all_encounters(limit: int = Query(30, ge=1, le=200)):
    """近期就诊（跨患者），供开方页快速选择。"""
    with db.get_conn() as conn:
        rows = _rows(conn.execute(
            "SELECT e.*, p.name AS patient_name FROM encounters e"
            " JOIN patients p ON p.id = e.patient_id"
            " ORDER BY e.visit_at DESC LIMIT ?", (limit,)))
    for r in rows:
        r["four_dx"] = json.loads(r["four_dx"])
    return rows


@router.get("/encounters/{eid}")
def get_encounter(eid: int):
    with db.get_conn() as conn:
        row = _require_encounter(conn, eid)
        row["four_dx"] = json.loads(row["four_dx"])
        rx = _rows(conn.execute(
            "SELECT * FROM prescriptions WHERE encounter_id=? ORDER BY id DESC", (eid,)))
        for r in rx:
            r["herbs"] = json.loads(r["herbs"])
            r["warnings"] = json.loads(r["warnings"])
        row["prescriptions"] = rx
        row["tongue_images"] = _rows(conn.execute(
            "SELECT * FROM tongue_images WHERE encounter_id=? ORDER BY id DESC", (eid,)))
    return row


# ------------------------------------------------------------------ 处方
@router.post("/prescriptions/check")
def check_rx(p: PrescriptionCheckIn):
    """只做配伍校验，不落库。前端可在开方过程中实时调用。"""
    warnings = check_prescription([h.name for h in p.herbs], p.pregnant)
    return {
        "warnings": warnings,
        "blocked": any(w["level"] == "block" for w in warnings),
        "count": len(warnings),
    }


@router.post("/prescriptions", status_code=201)
def create_rx(p: PrescriptionIn):
    names = [h.name for h in p.herbs]
    warnings = check_prescription(names, p.pregnant)
    blocked = any(w["level"] == "block" for w in warnings)

    if blocked and not p.acknowledge_warnings:
        raise HTTPException(409, detail={
            "error": "处方存在配伍禁忌，已被拦截",
            "warnings": warnings,
            "hint": "请修改处方；若确属特殊用法，需以 acknowledge_warnings=true 并留痕后提交。",
        })

    with db.get_conn() as conn:
        _require_encounter(conn, p.encounter_id)
        cur = conn.execute(
            "INSERT INTO prescriptions(encounter_id,formula_name,herbs,dose_note,warnings,"
            "acknowledged,created_at) VALUES (?,?,?,?,?,?,?)",
            (p.encounter_id, p.formula_name,
             json.dumps([h.model_dump() for h in p.herbs], ensure_ascii=False),
             p.dose_note,
             json.dumps(warnings, ensure_ascii=False),
             1 if p.acknowledge_warnings else 0,
             db.now_iso()))
        rid = cur.lastrowid
    return {"id": rid, "warnings": warnings, "blocked": blocked, "saved": True}


# ------------------------------------------------------------------ 中药 / 方剂
@router.get("/herbs")
def list_herbs(q: str = Query("", max_length=40)):
    with db.get_conn() as conn:
        if q:
            cur = conn.execute("SELECT * FROM herbs WHERE name LIKE ? OR effect LIKE ? LIMIT 100",
                               (f"%{q}%", f"%{q}%"))
        else:
            cur = conn.execute("SELECT * FROM herbs ORDER BY id LIMIT 100")
        return _rows(cur)


@router.get("/formulas")
def list_formulas(q: str = Query("", max_length=40)):
    with db.get_conn() as conn:
        if q:
            cur = conn.execute(
                "SELECT * FROM formulas WHERE name LIKE ? OR indication LIKE ? LIMIT 100",
                (f"%{q}%", f"%{q}%"))
        else:
            cur = conn.execute("SELECT * FROM formulas ORDER BY id LIMIT 100")
        rows = _rows(cur)
    for r in rows:
        r["composition"] = json.loads(r["composition"])
    return rows


# ------------------------------------------------------------------ 知识库
@router.get("/knowledge")
def search_knowledge(q: str = Query("", max_length=60), category: str = Query("", max_length=20)):
    with db.get_conn() as conn:
        sql = "SELECT * FROM knowledge WHERE 1=1"
        args: list = []
        if q:
            sql += " AND (title LIKE ? OR content LIKE ? OR source LIKE ?)"
            args += [f"%{q}%"] * 3
        if category:
            sql += " AND category=?"
            args.append(category)
        rows = _rows(conn.execute(sql + " LIMIT 100", args))
    return {"count": len(rows), "items": rows}


# ------------------------------------------------------------------ AI 助手
@router.post("/assistant/advice", response_model=AdviceOut)
async def advice(payload: AdviceIn):
    result = await llm.llm_advice(payload.model_dump())
    return AdviceOut(**result)


# ------------------------------------------------------------------ 舌象
@router.post("/imaging/tongue", status_code=201)
async def upload_tongue(encounter_id: int, file: UploadFile = File(...)):
    """舌象采集。

    当前仅完成存储与基础元信息记录，不做自动判读——
    舌象判读需要专业标注数据训练的模型，未经临床验证的自动结论
    比没有结论更危险。此处返回人工判读引导清单。
    """
    if file.content_type not in ("image/jpeg", "image/png", "image/webp"):
        raise HTTPException(415, "仅支持 JPEG / PNG / WebP 图片")

    with db.get_conn() as conn:
        _require_encounter(conn, encounter_id)

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "tongue.jpg").suffix or ".jpg"
    name = f"{uuid.uuid4().hex}{suffix}"
    dest = UPLOAD_DIR / name
    dest.write_bytes(await file.read())

    features = {
        "status": "pending_manual_review",
        "checklist": [
            "舌色：淡白 / 淡红 / 红 / 绛 / 紫暗",
            "舌体：胖瘦、齿痕、裂纹、芒刺、瘀斑",
            "舌苔：薄厚、白黄、腻腐、剥落、润燥",
            "舌下络脉：粗细、迂曲、色泽",
        ],
        "note": "本系统不做自动舌诊结论，仅提供结构化判读清单，由医师录入结果。",
    }
    with db.get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO tongue_images(encounter_id,filename,features,created_at) VALUES (?,?,?,?)",
            (encounter_id, name, json.dumps(features, ensure_ascii=False), db.now_iso()))
        tid = cur.lastrowid
    return {"id": tid, "filename": name, "url": f"/uploads/{name}", **features}
