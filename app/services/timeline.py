"""Golden-record timeline: lineage detail a steward can audit.

A golden record only stores lineage as a list of ingestion IDs
plus ``field_sources``. This module joins that back to the staging
records (already fetched by the caller) and derives a readable
history: sources in contribution order with the fields each one
currently supplies, and chronological events from the timestamps
the system actually stores (ingestion received/reviewed, golden
created/last updated). Nothing is invented -- a lineage ID whose
staging record is gone is reported as ``found=False`` rather than
dropped, and there is no per-promotion event beyond
created/updated because promotions are not individually timestamped.
"""


def build_timeline(golden_record, ingestions) -> dict:
    """Assemble the timeline payload for one golden record.

    ``ingestions`` are the staging rows found for
    ``golden_record.source_ingestion_ids`` (any order; lineage
    order wins). Returns a dict matching
    ``GoldenTimelineResponse``.
    """
    lineage_ids = list(golden_record.source_ingestion_ids or [])
    by_id = {ingestion.id: ingestion for ingestion in ingestions}
    field_sources = golden_record.field_sources or {}

    supplied: dict[int, list[str]] = {}
    for field, ingestion_id in field_sources.items():
        supplied.setdefault(ingestion_id, []).append(field)
    for fields in supplied.values():
        fields.sort()

    sources = []
    events = []
    missing = 0
    for position, ingestion_id in enumerate(lineage_ids, start=1):
        ingestion = by_id.get(ingestion_id)
        if ingestion is None:
            missing += 1
            sources.append(
                {
                    "ingestion_id": ingestion_id,
                    "position": position,
                    "found": False,
                    "supplied_fields": supplied.get(ingestion_id, []),
                }
            )
            continue
        sources.append(
            {
                "ingestion_id": ingestion_id,
                "position": position,
                "found": True,
                "source_system": ingestion.source_system,
                "source_record_id": ingestion.source_record_id,
                "processing_status": ingestion.processing_status,
                "quality_status": ingestion.quality_status,
                "supplied_fields": supplied.get(ingestion_id, []),
                "reviewed_by": ingestion.reviewed_by,
                "review_note": ingestion.review_note,
                "received_at": ingestion.received_at,
                "reviewed_at": ingestion.reviewed_at,
            }
        )
        if ingestion.received_at is not None:
            events.append(
                {
                    "event_type": "ingestion_received",
                    "occurred_at": ingestion.received_at,
                    "ingestion_id": ingestion_id,
                    "actor": ingestion.source_system,
                    "detail": (
                        f"Received from {ingestion.source_system} "
                        f"as {ingestion.source_record_id}"
                    ),
                }
            )
        if ingestion.reviewed_at is not None:
            events.append(
                {
                    "event_type": "ingestion_reviewed",
                    "occurred_at": ingestion.reviewed_at,
                    "ingestion_id": ingestion_id,
                    "actor": ingestion.reviewed_by,
                    "detail": (
                        f"Reviewed by {ingestion.reviewed_by or 'a steward'}: "
                        f"{ingestion.processing_status}"
                    ),
                }
            )

    events.append(
        {
            "event_type": "golden_created",
            "occurred_at": golden_record.created_at,
            "ingestion_id": lineage_ids[0] if lineage_ids else None,
            "actor": golden_record.promoted_by,
            "detail": f"Golden record created ({golden_record.golden_key})",
        }
    )
    if golden_record.updated_at > golden_record.created_at:
        events.append(
            {
                "event_type": "golden_updated",
                "occurred_at": golden_record.updated_at,
                "ingestion_id": lineage_ids[-1] if lineage_ids else None,
                "actor": golden_record.promoted_by,
                "detail": (
                    f"Golden record last updated "
                    f"(version {golden_record.version})"
                ),
            }
        )
    # Chronological, with a stable tie-break so equal timestamps
    # always render in the same order.
    events.sort(key=lambda e: (e["occurred_at"], e["event_type"], e["ingestion_id"] or 0))

    return {
        "golden_record": golden_record,
        "sources": sources,
        "events": events,
        "source_count": len(lineage_ids),
        "missing_source_count": missing,
    }
