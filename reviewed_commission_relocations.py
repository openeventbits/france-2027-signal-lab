"""Recognize individually authenticated Commission PDF relocations."""

from typing import NamedTuple


class ReviewedRelocation(NamedTuple):
    legacy_url: str
    current_url: str
    document_sha256: str
    event_ids: frozenset[str]


# The legacy URLs and digests are recorded in the frozen Commission registry.
# Each current PDF was retrieved from the official index and matched that digest.
REVIEWED_RELOCATIONS = {
    "commission:10166": ReviewedRelocation(
        legacy_url="http://www.commission-des-sondages.fr/notices/files/notices/2026/mars/10166-pres-elabe-28-mars.pdf",
        current_url="https://www.commission-des-sondages.fr/files/notices/2026/mars/10166-pres-elabe-28-mars.pdf",
        document_sha256="e2b75232f0c2990ddfa7d6f0c21303132d6c9bee6d9046cc79da62f47257b53f",
        event_ids=frozenset({
            "4395a098d27347deeca3c9031264fe2cc965a6581d256351380833c043cd33a0",
            "493b9276028a58b93fb7d71cac434a3966c7731a3a030104809b5f500d95ca8f",
            "4ff56a2e7414d260a4339f667956b782da87d7bb6e9a968f390ce09eab1104f0",
            "78a91a9bd58d57ea6699871ac23a564b0979fff49dec5065bf178130f2a9cd2f",
            "b65136b023bef1019140a8d6480500c318d4c81e98887511c6353ce57bbecbf0",
            "d5c47198c2c2e5ec548bc28ec5532042dccceb072c075ce612a18aa5ba0fbcd2",
        }),
    ),
    "commission:10195": ReviewedRelocation(
        legacy_url="http://www.commission-des-sondages.fr/notices/files/notices/2026/juin/10195-pres-ipsos-bva-le-parisien-1er-juin.pdf",
        current_url="https://www.commission-des-sondages.fr/files/notices/2026/juin/10195-pres-ipsos-bva-le-parisien-1er-juin.pdf",
        document_sha256="8bcc8e2b96425d8cf99a6948c19250d20f62f45fa67bfbe0d270613be03391a9",
        event_ids=frozenset({
            "008f146d5b560a790d1a890b1c454fad0190af7828c9b2eec3baa46e1e1bc4d3",
            "2aacd4aeed42b163372e2489f70173d727516388899a00da3927155f6aeea4f7",
            "4603e3708d90a8731e4f1cababe21e31663996618c0661d8eed65509f764148c",
            "4e685f6dbd1c14100db6be430700547aa89743e7c9cbe7a92f29f3a7b2b4f16c",
            "7a849e85dae9f24d253083c20d95ff238bec733b65ce6ae14a7dae2ea8ec1d95",
            "a18069dd750083a587a4e3d47df0c3fc487bf82ece0088ee9292faf828743024",
            "cbb079d457883f2522564dec390bbbe6ec5502c1cb1f4a42408ab3e6e02dfc82",
            "d51b942cb0766d5e605975736abc2d36a56ca6920b455d9c0d65aa68f6291ea8",
        }),
    ),
    "commission:10211": ReviewedRelocation(
        legacy_url="http://www.commission-des-sondages.fr/notices/files/notices/2026/juin/10211-pres-iv-ifop-le-figaro-25-juin.pdf",
        current_url="https://www.commission-des-sondages.fr/files/notices/2026/juin/10211-pres-iv-ifop-le-figaro-25-juin.pdf",
        document_sha256="6246fffbce4989000e6bfb43a397ee315224f669d1ccc75d4b0b97606cbed0b6",
        event_ids=frozenset({
            "06a9ed1218be380f36cade52905fcd22a49097ecb6acce051d6c6f0f315c72ba",
            "1996b12e122bb287cbbe0dae5fbbf64f28f989d346d0150af1ffd71981be6b54",
            "224dfee98db886ed094bdfb530d304f6eba59799377c1f04eab5c274a15d3fa2",
            "8b2ab779f08a01ca9d411ab855606c568695e99a22d23009ef5e2bc46154754e",
            "9005ba3b7ab35e69cd25d4db05dd1d27a309fff33080e80f65ab795342f0d6a5",
            "aea5f1e0ea39335eab339b6d774e0003f22cad0357bd02d306b45ebcc5b72390",
            "b47e33289149cc76dbd72726738e80af551dae13a90b3683e8674bc15dd104cd",
            "c0753fb15a8432eb8cb3f320e8ad84c4bc1f8a1ce86a5edaa8b3c6e61c3c006a",
        }),
    ),
}


def matches_reviewed_url_relocation(retained, incoming, parsed_notices):
    """Match a retained event against the URL and bytes attested by the parser."""
    notice_id = retained.get("official_notice_id")
    review = REVIEWED_RELOCATIONS.get(notice_id)
    return (
        review is not None
        and retained["event_id"] in review.event_ids
        and retained.get("official_notice_url") == review.legacy_url
        and incoming == {**retained, "official_notice_url": review.current_url}
        and any(
            notice.get("notice_id") == notice_id
            and notice.get("resolved_url") == review.current_url
            and notice.get("content_sha256") == review.document_sha256
            for notice in parsed_notices
        )
    )
