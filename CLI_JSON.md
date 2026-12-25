# CLI JSON output contract

This document describes JSON written by the command-line tools in the current release. Each payload has a `schema` identifier. Consumers should select behavior from that identifier, tolerate additional fields, and avoid relying on presentation-only fields such as `debug`.

## Project summary

Run `python "<skill-dir>/scripts/scan_project.py" --root <project> --json <outside-project>/summary.json`. The command also generates an HTML review page at `--out` or at its default temporary path. It prints the HTML path to standard output. The JSON is a local project summary, not a sharing format.

Current identifier: `scientific-project-viewer.summary.v1`.

Top-level fields:

| Field | Meaning |
| --- | --- |
| `project_id`, `project_name`, `venue` | Project identity and optional venue metadata |
| `version_tag` | Highest recognized manuscript version label, or an empty value when no numeric label is available. It does not establish chronology by itself |
| `total_files`, `has_git`, `ledger_path` | Scan count and optional local project metadata |
| `active_manuscripts` | Selected review target per detected language, with relative path, detected version and word count. Selection can be heuristic |
| `companions` | Related files recognized by the scanner |
| `figures` | Current figure labels, relative paths, preview support and count of known history events |
| `diffs` | Per-language comparison pair, source type, changed-section counts and added/deleted units |
| `diagnostics` | Figure-reference findings and, when present, read/ledger warnings or optional `file_status` items (size limit, XML unreadable, missing anchor, or no baseline) |
| `archives` | Suggested archive candidates with category, relative path and size. The CLI does not move these files |
| `timeline_count`, `settled_count`, `guards_count`, `decisions` | Counts and selected writing-history metadata |
| `workspace_substantive`, `noise_changes` | Local change classifications when available |
| `word_index` | Word-version discovery details. May include paths, aliases, timestamps, hashes, matching evidence, optional `unreadable_details`, and chronology notes |
| `debug` | Manuscript-selection scores intended for diagnosis, not routine user output |

The summary may contain private relative paths, a local ledger path, Word file hashes, selection evidence and writing-history metadata. Keep it local. It may omit manuscript prose, but that does not make it safe to share.

## Sanitized share summary

Run `python "<skill-dir>/scripts/scan_project.py" --root <project> --share --json <outside-project>/share-summary.json`. This also creates the share HTML page. The JSON contains the allowlisted summary fields below and has identifier `scientific-project-viewer.summary.v1` with `share_mode: true`.

Fields are `project_id`, `project_name`, `venue`, `version_tag`, `share_mode`, `active_manuscripts`, `figures` and `diffs`. Manuscript entries still contain relative paths and word counts. Review those fields before sending the JSON to another person. For external review, use the generated `--share` HTML and check its contents.

## Word discovery index

Run `python "<skill-dir>/scripts/scan_project.py" --root <project> --index-only --json <outside-project>/index.json`. This writes only the index JSON and prints its path. Do not save it inside the paper project.

Current identifier: `scientific-project-viewer.index.v1`.

Top-level fields are `schema`, `project_id`, `scanned_at`, `active`, `baseline` and `word_index`. When `--since-index <previous-index>` is supplied, `changes` is added with four path lists:

- `new_files` lists newly selected paths whose content was not present in the old selection.
- `new_paths_with_known_content` lists paths whose content hash was already known.
- `changed_in_place` lists existing paths whose file hash changed.
- `no_longer_selected` lists paths absent from the new selection. This does not prove that a file was deleted.

Index contents can include relative paths, aliases, timestamps, content hashes and matching evidence. Keep indexes local. Legacy indexes without `schema` are accepted when they have the required fields. Always write a comparison to a new JSON path so the previous snapshot remains available.

## Live comment handoff

Run `python -B -X utf8 "<skill-dir>/scripts/read_comments.py"` with the matching local `--viewer`, `--root` and `--inbox`. Its JSON identifier is `scientific-project-viewer.comment-handoff.v1`.

| Field | Meaning |
| --- | --- |
| `comments` | Selected active comments, optionally restricted by `--latest`, `--revision` and `--comment-id` |
| `pending_count` | Number of active comments before applying the `--latest` limit |
| `inactive_comments` | Comments pointing to an older or unmatched target |
| `review_required` | Comments requiring position/content or author-status review |
| `project_root`, `inbox_path`, `version`, `revision`, `current_manuscripts` | Values used to identify and recheck the live handoff |
| `rev_token` | Current revision token for validating the handoff |

Read only the requested `comments`. Report inactive or review-required items separately. Recheck `revision`, `rev_token`, target version and source text before any separately authorized manuscript edit. `--check` validates the handoff and exits without printing the JSON payload.

## Exit status

For `scan_project.py`, status `0` means the requested non-server operation completed, `1` indicates that the project directory could not be found, and `2` indicates invalid options, a disallowed output path or an unreadable/invalid comparison index. Argument-parser errors also use status `2`. `--serve` stays running until stopped and should be handled as a long-running process by its host.

For `read_comments.py`, status `0` means the handoff was read and validated, while status `1` indicates a connection, project, inbox or revision validation error. Invalid CLI arguments are rejected by `argparse` with status `2`.

## Compatibility

Within a `.v1` payload, adding optional fields is compatible. Consumers should ignore unknown fields. Renaming or removing fields, or changing their meaning incompatibly, requires a new schema identifier. Fields under `debug`, `word_index`, `decisions`, and individual comment objects can gain optional details over time.
