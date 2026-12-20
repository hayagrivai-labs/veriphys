# Publish a release

For maintainers. The workflow [`release.yml`](../.github/workflows/release.yml) builds the package once, checks it and uploads it with
[Trusted Publishing](https://docs.pypi.org/trusted-publishers/). No password or token is stored.

PyPI never accepts a second file with the same name, also not after a deletion. A mistake in a published version needs a new version number.

## Once, before the first release

1. Log in to [PyPI](https://pypi.org/manage/account/publishing/) with two-factor authentication and add a pending publisher for GitHub:

   | Field | Value |
   |---|---|
   | PyPI project name | `veriphys` |
   | Owner | `hayagrivai-labs` |
   | Repository name | `veriphys` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

2. For a rehearsal, do the same on [TestPyPI](https://test.pypi.org/manage/account/publishing/), with the environment name `testpypi`. TestPyPI has separate accounts.

A pending publisher does not reserve the name. The first upload does.

In the repository, the environment `pypi` needs a required reviewer and allows only tags `v*`. The environment `testpypi` allows only the branch `main`.

The website needs the source "GitHub Actions" in the repository settings under "Pages". [`site.yml`](../.github/workflows/site.yml) deploys it after each change on `main`.

For a DOI, switch the repository on in the GitHub settings of [Zenodo](https://zenodo.org/account/settings/github/) before the GitHub release. Zenodo archives releases that come after
that, and reads the authors and the licence from `CITATION.cff`.

## Each release

1. Set the version in `src/veriphys/_version.py` and describe the changes in `CHANGELOG.md`. `python scripts/check_release.py` names the other files that need it.
2. Follow the rules in [GOVERNANCE](../GOVERNANCE.md#releases). If anything in `src/` changed, take the benchmark results from the artifacts of a CI run and run
   `python scripts/write_results.py`.
3. Merge to `main` and wait until CI has passed. The release stops if CI did not pass for exactly this commit.
4. Rehearse: start the workflow by hand on `main`, and look at the page on TestPyPI.
5. Create and push the tag, for example `git tag -a v1.0.0a1 -m "VeriPhys 1.0.0a1"` and `git push origin v1.0.0a1`.
6. Check that the job `build` passed for the tag, then approve the job `pypi`. This step cannot be undone.
7. Install the version from PyPI in a new environment and run `veriphys doctor`.
8. Create the GitHub release from the tag. Mark it as a pre-release if the version has a suffix such as `a1`.
