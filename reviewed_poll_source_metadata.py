"""Reviewed source labels and citations for the December 25 Wikipedia changes."""

from dataclasses import dataclass
from urllib.parse import urlsplit

from poll_migration import FIRST_ROUND, SECOND_ROUND


def attribution_label(label):
    """Normalize typographic variants while keeping all organisation names."""
    return " ".join(label.replace("’", "'").replace("ʼ", "'").split())


_SHORT = "Harris pour M6 et RTL"
_FULL = "Harris pour M6, RTL et L'Express"
_COMMISSION_FILES = "https://www.commission-des-sondages.fr/files/notices/2026/"


@dataclass(frozen=True)
class ReviewedSource:
    document_url: str
    sha256: str
    fieldwork: tuple[str, str]
    labels_by_round: dict[str, frozenset[str]]
    earlier_citation: str | None = None
    pollster_identity: str = "harris-interactive"

    @property
    def labels(self):
        return frozenset().union(*self.labels_by_round.values())

    def accepts_attribution(self, round_name, label):
        return attribution_label(label) in self.labels_by_round.get(round_name, ())

    def matches_document(self, notice):
        parsed = urlsplit(notice.get("resolved_url") or "")
        return (
            parsed.scheme == "https"
            and parsed.netloc == "www.commission-des-sondages.fr"
            and notice.get("content_sha256") == self.sha256
        )


REVIEWED_SOURCES = {
    "commission:10393": ReviewedSource(
        _COMMISSION_FILES + "novembre/10393-pres-iv-vague-10-toluna-harris-interactive-23-novembre.pdf",
        "1c2100e959efa837f898e4b2963c14494a34b3bacef4fa7ec115c33d246e2619",
        ("2026-11-18", "2026-11-19"),
        {FIRST_ROUND: frozenset({_FULL}), SECOND_ROUND: frozenset({_SHORT, _FULL})},
    ),
    "commission:10414": ReviewedSource(
        _COMMISSION_FILES + "decembre/10414-pres-iv-toluna-harris-interactive-rtl-6-decembre.pdf",
        "5189879d538b263d563b6f0a70a948ad7882a27da9d0582b6b5c5a6dc69bbf8c",
        ("2026-12-02", "2026-12-03"),
        {SECOND_ROUND: frozenset({_SHORT, _FULL})},
        "https://tolunacorporate.com/wp-content/uploads/2026/12/"
        "Rapport-Toluna-Harris-Interactive-Barometre-Presidentielle-2027-Vague-11-"
        "M6-RTL-LExpress-7-decembre-2026-1.pdf",
    ),
    "commission:10192": ReviewedSource(
        _COMMISSION_FILES + "mai/10192-pres-toluna-harris-interactive-29-mai.pdf",
        "a8a6a90ade1517c03bd04cf4747decd04be227674aaf7c98bfe58fc28d9f0fee",
        ("2026-05-25", "2026-05-27"),
        {SECOND_ROUND: frozenset({_SHORT})},
        "https://tolunacorporate.com/wp-content/uploads/2026/05/"
        "Rapport-Toluna-Barometre-Presidentielle-2027-Vague-2-M6-RTL-Mai-2026.pdf",
    ),
}
