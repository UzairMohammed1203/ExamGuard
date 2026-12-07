"""
Extension hook for future AI proctoring analysis of webcam snapshots.
In Phases 1-3 this hook is intentionally a no-op so an AI detector
(face count, identity match, gaze check) can be plugged in later without redesign.
"""


def analyze_snapshot(snapshot) -> None:
    """Placeholder hook called right after every Snapshot is saved.

    Future AI versions can inspect snapshot.image, populate snapshot.analysis
    (JSON), and record Violation rows with Violation.details populated.
    """
    # Deliberately left empty in the 80% target build (Section 4.6).
    return None
