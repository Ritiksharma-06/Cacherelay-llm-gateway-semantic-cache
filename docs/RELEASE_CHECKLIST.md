# V1 release checklist

Track source, static site, registry images, and hosted service approval
independently. See [the current decision](DEPLOYMENT_STATUS.md) and the
[deployment runbook](DEPLOYMENT.md).

## Qualify one exact revision

- [ ] Confirm the full reviewed tree is on the candidate commit. Run GitHub
  CI on that commit and retain the job links. Review runtime and development
  lock audits, npm audit, public asset checks, and container SBOM/OS
  findings. Keep the optional Torch/Transformers encoder outside published
  artifacts until patched compatible pins pass advisory review and the full
  catalog replay.
- [ ] Review GitHub repository rules. Require CI on the default branch,
  restrict changes to `v*` tags, and require reviewers on the
  `ghcr-release` environment. Limit that environment to eligible release
  tags. Confirm GHCR package permissions, visibility and ownership.
- [ ] Publish the observed performance limits. For a real hosted backend
  release, verify the trusted staging domain, network and operator isolation,
  monitoring, backup/restore, rollout and rollback. Repeat the reserved-host
  direct and ingress capacity trial with aligned diagnostics and existing
  acceptance criteria. The optional manual Actions experiment is diagnostic
  evidence from a shared runner.
- [ ] Get explicit authorization for the release and each publication
  destination, including the tag, GHCR, Pages and any host rollout.

## Version and publish images

Use SemVer for the public contract. Choose a major for incompatible contract
changes, a minor for backward-compatible features, and a patch for
backward-compatible fixes. For the first approved stable V1 release use
`v1.0.0`. That tag identifies the release, while package manifests retain
their development versions until an approved version bump.

1. After approval, create an annotated tag on the qualified SHA and push only
   that approved tag. Example commands for the release operator follow.

   ```bash
   git tag -a v1.0.0 <qualified-sha> -m "CacheRelay v1.0.0"
   git push origin refs/tags/v1.0.0
   gh workflow run release.yml --ref v1.0.0 -f version=v1.0.0
   ```

2. The manual workflow verifies the dispatch ref and version, runs CI on the
   exact tag, then requests approval through the configured environment.
   Only its publish job receives package write access. It publishes
   Linux/amd64 gateway and edge images under `v1.0.0` and
   `sha-<full-commit-sha>` with revision labels, BuildKit provenance and SBOM.
   Record both reported digests before rollout.
   [Docker build attestations](https://docs.docker.com/build/metadata/attestations/)
3. Inspect both manifest indexes with
   `docker buildx imagetools inspect IMAGE@sha256:DIGEST` and verify their
   metadata, scan findings and revision. Two packages can publish separately.
   If one fails, treat the pair as incomplete until both are verified for
   the same SHA. Preserve existing deployed digest references. For a changed
   candidate issue a new release tag. Never repoint an approved version tag.
4. Use the [deployment runbook](DEPLOYMENT.md) to upload the public artifact
   after authorization. For backend promotion, update both digest references
   and rehearse the authorized staging rollout and rollback first.

## Publish the Phase 8.2 public showcase

- [ ] Confirm the selected revision and the Phase 8.2 verification results.
  Rebuild with the Pages Node pin and npm lockfile. Verify the historical
  projection and inspect the compiled artifact before upload.
- [ ] Confirm anonymous visitors can open the GitHub source link and select
  the approved Pages production branch or Direct Upload project.
- [ ] Publish after approval. Record the production URL, deployment ID and
  source revision. Keep gateway and provider settings out of Pages.
- [ ] Complete the deployed-site smoke in the [runbook](DEPLOYMENT.md#verify-and-roll-back),
  including HTTPS, deep links, asset headers, mobile and backend-free access.
  Record the previous verified production deployment for rollback when available.
