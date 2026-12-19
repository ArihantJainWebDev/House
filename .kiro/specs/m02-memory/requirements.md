# Requirements Document

## Introduction

M02 adds private, durable memory to Mellow. The milestone extends the current in-process conversation context into a local Memory Store that keeps versioned records, supports explicit Owner control, retrieves relevant information at scale, protects Sensitive Data from Hosted Models, and continues operating with Local Models when hosted access is unavailable. The design must preserve the m01 single Core Service, one Reasoning Loop, traceability, and loopback-only operation.

## Glossary

- **Owner**: Arihant Jain, the sole person authorized to control Mellow's stored data, privacy mode, backups, and deletion requests.
- **Core Service**: The local Python service that owns conversations, memory, retrieval, providers, tools, and traces.
- **Memory Store**: The local durable store for conversations, Memory Records, sources, versions, privacy state, and profile projections.
- **Memory Record**: A versioned stored fact, episode, preference, opinion, or relationship with a source and lifecycle state.
- **Source**: The origin metadata attached to a Memory Record, such as a conversation exchange or explicit Owner correction.
- **Private Mode**: A Core Service state in which exchanges are not persisted and no Memory Records are derived from them.
- **Profile**: The curated projection of the Owner's identity, activities, likes, and dislikes derived from Memory Records.
- **Retrieval Service**: The component that selects relevant Memory Records for a request within a configured context budget.
- **Evaluation Harness**: The offline scenario runner that measures retrieval relevance, latency, privacy, backup, and migration behavior against recorded baselines.
- **Sensitivity Gate**: The component that detects Sensitive Data before content reaches a Hosted Model and chooses local processing or redaction.
- **Sensitive Data**: Credentials, authentication material, private identifiers, or any category the Owner designates as sensitive.
- **Hosted Model**: A model accessed through a network provider outside the Owner's machine.
- **Local Model**: A model running on the Owner's machine and reachable through a local provider interface.
- **Backup Service**: The component that creates, verifies, and restores encrypted Memory Store backups.
- **Provider Layer**: The component that selects models, records usage, applies quota policy, and routes requests between Hosted Models and Local Models.
- **Vector Index**: A retrieval index implementing the `VectorIndex` port for semantic search over Memory Records.

## Requirements

### Requirement 1: Permanent versioned memory

**User Story:** As the Owner, I want Mellow to retain what I tell him and preserve changes over time, so that my record remains complete and auditable.

#### Acceptance Criteria

1. WHEN an exchange completes while Private Mode is inactive, THE Memory Store SHALL retain the exchange permanently.
2. THE Memory Store SHALL add Memory Records without overwriting existing records.
3. WHEN the Owner explicitly requests deletion, THE Memory Store SHALL delete the requested content.
4. WHEN new Owner information supersedes a Memory Record, THE Core Service SHALL add a new version and retain the previous version as history.
5. THE Memory Store SHALL attach a Source to every Memory Record.
6. WHEN the Memory Store schema changes, THE Core Service SHALL migrate existing data without loss.
7. WHEN an exchange completes while Private Mode is inactive, THE Core Service SHALL derive Memory Records in a background job without delaying the reply.

### Requirement 2: Data control and Private Mode

**User Story:** As the Owner, I want to inspect, correct, forget, export, and reset my stored data, so that I remain in control of Mellow's memory.

#### Acceptance Criteria

1. WHEN the Owner requests a memory inspection, THE Core Service SHALL list matching Memory Records with their Sources and versions.
2. WHEN the Owner requests that a subject be forgotten, THE Core Service SHALL exclude matching Memory Records from all future Retrieval Service results.
3. THE Core Service SHALL perform forgetting through Memory Store state rather than through an instruction sent to a model.
4. WHEN the Owner requests an export, THE Core Service SHALL write a local snapshot without overwriting an existing file.
5. WHEN the Owner requests a reset and confirms it explicitly, THE Core Service SHALL delete all Memory Records in the active Memory Store.
6. WHILE Private Mode is active, THE Core Service SHALL neither persist exchanges nor derive Memory Records.

### Requirement 3: Encryption and backup

**User Story:** As the Owner, I want stored data encrypted and recoverable, so that a copied file does not reveal my information and a disk failure does not destroy it.

#### Acceptance Criteria

1. THE Memory Store SHALL encrypt stored private content at rest with a key protected by the operating system.
2. THE Backup Service SHALL create encrypted backups according to a configured schedule.
3. WHEN the Backup Service creates a backup, THE Backup Service SHALL restore it to a temporary location and compare its contents before reporting success.
4. WHEN the Owner restores a backup with the correct key, THE Backup Service SHALL reproduce the stored data without loss.
5. WHERE the Owner configures an additional backup destination, THE Backup Service SHALL write encrypted backups to that destination.

### Requirement 4: Recall at scale

**User Story:** As the Owner, I want Mellow to retrieve relevant memories as my records grow, so that recall remains useful on my laptop.

#### Acceptance Criteria

1. WHEN the Core Service answers a request, THE Retrieval Service SHALL select Memory Records relevant to the request.
2. WHILE the Memory Store contains 1,000, 100,000, or 1,000,000 Memory Records, THE Evaluation Harness SHALL measure retrieval relevance against the recorded baseline.
3. WHILE the Memory Store contains 1,000, 100,000, or 1,000,000 Memory Records, THE Evaluation Harness SHALL measure retrieval latency against the recorded bound.
4. THE Core Service SHALL keep retrieved memory and other context within the configured model token budget.
5. IF selected context exceeds the configured token budget, THEN THE Retrieval Service SHALL retain higher-relevance and more-recent content and omit the remainder.

### Requirement 5: Sensitive Data stays local

**User Story:** As the Owner, I want Sensitive Data to remain on my machine, so that Hosted Models never receive my secrets.

#### Acceptance Criteria

1. WHEN a request, context, Tool result, or Screen Observation contains Sensitive Data, THE Sensitivity Gate SHALL prevent that Sensitive Data from reaching a Hosted Model.
2. WHERE Sensitive Data must be processed, THE Core Service SHALL use a Local Model or a redacted representation.
3. THE Core Service SHALL not store plaintext Sensitive Data in the Memory Store, Trace Stream, exports, or logs.
4. WHEN the Sensitivity Gate redacts or locally routes content, THE Sensitivity Gate SHALL record the decision in the Trace Stream without the Sensitive Data.
5. WHERE the Owner designates an additional Sensitive Data category, THE Sensitivity Gate SHALL apply the same protection to that category.

### Requirement 6: Owner Profile

**User Story:** As the Owner, I want Mellow to understand who I am and what I like from my stored records, so that I do not need to repeat stable personal context.

#### Acceptance Criteria

1. THE Core Service SHALL maintain a Profile derived from Memory Records about the Owner's identity, activities, likes, and dislikes.
2. THE Core Service SHALL include the current Profile in the context of every reply.
3. WHEN the Owner asks what Mellow knows about them, THE Core Service SHALL answer using the Profile and cite supporting Memory Records.
4. WHEN a Memory Record that informs the Profile is corrected or forgotten, THE Core Service SHALL update the Profile.

### Requirement 7: Pause and resume a topic

**User Story:** As the Owner, I want to pause a topic without deleting it, so that Mellow stops raising it until I resume it.

#### Acceptance Criteria

1. WHEN the Owner requests that a topic be paused, THE Core Service SHALL exclude matching Memory Records from proactive mentions while retaining them.
2. WHILE a topic is paused, THE Core Service SHALL use matching Memory Records to answer a direct Owner question about that topic.
3. WHEN the Owner requests that a topic be resumed, THE Core Service SHALL restore matching Memory Records to proactive-mention eligibility.

### Requirement 8: Quota tracking and offline mode

**User Story:** As the Owner, I want Mellow to manage free-tier limits and continue working without internet access, so that a provider limit does not stop the assistant.

#### Acceptance Criteria

1. THE Provider Layer SHALL track request and token usage against each configured provider's known limits.
2. WHEN usage approaches a provider limit, THE Provider Layer SHALL route subsequent requests to the next configured provider.
3. WHILE no Hosted Model is reachable, THE Provider Layer SHALL route requests to configured Local Models.
4. WHILE only Local Models are available, THE Core Service SHALL tell the Owner that capabilities are reduced.
