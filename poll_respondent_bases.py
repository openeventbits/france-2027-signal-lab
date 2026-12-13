"""Validate the optional population metadata for an expressed intention ballot."""

EXPRESSED_INTENDING_VOTERS = "expressed_intending_voters"


def validate_intending_bases(bases, registered_sample, *, require_ballot=True):
    """An expressed ballot base is nested within the registered and adult samples."""
    fields = {"adults", "registered_voters"}
    if require_ballot:
        fields.add(EXPRESSED_INTENDING_VOTERS)
    if not isinstance(bases, dict) or set(bases) != fields:
        raise ValueError("invalid expressed-intention respondent populations")
    if any(type(count) is not int or count <= 0 for count in bases.values()):
        raise ValueError("respondent population counts must be positive integers")
    registered = bases["registered_voters"]
    if type(registered_sample) is not int or registered != registered_sample or registered > bases["adults"]:
        raise ValueError("registered sample inconsistent with respondent populations")
    if require_ballot and bases[EXPRESSED_INTENDING_VOTERS] > registered:
        raise ValueError("expressed-intention base exceeds the registered sample")
