# Patch release record template

Use this template for a release in the patch tier of the
[release checklist](RELEASING.md). Copy the block below into one comment on the
release pull request and fill in every field. The record may be finished after
the publication checks. It must exist before any announcement and before the
next release is tagged.

```text
Release record: sdr-visualizer X.Y.Z (the version number does not set the tier)
Tier: patch tier; tier test: no published contract, budget, limit, schema, exit code or credential change, and no minor trigger applies
Commit: <full SHA of the merged main commit that is tagged>
Tag: vX.Y.Z, annotated, on <SHA>
Release workflow run: <URL>, attempt <n>; all gates, publish, github-release and verify-publication passed
Digest check: PyPI, GitHub release assets and SHA256SUMS agree, checked <UTC>
Owner's go: "<the owner's words>", given in <place> at <UTC>, before the tag; the tag push publishes; the owner holds every role
Previous release record: <link>
Set aside: none, or <rule> because <reason>
Record posted: <UTC>; announcement: none, or <link to the separate decision>
```
