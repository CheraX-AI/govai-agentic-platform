"""Recheck retrieval results without a second model or network call."""

import math

# No numeric default: calibration is pending the new embedding collection.
# Once enabled, the service cutoff is independently checked at this boundary.


def select_evidence(sources, max_distance, embedding_model):
    """Keep published, version-identified evidence within a calibrated distance."""

    if max_distance is None:

        # Compatibility mode preserves existing non-empty retrieval. It does not
        # meet calibrated GA-221 acceptance; enable only after measured review.

        return sources

    accepted = []
    for source in sources:
        distance = source.distance
        if (
            source.publication_status != "published"
            or not source.document_id
            or source.embedding_model != embedding_model
            or distance is None
            or not math.isfinite(distance)
            or not 0 <= distance <= max_distance
            or not source.text.strip()
        ):
            continue

        # Ingestion's content-based document ID identifies the PDF revision.
        # Published is a workflow state, not independent proof of legal truth.

        if source.similarity is not None and (
            not math.isfinite(source.similarity)
            or not math.isclose(source.similarity, 1 - distance, abs_tol=1e-6)
        ):
            continue
        accepted.append(source)
    return accepted
