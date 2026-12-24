"""Send one job-scout rating batch to Langfuse Cloud (EU), so every rating, the hidden 1-3s included, can be read
and graded there, and the ads can be re-rated with a changed prompt (Langfuse datasets). Standard library only.

Keys come from the vault (`secrets get LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY`), or the environment. Without
them nothing is sent. A failure here never stops job-scout: the caller logs it as a soft error. Traces go as OpenTelemetry
(/api/public/otel/v1/traces): Langfuse Cloud closed its older ingestion API on 2026-11-16.
Raw ratings are kept on the box too (ratings.jsonl, see scout.py), since the
free plan shows only the last 30 days.
"""

import base64
import json
import os
import subprocess
import urllib.request
import uuid
from datetime import UTC, datetime

HOST = os.environ.get("LANGFUSE_HOST", "https://cloud.langfuse.com")
DATASET = "job-ads"


def secret(name):
    if os.environ.get(name):
        return os.environ[name]
    try:
        r = subprocess.run(["secrets", "get", name], capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def keys():
    pk, sk = secret("LANGFUSE_PUBLIC_KEY"), secret("LANGFUSE_SECRET_KEY")
    return (pk, sk) if pk and sk else None


def call(path, body, auth):
    req = urllib.request.Request(  # noqa: S310  (HOST is https, from the code or the environment)
        HOST + path,
        data=json.dumps(body, ensure_ascii=False).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Basic " + auth},
    )
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
        out = json.loads(r.read() or b"{}")
    if isinstance(out, dict) and (out.get("errors") or out.get("partialSuccess", {}).get("rejectedSpans")):
        raise RuntimeError(f"Langfuse refused {len(out['errors'])} event(s): {out['errors'][:2]}")
    return out


def ns(t=None):
    """A time as OpenTelemetry nanoseconds (a string, as OTLP JSON wants)."""
    t = t or datetime.now(UTC)
    if isinstance(t, str):
        t = datetime.fromisoformat(t.replace("Z", "+00:00"))
    return str(int(t.timestamp() * 1e9))


def attrs(**kv):
    """OTLP attributes: strings as they are, numbers as numbers, anything else as JSON text."""
    out = []
    for k, v in kv.items():
        if v is None:
            continue
        key = k.replace("__", ".")
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            val = {"stringValue": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}
        else:
            val = {"intValue": str(v)} if isinstance(v, int) else {"doubleValue": v}
        out.append({"key": key, "value": val})
    return out


def span(trace, parent, name, start, end, **kv):
    return {
        "traceId": trace,
        "spanId": uuid.uuid4().hex[:16],
        "parentSpanId": parent,
        "name": name,
        "kind": 1,
        "startTimeUnixNano": start,
        "endTimeUnixNano": end,
        "attributes": attrs(**kv),
    }


def ad(o):
    return {k: o.get(k, "") for k in ("company", "title", "place", "posted", "track", "source", "url", "details")}


def log_batch(openings, ratings, meta, batch_no):
    """One trace per rating batch, sent as OpenTelemetry (Langfuse Cloud's ingestion since 2026-11-16): the model call
    (prompt, answer, tokens, cost) and one event per opening with its score and why, named "4/5 Company: Title".
    Every opening also joins the job-ads dataset, to re-rate it later with a changed prompt."""
    k = keys()
    if not k:
        return "no Langfuse keys in the vault: nothing sent"
    auth = base64.b64encode(f"{k[0]}:{k[1]}".encode()).decode()
    trace, root = uuid.uuid4().hex, uuid.uuid4().hex[:16]
    start, end = ns(meta.get("start")), ns(meta.get("end"))
    by_id = {r["id"]: r for r in ratings}
    scored = [s for s in (by_id.get(i, {}).get("score") for i in range(len(openings))) if s is not None]
    spans = [
        {
            "traceId": trace,
            "spanId": root,
            "name": "job-scout rating",
            "kind": 1,
            "startTimeUnixNano": start,
            "endTimeUnixNano": end,
            "attributes": attrs(
                langfuse__trace__name="job-scout rating",
                langfuse__trace__tags=["job-scout"],
                langfuse__trace__input={"openings": len(openings), "batch": batch_no},
                langfuse__trace__output={"scores": scored, "picked (4-5)": sum(1 for s in scored if s >= 4)},
            ),
        }
    ]
    usage = meta.get("usage") or {}
    spans.append(
        span(
            trace,
            root,
            "rate openings (claude -p)",
            start,
            end,
            langfuse__observation__type="generation",
            gen_ai__request__model=meta.get("model", ""),
            langfuse__observation__input=meta.get("prompt", ""),
            langfuse__observation__output=meta.get("answer", ""),
            gen_ai__usage__input_tokens=usage.get("input"),
            gen_ai__usage__output_tokens=usage.get("output"),
            langfuse__observation__cost_details={"total": meta["cost"]} if meta.get("cost") else None,
            langfuse__observation__metadata__session=meta.get("session") or None,
        )
    )
    for i, o in enumerate(openings):
        r = by_id.get(i, {})
        score = r.get("score")
        spans.append(
            span(
                trace,
                root,
                f"{score if score is not None else '?'}/5 {o.get('company', '')}: {o.get('title', '')}"[:200],
                end,
                end,
                langfuse__observation__type="event",
                langfuse__observation__input=ad(o),
                langfuse__observation__output={"score": score, "why": r.get("why", ""), "pay": r.get("pay", "")},
                langfuse__observation__level="DEFAULT" if score is not None else "WARNING",
            )
        )
    call(
        "/api/public/otel/v1/traces",
        {
            "resourceSpans": [
                {
                    "resource": {"attributes": attrs(service__name="job-scout")},
                    "scopeSpans": [{"scope": {"name": "job-scout"}, "spans": spans}],
                }
            ]
        },
        auth,
    )
    call(
        "/api/public/v2/datasets",
        {
            "name": DATASET,
            "description": "Job ads job-scout rated, for re-rating with a "
            "changed prompt. expectedOutput = the score at the time.",
        },
        auth,
    )
    for i, o in enumerate(openings):
        r = by_id.get(i, {})
        call(
            "/api/public/dataset-items",
            {
                "datasetName": DATASET,
                "id": o.get("key") or str(uuid.uuid4()),
                "input": ad(o),
                "expectedOutput": {"score": r.get("score"), "why": r.get("why", "")},
                "sourceTraceId": trace,
            },
            auth,
        )
    return ""
