"""Coherent offline inputs for candidate dossier tests."""

from build_candidate_reference import load_sources
from fetch_claims_under_scrutiny import build_public_bundle, validate_public_bundle


def dossier_test_sources(root):
    """Model the completed claims refresh in an offline dossier test."""
    sources = load_sources(root)
    claims = sources["claims_under_scrutiny"]
    # Preserve validated review evidence while simulating the new query roster.
    validate_public_bundle(claims, candidacy_payload=None)
    sources["claims_under_scrutiny"] = build_public_bundle(
        sources["candidate_candidacy_status"], claims["reviews"],
        claims["archive_window_days"], claims["generated_at"],
    )
    return sources
