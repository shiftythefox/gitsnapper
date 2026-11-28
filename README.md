# GitSnapshot v1.1.0

**A lightweight, dependency-free GitHub repository snapshot archiver for Windows.**

GitSnapshot automatically clones repositories from a configurable list and stores each snapshot in a separate, timestamped directory. Every snapshot includes a version identifier, the exact commit hash, a local Git checkout, and machine-readable metadata. Re-running the tool skips previously archived default-branch commits instead of overwriting existing snapshots.

Useful for local backups, reproducible development environments, source-code research, and keeping track of changes across multiple repositories.

## Features

- Archives all publicly listed GitHub releases (including prereleases), their descriptions, metadata and uploaded attachments.
- SHA-256 manifests, download size validation, and verification against GitHub SHA-256 digests when available.
- Incremental release backups even when the default branch has not changed.
- Compatible with existing v1.0 snapshot folders.

- Batch archiving from a plain-text repository list.
- Standard Git clones, including commit history, remote-tracking branches and tags available through the normal clone operation.
- Snapshot names containing repository name, owner, local date/time, version and short commit hash.
- Automatic version detection using exact Git tags or `git describe`.
- Duplicate detection based on repository and default-branch HEAD commit.
- Non-destructive snapshots: existing archive directories are preserved.
- Per-snapshot JSON metadata and per-run CSV reports.
- Continues processing when an individual repository cannot be cloned.
- Interactive Windows launcher and command-line interface.
- No third-party Python packages required; downloaded project code is not built or launched by the archiver.

## Requirements

- Windows 10 or 11 for the supplied `START.cmd` launcher.
- [Python 3](https://www.python.org/downloads/).
- [Git for Windows](https://git-scm.com/download/win), available on `PATH`.
- Internet access and sufficient disk space for Git clones.

The Python script uses only the standard library. Other platforms may work through the command-line interface, but are not formally tested.

## Quick start

1. Download or clone this repository.
2. Edit `repos.txt` to include the public GitHub repositories you want to archive.
3. Run `START.cmd`.
4. Enter a destination folder, for example `E:\GitArchives`, or press Enter to use the `Archives` directory beside the script.
5. Check the console output and CSV report after the run.

### Configure the repository list

Use one repository per line in `repos.txt`. Both `owner/repository` and full GitHub repository URLs are accepted. Blank lines and comments starting with `#` are ignored, and duplicate entries are removed automatically.

```text
# Repositories to archive, in processing order
psf/requests
pallets/flask
https://github.com/pallets/click.git
```

Repositories are processed in the order listed. You can add or remove entries without modifying the Python script.

## Command-line usage

Run from the project directory:

```powershell
python archive.py
```

Choose a custom archive directory:

```powershell
python archive.py --root "E:\GitArchives"
```

Use a different repository list:

```powershell
python archive.py --root "E:\GitArchives" --list "my-repos.txt"
```

Prompt for the destination interactively:

```powershell
python archive.py --prompt-root
```

Force a new snapshot even when the current commit was previously archived:

```powershell
python archive.py --root "E:\GitArchives" --force
```

| Option | Description |
| --- | --- |
| `--root PATH` | Destination directory. Defaults to `Archives` beside the script. |
| `--list PATH` | Repository list. Defaults to `repos.txt` beside the script. |
| `--prompt-root` | Read the destination interactively. |
| `--force` | Bypass duplicate detection and create a new snapshot. |
| `--no-releases` | Clone repositories only (v1.0 behavior). |
| `--releases-only` | Download release metadata and assets only. |
| `--verify-assets` | Re-hash previously archived assets before skipping them. |
| `--version` | Print the program version. |
| `--help` | Display command-line help. |

## Archive structure

```text
GitArchives/
├── requests__psf__2026-11-28_205500__v2.32.5__a1b2c3d4e5f6/
│   ├── source/
│   │   ├── .git/
│   │   └── ...
│   └── SNAPSHOT.json
├── flask__pallets__2026-11-28_205600__untagged__123456abcdef/
│   ├── source/
│   └── SNAPSHOT.json
└── Run_20261128_205500_123456.csv
```

*Illustrative names and commit hashes only.*

Snapshot naming convention:

```text
repository__owner__YYYY-MM-DD_HHMMSS__version__short_commit
```

The timestamp is the local archive creation time, not the upstream release date. The version is an exact tag at HEAD, the nearest reachable tag plus commit distance (as reported by Git), or `untagged` if no reachable tag exists. The full commit hash is retained in `SNAPSHOT.json`.

### Snapshot metadata

Each `SNAPSHOT.json` records the repository URL, save time, checked-out branch, full commit SHA, commit date, version and version detection method, exact tags, and whether release assets, LFS objects or submodules were fetched separately.

### Run reports

The CSV report records the timestamp, repository, status, commit, snapshot path, and version or error details.

| Status | Meaning |
| --- | --- |
| `SAVED` | A new snapshot was created. |
| `UNCHANGED` | The default-branch commit was already archived. |
| `FAILED` | The repository could not be processed. Other entries continue. |

Exit code `0` indicates no per-repository failures, `1` indicates one or more failed repositories, and `2` indicates certain setup or configuration errors.

## What is archived?

| Content | Current version |
| --- | --- |
| Default-branch checkout and normal Git history | Yes |
| Remote-tracking branches and Git tags from a standard clone | Yes |
| Snapshot metadata and CSV reports | Yes |
| GitHub Releases attachments (EXE, DLL, ZIP, etc.) | Yes |
| GitHub release descriptions and release metadata | Yes |
| Git LFS objects (beyond tracked pointer files) | No |
| Submodule contents (beyond tracked references) | No |
| Issues, pull requests, wikis and Actions artifacts | No |

GitSnapshot uses a standard Git clone, not a complete GitHub-service backup or a mirror of every server-side reference. Files already tracked in the repository are included regardless of their file type. Duplicate detection checks the default-branch HEAD, so tag-only or other branch-only changes may not trigger a new snapshot; use `--force` when needed.

## Troubleshooting

- **Git not found:** install Git and ensure `git --version` works from a new terminal.
- **Python not found:** install Python or enable its command-line launcher.
- **Invalid destination:** verify the drive exists and the path is writable. The current launcher reads paths directly in Python, including paths ending in a backslash.
- **Repository unavailable:** check the repository URL and network connection. GitSnapshot logs the failure and continues with the remaining repositories.
- **Long Windows paths:** choose a short archive root, such as `E:\Git`, if checkout paths become too long.
- **Unchanged snapshot:** use `--force` if you explicitly need another copy of the same commit.

## Release backups (new in v1.1)

Run the new version against your existing archive directory. Existing source snapshots are not modified; release checks run independently of source snapshot status.

```text
Releases/
  owner__repository/
    v1.2.0__2026-11-28T12_00_00Z__r123/
      metadata/<metadata-hash>.json
      metadata/<metadata-hash>.md
      assets/a456__<fingerprint>/program.zip
      assets/a456__<fingerprint>/ASSET.json
      SHA256SUMS.txt
```

Release folders use the upstream tag, publication date and release ID. Asset folders contain a release asset ID and a fingerprint derived from its name, size, update time and upstream digest. The asset sidecar records the original name, local filename, download time and SHA-256. Existing valid files are skipped by default using their fingerprint, recorded hash and size; use `--verify-assets` to check their contents again. Changed assets are saved separately. Failed or incomplete transfers are not marked as saved. Release metadata changes are archived separately, ignoring volatile download counts for change detection. Public auto-generated Source code (zip/tar.gz) links are not downloaded separately: Git snapshots provide source and tags. Draft/private releases, LFS, submodules and workflow artifacts are not included.

GitHub API limits anonymous requests to a limited hourly quota (normally 60). Large lists may require a token or multiple runs. Set `GITHUB_TOKEN` in your environment to use authenticated API requests; the token is not written to reports or passed to public asset downloads. Example in PowerShell: `$env:GITHUB_TOKEN = 'YOUR_TOKEN'`. No elevated privileges are needed. Public download URLs are obtained from GitHub, not supplied by the release description. SHA-256 confirms file integrity, not trust or malware safety.

Additional CSV statuses: `RELEASE_SAVED`, `RELEASE_UNCHANGED`, `ASSET_SAVED`, `ASSET_UNCHANGED`, `RELEASE_FAILED`. An incomplete release run returns exit code 1, but other repositories continue. Re-run to retrieve missing assets.

## Roadmap

Potential future improvements (not implemented in the current version):

- Improved change detection across branches and tags.
- Optional Git LFS and submodule support.

## Responsible use and licensing

Archive repositories and materials you are authorized to retain. Public availability does not automatically grant redistribution rights. Respect upstream licenses and applicable terms. GitSnapshot does not grant any rights to the contents of archived repositories.

The archiver does not execute downloaded project code, but this is not a malware scanner or a guarantee that archived content is safe.
