# ChatGPT practice: manual report integration

This backend-only workflow generates a prompt from stored lesson content. The learner
pastes it into ChatGPT, practices, asks to finish, and copies the JSON report back.
Mobile launch/paste screens and a connected ChatGPT plugin are not implemented.
No OpenAI API key or external AI request is needed.

Apply migrations with `python manage.py migrate` before using these endpoints.
Use the existing gateway Bearer authentication; ownership always comes from the
authenticated request, never the report. All routes below require authentication.

## Create a session

POST `/api/v1/chatgpt-practice/sessions/`

```json
{"vocabulary_ids": [], "grammar_ids": ["articles"]}
```

Use existing WordBank UUIDs and grammar topic IDs. At least one selection is required;
up to 100 IDs per kind are accepted. Mixed selections are supported.

Returns 201 with `session_id`, `schema_version: 1`, `prompt`, content snapshot,
`created_at`, `report: null`, and `imported_at: null`.
Pass the returned prompt unchanged to the learner. It includes the backend meanings,
examples, grammar lesson/rules, session ID, and report instructions, without credentials
or account identity.

The prompt asks ChatGPT to ask one question at a time, record the learner's actual
usage (including incidental vocabulary/grammar), and return a JSON report when the
learner says "finish". It excludes tutor examples and unattempted lesson content.

## Import a report

POST `/api/v1/chatgpt-practice/sessions/{session_id}/report/`

Send the JSON object directly, or `{"report": "<pasted JSON text>"}`.
Pasted text may have one surrounding Markdown JSON code fence.

```json
{
  "schema_version": 1,
  "session_id": "REPLACE_WITH_SESSION_UUID",
  "items": [
    {
      "kind": "grammar",
      "content_id": "articles",
      "label": "Articles",
      "status": "learning",
      "usages": [
        {
          "original_text": "I ate a apple.",
          "is_correct": false,
          "corrected_text": "I ate an apple.",
          "explanation": "Apple begins with a vowel sound."
        }
      ]
    },
    {
      "kind": "vocabulary",
      "content_id": null,
      "label": "eat",
      "status": "learned",
      "usages": [
        {"original_text": "I ate an apple.", "is_correct": true}
      ]
    }
  ]
}
```

ChatGPT chooses `learning` or `learned` based on observed evidence, defaulting to
learning when unsure. These are imported assessments, not independently verified proficiency.

Each item needs at least one usage. Incorrect usage requires a correction and explanation.
Known content IDs must exist for the specified kind; vocabulary IDs are UUIDs.
Unknown/incidental items use null IDs and remain private records; shared content is not created.
Incidental identities use kind plus a lowercase, whitespace-normalized label.
Group usages of the same item together. Reports allow up to 500 items and 100 usages per item;
text fields are limited to 5,000 characters and labels to 200. Empty `items` is valid.

A successful import returns 200 with `result: "imported"` and the session data.
An equivalent validated report returns `result: "duplicate"` without applying it twice.
A different report for the same imported session returns 409. Validation errors return 400
without partial writes; other users' sessions return 404.

## Read a session

GET `/api/v1/chatgpt-practice/sessions/{session_id}/`

Returns the original prompt/content and imported report, including all usage evidence
and the statuses assessed in that session.

## Storage and status behavior

`ChatGPTPracticeSession.report` retains the validated report and evidence.
`ChatGPTLearningState` stores current per-user status and its latest source session.
The latest imported report wins, including transitions from learned back to learning.
Older reports remain unchanged. Existing mastery percentages, review schedules, and
ability models are not updated.

Grammar errors additionally enter existing grammar mistake history with
`source_module: "chatgpt_practice"`. Repeated category/text pairs increment occurrence
counts; recurrence clears resolved status. Vocabulary errors remain in report evidence.
Imports are atomic and serialize on the user row on PostgreSQL to protect concurrent updates.
SQLite tests cover sequential retries and rollback, not production row-lock concurrency.

## Verification

```sh
python manage.py test django_app.features.chatgpt_practice
python manage.py test
```

Run `go test ./...` in the gateway repository for routing coverage.
