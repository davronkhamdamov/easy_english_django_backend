# Interactive grammar breakdowns

A breakdown has an editable draft, immutable published revisions, and a stable ID. A grammar, general, or Vocabulary Roadmap lesson stores its usual Markdown and binds each referenced ID to a published revision.

```markdown
The result of the action matters now.

:::grammar{id="grammar_present_perfect_example" mode="compact"}
:::

The structure is **have/has + past participle**.
```

Use an empty, two-line block. The opener and the closer can have up to three leading spaces. The `id` attribute is required and uses 1–64 ASCII letters, digits, underscores or hyphens. The optional `mode` defaults to `compact`. Attributes use double quotes, can appear in either order and must be separated by whitespace. Fenced code, indented code, HTML comments, and raw `pre`, `script`, `style`, and `textarea` blocks can show examples without creating references. Directives are intended for the article body at the top level. Each article supports up to 50 occurrences.

## Flutter API contract

Requests use the existing Go gateway and its Bearer token conventions. Published reads have the same access policy as grammar lesson reads. Read the existing lesson response for the Markdown, then fetch all its breakdowns in one request.

| Method and path | Response |
| --- | --- |
| `GET /api/v1/grammar/topics/{lesson_id}/?view=lesson` | Existing lesson data, including `markdown_content` and `exercises`. |
| `GET /api/v1/grammar/topics/{lesson_id}/grammar-breakdowns/` | Ordered occurrences, a map of published snapshots, and validation issues. |
| `GET /api/v1/grammar/breakdowns/{id}/` | Current published snapshot for a standalone breakdown. Returns 404 for drafts, archived IDs, and unknown IDs. |

A lesson with no directives returns `{"references":[],"breakdowns":{},"issues":[]}`. A response with one occurrence has this shape. The snapshot fields are described below.

```json
{
  "references": [
    {
      "id": "grammar_present_perfect_example",
      "mode": "compact",
      "start": 39,
      "end": 106,
      "line": 3,
      "version": 1
    }
  ],
  "breakdowns": {
    "grammar_present_perfect_example": {
      "id": "grammar_present_perfect_example",
      "version": 1,
      "published_at": "2026-12-16T00:00:00Z",
      "content": {}
    }
  },
  "issues": []
}
```

- `references` has one row per valid directive in source order, including repeated IDs. `breakdowns` has one snapshot per resolved ID. Associate the two by ID. Use the batch snapshot for a lesson, since standalone retrieval can return a newer revision.
- `start` is inclusive and `end` exclusive. Both are Unicode code point offsets into the exact Markdown source, including line endings and indentation. `line` is one-based. Dart strings are indexed in UTF-16 code units. Convert the source to runes before applying the offsets, or build a rune-to-code-unit map before calling `substring`.
- An unresolved occurrence has `version: null`, no map entry, and an issue with `line`, `code` and `detail`. Issue codes include `unavailable` for unknown or unpublished IDs and `unbound` for existing published IDs in imported articles that have yet to be saved with bindings. Malformed blocks produce issues and have no occurrence row.
- Render the surrounding article using the rich Markdown renderer. Replace a resolved block with a compact card containing the sentence and short explanation. Open a full-screen detail view on tap. Present a compact unavailable state for unresolved blocks, or omit that block while keeping the surrounding lesson readable.
- Render snapshot strings as plain text. For token and phrase highlights, use the character spans and the token IDs. An unannotated token or punctuation can be rendered as ordinary sentence text. For an annotation with an empty detailed explanation, display its short explanation. Use `(id, version)` as the snapshot cache key.

### Snapshot content

| Field | Shape |
| --- | --- |
| `title`, `sentence`, `translation` | Strings. An absent translation is an empty string. |
| `language`, `cefr_level`, `topic` | Language tag such as `en` or `en-US`, CEFR A1–C2, and grammar topic text. |
| `tense`, `aspect`, `voice`, `sentence_type` | Optional code strings such as `present_perfect`, `perfect`, `active` and `declarative`. Empty string indicates no value. |
| `short_explanation`, `detailed_explanation`, `sentence_structure` | Plain-text descriptions. |
| `tokens` | Ordered token objects. `id` is stable across edits to the annotation. `position` is zero-based. `start` and `end` are inclusive and exclusive Unicode code point offsets into `sentence`. `text` matches that slice. `part_of_speech` is a code and `morphology` maps feature codes to string values. |
| `constituents` | Ordered-by-author annotation objects with an `id` and consecutive `token_ids`. Constituents can overlap and represent phrases such as the direct object “my work”. |
| `timeline` | `null` or an object with `events`. Each event has `position` (integer from −100 to 100), `label` and `description`. Events are sorted by position. Use zero as the present reference point. |
| `transformations` | Optional ordered array of objects with plain-text `label` and `sentence`. Labels are author-defined, for example `Affirmative`, `Negative`, `Question`, or `Past simple comparison`. |
| `quiz` | Optional object with `question`, `options` (2–8 plain-text answers), `correct_index` (zero-based) and `explanation`. Omit it or send `null` when there is no knowledge check. |

Tokens and constituents both have `role`, `highlight_category`, `short_explanation`, `detailed_explanation`, `related_rule` and `examples` (an array of plain-text sentences). The role is the syntactic function. The part of speech and morphology describe the word itself. Grammar codes have the form `[a-z][a-z0-9_]{0,63}`. Clients can use a neutral style for an unfamiliar highlight code. A token can span multiple characters or words and includes punctuation when the editor selects it as part of that span. Whitespace between tokens is preserved by the sentence offsets.

Transformations and knowledge checks can be authored through the admin API and become available in learner snapshots when published. Existing published revisions may omit both fields. Quiz answers are evaluated on the device.

## Admin API

The endpoints below require the existing gateway `admin` role. They use standard DRF pagination with `count`, `next`, `previous`, and `results` on list endpoints.

| Method and path | Behavior |
| --- | --- |
| `GET /api/v1/grammar/admin/breakdowns/` | Draft summaries. Optional `search`, `topic`, `tense`, `cefr_level`, `status` and `page`. Use `available=true` to limit the insertion picker to published entries. |
| `POST /api/v1/grammar/admin/breakdowns/` | Creates a draft from the flat content fields above. Supply an ID or let the server generate one. Returns 201 with the draft detail. |
| `GET /api/v1/grammar/admin/breakdowns/{id}/` | Draft content under `content`, plus metadata, `status`, `version`, `published_version`, and timestamps. |
| `PATCH /api/v1/grammar/admin/breakdowns/{id}/` | Updates flat draft fields. When supplied, `expected_version` must match the current draft. A stale value returns 409. |
| `POST /api/v1/grammar/admin/breakdowns/{id}/publish/` | Validates the draft and publishes it. Accepts an optional `expected_version`. Repeating publication of the same version returns the same revision. |
| `POST /api/v1/grammar/admin/breakdowns/{id}/duplicate/` | Copies the current draft content into a new draft with a generated ID. Returns 201. |
| `POST /api/v1/grammar/admin/breakdowns/{id}/archive/` | Removes the item from published reads. Returns 409 if any lesson still references it. Publishing it again restores visibility. |
| `DELETE /api/v1/grammar/admin/breakdowns/{id}/` | Deletes a breakdown that has never been published. Returns 409 for published or previously published items. |
| `GET /api/v1/grammar/admin/breakdowns/{id}/lessons/` | Paginated usage list with lesson `id`, `title`, `type` and pinned `version`. |
| `POST /api/v1/grammar/topics/preview-grammar/` | Batch previews unsaved `markdown_content`. Pass `lesson_id` to preview existing pins and `refresh: true` to preview the latest published revisions. Returns the learner batch shape with specific admin diagnostics, including `missing`, `unpublished`, and `archived`. |

## Publish and reuse

1. Open **Grammar Breakdowns** in the admin sidebar, create a draft, and publish it.
2. In a lesson’s Markdown toolbar, choose **Insert Grammar Breakdown**. Pick a published item or create, publish, and insert one from the picker.
3. Save the lesson. Repetitions of the same ID in one lesson share a pin. The first save that introduces an ID binds the latest published revision.
4. To update a lesson after a breakdown is edited and published again, select **Update grammar blocks to the latest published revisions on save**. The corresponding lesson PATCH field is `refresh_grammar_breakdowns: true`. The preview shows the revisions the pending update will use.

Draft edits increment the draft version when content changes. Publishing copies the draft into an immutable revision and advances the current published version. Existing lesson pins keep their earlier revision until refreshed. Removing a directive from a lesson releases its pin when it was the final occurrence in that lesson. Saving malformed or unresolved directives returns a 400 with line numbers and leaves the lesson and its bindings intact.

## Migration and sample

Run `python manage.py migrate` before starting the updated backend. Migration `0026_grammar_breakdowns` creates the library, revision and lesson binding tables. The migration leaves existing lesson rows intact. Importers that write directly to Django models must use the lesson save API or equivalent binding service for articles containing directives. An administrator can repair an imported article using the refresh checkbox.

Run `python manage.py seed_grammar_breakdown` to add the published “I have finished my work.” example to the library. The command is optional and can be run again without overwriting author edits. Insert the example into any lesson from the picker.
