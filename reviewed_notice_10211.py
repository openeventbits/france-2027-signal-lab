"""Accept the authenticated relocation of the Ifop notice 10211 PDF."""

NOTICE_ID = "commission:10211"
LEGACY_URL = (
    "http://www.commission-des-sondages.fr/notices/files/notices/2026/juin/"
    "10211-pres-iv-ifop-le-figaro-25-juin.pdf"
)
CURRENT_URL = (
    "https://www.commission-des-sondages.fr/files/notices/2026/juin/"
    "10211-pres-iv-ifop-le-figaro-25-juin.pdf"
)
DOCUMENT_SHA256 = "6246fffbce4989000e6bfb43a397ee315224f669d1ccc75d4b0b97606cbed0b6"
EVENT_IDS = frozenset({
    "06a9ed1218be380f36cade52905fcd22a49097ecb6acce051d6c6f0f315c72ba",
    "1996b12e122bb287cbbe0dae5fbbf64f28f989d346d0150af1ffd71981be6b54",
    "224dfee98db886ed094bdfb530d304f6eba59799377c1f04eab5c274a15d3fa2",
    "8b2ab779f08a01ca9d411ab855606c568695e99a22d23009ef5e2bc46154754e",
    "9005ba3b7ab35e69cd25d4db05dd1d27a309fff33080e80f65ab795342f0d6a5",
    "aea5f1e0ea39335eab339b6d774e0003f22cad0357bd02d306b45ebcc5b72390",
    "b47e33289149cc76dbd72726738e80af551dae13a90b3683e8674bc15dd104cd",
    "c0753fb15a8432eb8cb3f320e8ad84c4bc1f8a1ce86a5edaa8b3c6e61c3c006a",
})


def matches_reviewed_url_relocation(retained, incoming, parsed_notices):
    """Accept only the URL change on a retained event from the pinned PDF.

    The historical Commission registry recorded the same PDF digest at the
    old URL. The current index redirects to the new URL. The official parser
    supplies the digest of the bytes it actually read for this run.
    """
    return (
        retained["event_id"] in EVENT_IDS
        and retained.get("official_notice_id") == NOTICE_ID
        and retained.get("official_notice_url") == LEGACY_URL
        and incoming == {**retained, "official_notice_url": CURRENT_URL}
        and any(
            notice.get("notice_id") == NOTICE_ID
            and notice.get("resolved_url") == CURRENT_URL
            and notice.get("content_sha256") == DOCUMENT_SHA256
            for notice in parsed_notices
        )
    )
