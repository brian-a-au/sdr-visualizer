# Minor release record template

Use this template for a release in the minor tier of the
[release checklist](RELEASING.md). Copy the block below into one comment on the
release pull request. Post the first part before the tag. Add the publication
part before any announcement.

For each trigger, write "applied" or "did not apply". For each trigger that
applied, give the result of its check and a link to the evidence. Keep customer
data, identifiers, credentials and local paths out of the record.

```text
Release record: sdr-visualizer X.Y.Z (the version number does not set the tier)
Tier: minor tier; tier test: no published contract, budget, limit, schema, exit code or credential change, and <the feature, new output or trigger that puts it in the minor tier>
Commit: <full SHA of the merged main commit that will be tagged>
Changed paths: compared with vA.B.C, <link to the list>
Previous release record: <link>

Triggers:
- Input: applied or did not apply; fresh snapshots, private corpus aggregate and upstream freshness: <result and link>
- Shared code: applied or did not apply; sibling parity review and adapter or color pack comparator: <result and link>
- Adobe: applied or did not apply; live check by the owner: <result and link>
- Dependencies: applied or did not apply; runtime dependency export and audit: <result and link>
- Sharing: applied or did not apply; README sharing review: <result and link>
- Public pages: applied or did not apply; package page, project URL and Pages checks after publication: <result and link>

Owner's go: "<the owner's words>", given in <place> at <UTC>, before the tag; the tag push publishes; the owner holds every role
Set aside: none, or <rule> because <reason>
Record posted: <UTC>

Publication part, added after publication:
Tag: vX.Y.Z, annotated, on <SHA>
Release workflow run: <URL>, attempt <n>; all gates, publish, github-release and verify-publication passed
Digest check: PyPI, GitHub release assets and SHA256SUMS agree, checked <UTC>
Announcement: none, or <link to the separate decision>
```
