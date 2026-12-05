---
inclusion: always
---

# Privacy and data rules

Source: parent Requirements 4, 7, 8, 11–15, 39, 41, 44.

## Sensitive Data

Credentials and passwords, email contents, financial data, health data, and any further category the Owner designates.

- Sensitive Data never reaches a Hosted Model.
- Where it must be handled, process it with a Local Model or send a redacted form.
- The Sensitivity Gate runs on the final outbound payload, not on fragments, so nothing assembled later can bypass it.
- **Fail closed.** If classification is uncertain or the classifier is unavailable, treat the content as Sensitive Data. A free-tier provider seeing a password once is unrecoverable.
- Plaintext credentials never enter the Memory Store, the Trace Stream, logs or exports.

## Memory is permanent and append-only

- Records are added, never overwritten.
- A correction adds a new version and keeps the prior version as history. "I sold my bike" must not destroy the record that he once owned it.
- No code path deletes or overwrites a Memory Record except an explicit Owner deletion request.
- Never delete a record as a side effect of adding or updating another. The reference project's similarity-threshold deletion and keyword conflict purge are forbidden patterns.
- Every derived record carries its source: the turn, document, commit, observation or evidence it came from.

## Forgetting is real

- Forgetting works by provenance: find the record and its sources, remove them from all future retrieval, and purge content and embeddings.
- **Never implement forgetting by instructing a model to forget.** A prompt-level instruction is not deletion.
- A forgotten record must not reappear in retrieval, assembled context, the Profile, an export or a newly derived record, and a late background job must not restore it.
- Forensic erasure of already-written disk blocks is not promised. Say so rather than implying it.

## Local-first boundaries

- Raw screenshots, raw camera frames and private repository source stay on the Owner's machine and are processed only by Local Models.
- Screen capture skips sign-in and credential surfaces. When protection cannot be established, skip the frame.
- Pausing capture stops capture **before** acknowledging the pause.
- Screenshot storage is bounded by age and disk space. Deleting a time range removes frames, extracted text and derived search entries.

## Owner control

- Inspect, correct, forget, export and reset must all work and be verified by tests.
- Export writes a local snapshot and refuses to overwrite an existing file.
- Private mode persists nothing and enqueues no background work, and the Owner is told plainly which parts of a request still reach a hosted provider.
- The Owner can designate a new Sensitive Data category and the gate applies to it.

## Permission before action

- Each category of External Action requires explicit authorization before first use.
- Publishing, sending, submitting, purchasing and destructive actions require per-item authorization every time.
- An action is reported successful only after the operating system or target service confirms it.
- A retried request performs its action at most once, enforced by an idempotency key.
