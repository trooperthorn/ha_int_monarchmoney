# Operations: releases

## The rule

```text
tag version == manifest version == archive version
```

A merge to `main` is the release trigger. Nobody creates a tag or a release by
hand, and nobody edits the version in `manifest.json` by hand.

The one exception already in the history is `v2026.12.14.1`, the fork's first
release. It was published by hand before this workflow existed, so it has no
archive, SBOM, checksum or attestation attached. The Release workflow leaves a
published release untouched, so it stays that way. Every later release carries
the full set.

## What happens on a merge to main

1. **Release** (`.github/workflows/release.yml`) runs the same Test and
   Validate jobs as a pull request, by calling those workflows.
2. It reads the version from `manifest.json` through
   `scripts/build_release_artifacts.py --validate-only`.
3. If a published release with that tag exists, it stops. Nothing is replaced.
4. Otherwise it builds `monarchmoney.zip` from `custom_components/monarchmoney`
   with fixed timestamps, order and modes, so the same tree gives the same
   SHA-256 on any runner.
5. It writes an SPDX SBOM and `SHA256SUMS`, and attests build provenance and
   the SBOM.
6. It creates the tag on the merge commit, creates a draft release, uploads
   the three assets, then publishes. Draft first, because a published release
   is meant to be final.
7. **Prepare release** (`.github/workflows/prepare-release.yml`) runs after a
   successful Release. If `custom_components/monarchmoney` changed since the
   latest release and the manifest version was not already raised, it runs
   `scripts/set_version.py --next-from-tags` on the branch
   `automation/calver-release`, opens a pull request, and sets it to
   auto-merge. That merge is the next run of step 1.

Changes outside `custom_components/monarchmoney` (tests, docs, workflows) do
not produce a release.

## Versions

Calendar versions, `YYYY.MM.DD.N`, dated in `America/Chicago`. The tag has a
`v` prefix and the manifest has the bare number. `.release.json` names the
version field, the archive and the release-bearing path. Tags `2.1.0` to
`2.1.2` came with the fork from the original project and are ignored by the
scripts.

HACS installs this integration from the tagged tree, not from the archive
(`hacs.json` has no `zip_release`). The archive exists so a release can be
verified.

## Required repository setup

Prepare release needs three things that are set outside the repository files.
Until they exist it fails at its credentials check, before changing anything,
and the manual path below still works.

| Setting | Value |
| --- | --- |
| Repository setting "Allow auto-merge" | on |
| Actions variable `RELEASE_AUTOMATION_CLIENT_ID` | the release GitHub App's client ID |
| Actions secret `RELEASE_AUTOMATION_PRIVATE_KEY` | the release GitHub App's private key |

The GitHub App must also be installed on this repository.

## Releasing without the GitHub App

```bash
git switch -c release/next origin/main
python scripts/set_version.py --next-from-tags
git commit -am "Release v$(python scripts/build_release_artifacts.py --validate-only)"
```

Push the branch, open a pull request and merge it. The merge publishes.

## Verifying a release

```bash
gh release download <tag> -R trooperthorn/ha_int_monarchmoney -p monarchmoney.zip -p SHA256SUMS
sha256sum --check SHA256SUMS --ignore-missing
gh attestation verify monarchmoney.zip -R trooperthorn/ha_int_monarchmoney
```

This proves the archive was built by this repository's Release workflow from
the tagged commit. It does not make a HACS install verified: HACS checks
neither checksums nor attestations.

## Rollback

A bad release is replaced by a new one: revert the change on `main` through a
pull request and let the next version publish. Do not delete or move a
published tag.
