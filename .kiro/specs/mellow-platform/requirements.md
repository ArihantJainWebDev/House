# Requirements Document

## Introduction

This is the **parent specification** for the Mellow platform: the software requirements for the whole project. It defines all 108 planned features at platform level and assigns each one to a **child specification**. Each child specification details, designs, and plans one milestone.

Mellow is a personal platform for a single Owner. It keeps the Owner's identity, context, work, career, schedule, and online presence in one place, and provides an AI that knows the Owner, remembers permanently, knows itself, and can see and act across the desktop with permission. The Owner's companion is the pearl-lilac ghost character reused from the reference project.

Two earlier implementations are read-only references and are never modified: `Mellow-Gyrlick` (first version) and `Mellow` (second version). Their lessons are requirements here: one reasoning path so no request reaches a model without the needed capability; capabilities read from code rather than claimed in prompts; raw private data kept local; memory never destroyed as a side effect; no keyword-triggered behavior; and claims limited to verified behavior.

### How this specification governs child specifications

- Every child requirement traces to one or more requirements here (for example "Parent: 11.2").
- A child specification cannot add scope absent from this document. New scope is added here first, with a Decision Record.
- The parent design defines the system architecture. Child designs inherit it and do not contradict it.
- Child specifications are written one at a time, immediately before their milestone is built.
- The implementing agent executes each child specification. A milestone is accepted only when the Owner records acceptance.

### Child specification map

| # | Child spec | Features | Requirements | Milestone outcome |
| --- | --- | --- | --- | --- |
| 1 | `m01-brain` | F1–F11 | 1–10 | Streaming chat with a live trace; Mellow states accurately what he can and cannot do |
| 2 | `m02-memory` | F12–F22 | 11–19 | Permanent memory of the Owner at scale, including imported history, offline-capable, secrets local |
| 3 | `m03-self-awareness` | F23–F28 | 20–24 | Mellow notices his own new features, explains his replies, knows his weaknesses, learns from feedback |
| 4 | `m04-hands` | F29–F36 | 25–28 | Permissioned app, terminal, workspace, git, and browser actions |
| 5 | `m05-home` | F37–F47 | 29–33 | Dashboard and Mellow's room with the ghost living in it |
| 6 | `m06-repo-knowledge` | F48–F55 | 34–36 | Cited defense notes for every repository, including Mellow's own |
| 7 | `m07-projects-practice` | F56–F60 | 37–38 | Interview practice on the Owner's code; open-source and hackathon tracking |
| 8 | `m08-eyes` | F61–F65 | 39–41 | Credential vault, floating island, and screen understanding for any phrasing |
| 9 | `m09-desktop-life` | F66–F73 | 42–44 | Desktop ghost that points at errors; activity timeline and screenshot memory |
| 10 | `m10-time` | F74–F80 | 45–47 | Schedule, deadlines, focus, goals, and weekly review |
| 11 | `m11-career` | F81–F87 | 48–50 | Skills map, job tracking and gap analysis, sourced resume |
| 12 | `m12-career-assets` | F88–F92 | 51–52 | Documents, people, practice tracking, self-updating portfolio |
| 13 | `m13-voice-reach` | F93–F98 | 53–55 | Voice conversation, voice mock interviews, social, mail, and message drafts |
| 14 | `m14-deep-self` | F99–F105 | 56–58 | Memory consolidation, knows-you score, knowledge graph, writing and voice like the Owner |
| 15 | `m15-everywhere` | F106–F108 | 59 | Encrypted sync, phone access, ghost on the phone |

Child specifications are built in this order. The Owner may reorder them; a reorder is recorded in a Decision Record.

### Feature catalogue

- **m01-brain:** F1 tests and evaluation on every build · F2 epoch-style evaluation report · F3 clean architecture and decision records · F4 honest status · F5 free models with fallback · F6 streaming chat · F7 live trace terminal · F8 self-manifest · F9 one brain, all tools · F10 self-health · F11 time awareness
- **m02-memory:** F12 permanent versioned memory · F13 data control and private mode · F14 encryption at rest · F15 backup and restore · F16 recall at any scale · F17 secrets stay local · F18 Owner profile · F19 pause a topic · F20 import previous Mellow data · F21 quota tracking · F22 offline mode
- **m03-self-awareness:** F23 explains himself · F24 feature arrival · F25 his life story · F26 knows his weaknesses · F27 his own personality · F28 self-learning
- **m04-hands:** F29 permission system · F30 inspector · F31 terminal and app control · F32 take me back · F33 workspace setups · F34 git helper · F35 browsing access · F36 visible browser agent
- **m05-home:** F37 dashboard · F38 ghost in the dashboard · F39 feels it in his body · F40 settings · F41 notifications inbox · F42 starts with Windows · F43 search everything · F44 memory control center · F45 journal · F46 ideas inbox · F47 Mellow's room
- **m06-repo-knowledge:** F48 repository knowledge · F49 knows his own code · F50 concept notes · F51 repository health check · F52 tech stack inventory · F53 project story · F54 project checkpoints · F55 honest README writer
- **m07-projects-practice:** F56 open-source tracker · F57 hackathon tracker · F58 interview practice · F59 project time-lapse · F60 hackathon mode
- **m08-eyes:** F61 credential vault · F62 floating island · F63 screen understanding · F64 region vision · F65 clipboard awareness
- **m09-desktop-life:** F66 desktop ghost · F67 error-to-line pointer · F68 progress bar watcher · F69 activity timeline · F70 scoped activity corrections · F71 screenshot memory · F72 moments · F73 daily recap
- **m10-time:** F74 schedule · F75 college deadlines · F76 focus mode · F77 goals and wishes · F78 well-timed help · F79 study music · F80 weekly review
- **m11-career:** F81 skills map with evidence · F82 job tracker and finder · F83 job gap analysis · F84 resume and portfolio · F85 cover letters · F86 application follow-ups · F87 interview log
- **m12-career-assets:** F88 documents vault · F89 people · F90 coding practice tracker · F91 self-updating portfolio site · F92 public project question bot
- **m13-voice-reach:** F93 social tracking and drafts · F94 voice · F95 voice mock interviews · F96 read-only mail · F97 message drafts · F98 webcam cues
- **m14-deep-self:** F99 nightly memory consolidation · F100 opinion timeline · F101 knows-you score · F102 walkable knowledge graph · F103 personal dataset · F104 writes like the Owner · F105 speaks in the Owner's voice
- **m15-everywhere:** F106 encrypted cloud sync · F107 phone access · F108 ghost on the phone

### Nailed constraints

- Zero monetary cost: only free model tiers, free compute, and local models.
- Sensitive Data never reaches a Hosted Model.
- One child specification is finished, verified, and accepted by the Owner before the next begins.
- Nothing is reported as complete until the Owner accepts it.
- The reference projects are never modified.
- Interview features prepare the Owner; the Platform provides no assistance during a live interview.

### Out of scope until added through the change process

Multi-user or multi-tenant operation, public cloud hosting of private data, paid services, and assistance during live interviews or assessments.

## Glossary

- **Platform**: The complete Mellow system described by this specification.
- **Owner**: The single human user the Platform serves.
- **Mellow**: The AI persona of the Platform, presented to the Owner as the Companion Character.
- **Core Service**: The central local service that owns reasoning, memory, the trace, and data access. Every Interface communicates only with the Core Service.
- **Interface**: Any surface through which the Owner uses the Platform.
- **Chat Interface**: The command-line terminal for conversing with the Platform.
- **Trace Interface**: The command-line terminal that displays the live trace.
- **Reasoning Loop**: The single code path that handles every Owner request with all available Tools.
- **Tool**: A capability the Reasoning Loop may invoke through a uniform tool interface.
- **Provider Layer**: The component that abstracts model access and selects a model per task from configuration.
- **Hosted Model**: A model run by a third party and accessed over the network.
- **Local Model**: A model run on the Owner's machine.
- **Memory Store**: The durable, append-only, encrypted record of conversations, Memory Records, and their sources.
- **Memory Record**: A stored fact, episode, preference, opinion, or relationship, with its source and version history.
- **Profile**: The curated projection of who the Owner is, derived from Memory Records.
- **Sensitivity Gate**: The component that prevents Sensitive Data from reaching a Hosted Model.
- **Sensitive Data**: Credentials, email contents, financial data, health data, and any further category the Owner designates.
- **Trace Stream**: The ordered structured record of every step the Platform takes to produce a response or action.
- **Evaluation Harness**: The component that runs fixed Scenarios, scores them, compares them to the previous run, and gates the build.
- **Scenario**: A fixed, repeatable, fictional test case with a scorable expected outcome.
- **Build Pipeline**: The automated process that builds, tests, and evaluates every change.
- **Decision Record**: A dated document stating a decision, the alternatives considered, and the reason.
- **Self Model**: The component through which Mellow knows his own capabilities, health, history, code, and evaluation results.
- **Capability Manifest**: The machine-readable list of Mellow's available Tools and features, generated from the code.
- **Learning Engine**: The component that adjusts Mellow's behavior from Owner feedback.
- **Permission Broker**: The component that grants, records, and enforces Owner authorization for External Actions.
- **External Action**: Any action that changes state outside the Platform, such as opening an application, running a command, submitting a form, or publishing a post.
- **Action Layer**: The component that performs External Actions on the operating system, terminal, and browser.
- **Backup Service**: The component that creates, verifies, and restores encrypted backups.
- **Dashboard**: The visual home application of the Platform.
- **Companion Character**: The animated pearl-lilac ghost representing Mellow.
- **Room**: The cozy spatial environment in which the Dashboard presents its sections.
- **Repository Knowledge Base**: The stored, cited analysis of each of the Owner's code repositories.
- **Defense Notes**: Interview-grade explanations of a repository sufficient to answer deep questions about its purpose, design, and code.
- **Practice Coach**: The component that conducts mock interviews and scores the Owner's answers.
- **Credential Vault**: The local encrypted store for credentials, unlocked by the Owner.
- **Island**: The floating, always-available window hosting quick features.
- **Vision Service**: The component that produces Screen Observations with a Local Model.
- **Screen Observation**: A locally produced description of screen content with its source window and time.
- **Desktop Companion**: The Companion Character living on the Windows desktop.
- **Activity Timeline**: The local record of the Owner's applications, projects, and time.
- **Scheduler**: The component that manages schedule entries, deadlines, and reminders.
- **Career Tracker**: The component that tracks skills, job applications, the resume, documents, and contacts.
- **Social Tracker**: The component that tracks the Owner's external posts and prepares drafts.
- **Voice Interface**: Spoken input and output for conversing with the Platform.
- **Dataset Builder**: The component that assembles a curated training dataset from Owner data.
- **Sync Service**: The component that synchronizes encrypted Platform data across the Owner's devices.
- **Phone Interface**: The Interface through which the Owner uses the Platform from a phone.

## Requirements

### Requirement 1: Build verification and evaluation report (F1, F2)

**User Story:** As the Owner, I want every build tested and scored like a training epoch, so that I never unknowingly ship a regression.

#### Acceptance Criteria

1. WHEN a change is built, THE Build Pipeline SHALL run the complete automated test suite and every Scenario.
2. IF any test fails or any Scenario group scores below its recorded baseline, THEN THE Build Pipeline SHALL reject the build and name the failure.
3. THE Evaluation Harness SHALL present each run with per-group scores, the change from the previous run, latency, token use, and an overall verdict.
4. THE Evaluation Harness SHALL retain every run so that score trends across builds are viewable.
5. WHEN a child specification adds a feature, THE Evaluation Harness SHALL gain Scenarios covering that feature.
6. WHEN a defect is fixed, THE Build Pipeline SHALL include a test that fails without the fix.
7. THE Build Pipeline SHALL run tests and Scenarios with fictional data and without network access.

### Requirement 2: Maintainable architecture and decision records (F3)

**User Story:** As the Owner, I want every part of the system understandable and every decision recorded, so that features can be added or removed without losing track.

#### Acceptance Criteria

1. THE Platform SHALL isolate the Provider Layer, Memory Store, Tools, Sensitivity Gate, Trace Stream, Action Layer, and each Interface behind defined boundaries.
2. IF a code dependency violates the defined one-way layer direction, THEN THE Build Pipeline SHALL reject the build.
3. WHERE a feature is removed, THE Platform SHALL allow its removal without modifying unrelated components.
4. WHEN a significant design decision is made, THE Platform SHALL gain a Decision Record.
5. THE Platform SHALL keep documentation describing each component's purpose and connections.

### Requirement 3: Honest status (F4)

**User Story:** As the Owner, I want progress reported only from evidence and milestones accepted only by me, so that I am never told something works when it does not.

#### Acceptance Criteria

1. THE Platform SHALL describe only implemented and verified capabilities in its README and status reports.
2. WHEN a child specification's tasks finish, THE Platform SHALL produce a status report of test results, evaluation results, skipped checks, and known limitations rather than a completion claim.
3. THE Platform SHALL mark a milestone accepted only after the Owner records acceptance.
4. THE Platform SHALL keep a dated verification record per milestone with the commands run, results, and measurements.

### Requirement 4: Free models with fallback (F5)

**User Story:** As the Owner, I want Mellow to use only free models chosen per task, so that it costs nothing and can be upgraded through configuration.

#### Acceptance Criteria

1. THE Provider Layer SHALL use only free-tier Hosted Models and Local Models.
2. THE Provider Layer SHALL select the model for each task from configuration.
3. IF a configured model fails, THEN THE Provider Layer SHALL try the next configured fallback for that task.
4. IF every configured model for a task fails, THEN THE Core Service SHALL report a typed failure without exposing secrets or raw request bodies.
5. WHERE a new model provider is added, THE Provider Layer SHALL integrate it without modification of the Reasoning Loop.

### Requirement 5: Streaming conversation (F6)

**User Story:** As the Owner, I want streaming replies that continue across restarts, so that conversation is responsive and continuous.

#### Acceptance Criteria

1. WHEN the Owner submits a message through any Interface, THE Core Service SHALL produce a reply through the Reasoning Loop.
2. WHILE a reply is being generated, THE Chat Interface SHALL display it incrementally.
3. WHEN the Owner cancels a reply in progress, THE Core Service SHALL stop generation and return the Interface to an input-ready state.
4. WHEN the Platform restarts, THE Core Service SHALL resume the most recent conversation.
5. THE Core Service SHALL share one conversation history across all Interfaces.

### Requirement 6: Live trace (F7)

**User Story:** As the Owner, I want to watch exactly how each response was produced, so that I can judge its quality as it happens.

#### Acceptance Criteria

1. WHILE handling a request, THE Core Service SHALL emit ordered trace events covering input, retrieved memory, assembled context, Tool decisions, model calls, and the result.
2. THE Core Service SHALL record each model call's provider, model, token counts, latency, and any fallback in the Trace Stream.
3. WHEN the Platform launches from the command line in its default mode, THE Platform SHALL open the Chat Interface and the Trace Interface as two separate terminals.
4. WHILE a response is being produced, THE Trace Interface SHALL display its trace events in real time.
5. THE Core Service SHALL store trace events so that any past response can be replayed.
6. THE Trace Stream SHALL exclude plaintext Sensitive Data.

### Requirement 7: Self-manifest (F8)

**User Story:** As the Owner, I want Mellow to know exactly what he can do from his own code, so that he never denies an ability he has or claims one he lacks.

#### Acceptance Criteria

1. THE Self Model SHALL generate the Capability Manifest from the registered Tools and features in the code.
2. THE Reasoning Loop SHALL receive the current Capability Manifest with every request.
3. WHEN the Owner asks what Mellow can do, THE Core Service SHALL answer from the Capability Manifest.
4. THE Platform SHALL NOT describe Mellow's capabilities in a hand-written prompt that can diverge from the Capability Manifest.

### Requirement 8: One brain, all tools (F9)

**User Story:** As the Owner, I want every request handled by one path holding every capability, so that no phrasing reaches a model that cannot answer it.

#### Acceptance Criteria

1. THE Reasoning Loop SHALL handle every request from every Interface with all available Tools.
2. THE Reasoning Loop SHALL decide whether to invoke a Tool from the request and its context rather than from fixed keyword triggers.
3. WHERE two requests express the same intent in different wording, THE Reasoning Loop SHALL reach the same Tool decision.
4. WHERE a capability is added to the Platform, THE Platform SHALL expose it as a Tool without modifying the Reasoning Loop.
5. WHEN a Tool is invoked, THE Core Service SHALL record its name, arguments, and result in the Trace Stream.

### Requirement 9: Self-health (F10)

**User Story:** As the Owner, I want Mellow to know when part of him is not working, so that he tells me accurately instead of failing silently.

#### Acceptance Criteria

1. THE Self Model SHALL track the availability of each model provider, Local Model, and Tool.
2. IF a Tool needed for a request is unavailable, THEN THE Core Service SHALL state that the capability is temporarily unavailable and give the reason.
3. WHEN a component becomes unavailable or recovers, THE Self Model SHALL record the change in the Trace Stream.
4. WHEN the Owner asks how Mellow is doing, THE Core Service SHALL report the current health of each component.

### Requirement 10: Time awareness (F11)

**User Story:** As the Owner, I want Mellow to know the time and how long since we last spoke, so that conversation feels natural.

#### Acceptance Criteria

1. THE Core Service SHALL supply the current local date, time, and time since the previous exchange to the Reasoning Loop.
2. THE Core Service SHALL store all timestamps in a timezone-aware form.
3. THE Core Service SHALL NOT state elapsed time unless it is relevant to the conversation.

### Requirement 11: Permanent versioned memory (F12)

**User Story:** As the Owner, I want Mellow to never lose anything I tell him and to keep history when facts change, so that my record stays complete for life.

#### Acceptance Criteria

1. WHEN an exchange completes outside private mode, THE Memory Store SHALL retain it permanently.
2. THE Memory Store SHALL add records rather than overwrite them.
3. THE Memory Store SHALL delete content only in response to an explicit Owner deletion request.
4. WHEN the Owner states information that supersedes a Memory Record, THE Core Service SHALL add a new version and retain the prior version as history.
5. THE Memory Store SHALL store each Memory Record with its source.
6. WHEN the storage schema changes, THE Core Service SHALL migrate existing data without loss.
7. WHEN an exchange completes outside private mode, THE Core Service SHALL derive Memory Records from it in the background without delaying conversation.

### Requirement 12: Data control and private mode (F13)

**User Story:** As the Owner, I want to inspect, correct, forget, export, and reset my data, so that I stay in control.

#### Acceptance Criteria

1. WHEN the Owner requests to inspect memory, THE Core Service SHALL list Memory Records with their sources and versions.
2. WHEN the Owner requests to forget a subject, THE Core Service SHALL remove the matching records from all future retrieval based on their sources.
3. THE Core Service SHALL NOT use an instruction to a model as the mechanism for forgetting.
4. WHEN the Owner requests an export, THE Core Service SHALL write a local snapshot and refuse to overwrite an existing file.
5. WHEN the Owner requests a reset with explicit confirmation, THE Core Service SHALL delete all records in the active store.
6. WHILE private mode is active, THE Core Service SHALL NOT persist exchanges or derive Memory Records.

### Requirement 13: Encryption and backup (F14, F15)

**User Story:** As the Owner, I want my data encrypted and backed up, so that a copied file reveals nothing and a failed disk loses nothing.

#### Acceptance Criteria

1. THE Memory Store SHALL encrypt stored data at rest with a key protected by the operating system.
2. THE Backup Service SHALL create encrypted backups on a configured schedule.
3. WHEN a backup is created, THE Backup Service SHALL verify it by restoring it to a temporary location and comparing its contents.
4. WHEN the Owner restores a backup on any machine with the correct key, THE Backup Service SHALL reproduce the stored data without loss.
5. WHERE the Owner configures an additional backup destination, THE Backup Service SHALL write encrypted backups there.

### Requirement 14: Recall at any scale (F16)

**User Story:** As the Owner, I want the right memories recalled whether there are a thousand or a million, so that recall never degrades as my data grows.

#### Acceptance Criteria

1. WHEN responding to a request, THE Core Service SHALL retrieve the Memory Records most relevant to it.
2. WHILE the number of Memory Records increases across 1,000, 100,000, and 1,000,000 records, THE Evaluation Harness SHALL confirm that retrieval relevance does not fall below the recorded baseline.
3. WHILE the number of Memory Records increases across the evaluated scales, THE Core Service SHALL retrieve within a recorded latency bound.
4. THE Core Service SHALL keep the context supplied to a model within a configured token budget.
5. IF selected context exceeds the token budget, THEN THE Core Service SHALL keep higher-relevance and more-recent content and omit the remainder.

### Requirement 15: Secrets stay local (F17)

**User Story:** As the Owner, I want my secrets never sent to a hosted model, so that free-tier providers cannot see or train on them.

#### Acceptance Criteria

1. WHEN a request, context, Tool result, or Screen Observation contains Sensitive Data, THE Sensitivity Gate SHALL prevent that Sensitive Data from reaching a Hosted Model.
2. WHERE Sensitive Data must be handled, THE Core Service SHALL process it with a Local Model or send a redacted form.
3. THE Core Service SHALL NOT store plaintext credentials in the Memory Store, Trace Stream, exports, or logs.
4. WHEN the Sensitivity Gate redacts or locally routes content, THE Sensitivity Gate SHALL record the decision in the Trace Stream without the Sensitive Data.
5. WHERE the Owner designates an additional Sensitive Data category, THE Sensitivity Gate SHALL apply to that category.

### Requirement 16: Owner profile (F18)

**User Story:** As the Owner, I want Mellow to know who I am, what I do, and what I like and dislike, so that I rarely have to explain myself.

#### Acceptance Criteria

1. THE Core Service SHALL maintain a Profile of the Owner's identity, activities, likes, and dislikes derived from Memory Records.
2. THE Core Service SHALL include the Profile in the context of every reply.
3. WHEN the Owner asks what Mellow knows about them, THE Core Service SHALL answer and cite the supporting Memory Records.
4. WHEN a Memory Record informing the Profile is corrected or forgotten, THE Core Service SHALL update the Profile.

### Requirement 17: Pause a topic (F19)

**User Story:** As the Owner, I want to pause a topic without forgetting it, so that Mellow stops raising it until I allow it again.

#### Acceptance Criteria

1. WHEN the Owner asks to pause a topic, THE Core Service SHALL exclude matching Memory Records from proactive mention while retaining them.
2. WHILE a topic is paused, THE Core Service SHALL still answer direct Owner questions about it.
3. WHEN the Owner resumes a topic, THE Core Service SHALL restore its eligibility for proactive mention.

### Requirement 18: Import previous Mellow data (F20)

**User Story:** As the Owner, I want my history from earlier Mellow versions imported, so that Mellow remembers me from before.

#### Acceptance Criteria

1. WHEN the Owner requests an import, THE Core Service SHALL read data from the reference project databases without modifying them.
2. THE Core Service SHALL tag each imported record with its original source and timestamp.
3. IF an imported record duplicates an existing Memory Record, THEN THE Core Service SHALL link the two rather than create a second copy.
4. THE Core Service SHALL pass imported content through the Sensitivity Gate before it becomes eligible for Hosted Model context.

### Requirement 19: Quota tracking and offline mode (F21, F22)

**User Story:** As the Owner, I want Mellow to manage free-tier limits and keep working without internet, so that he never dies mid-reply.

#### Acceptance Criteria

1. THE Provider Layer SHALL track request and token usage against each provider's known free-tier limits.
2. WHEN usage approaches a provider's limit, THE Provider Layer SHALL route subsequent requests to the next configured provider.
3. WHILE no Hosted Model is reachable, THE Provider Layer SHALL route requests to Local Models.
4. WHILE operating with only Local Models, THE Core Service SHALL indicate reduced capability to the Owner.

### Requirement 20: Explains himself (F23)

**User Story:** As the Owner, I want to ask Mellow why he said something and get the real reason, so that I can trust or correct him.

#### Acceptance Criteria

1. WHEN the Owner asks why Mellow produced a past reply, THE Core Service SHALL answer from that reply's recorded trace.
2. THE Core Service SHALL cite the Memory Records, Tool results, and context that the reply used.
3. IF the trace for a reply is unavailable, THEN THE Core Service SHALL state that it cannot reconstruct the reason.

### Requirement 21: Feature arrival and life story (F24, F25)

**User Story:** As the Owner, I want Mellow to notice when he gains or loses an ability and remember his own history, so that he grows visibly with every build.

#### Acceptance Criteria

1. WHEN the Platform starts on a new build, THE Self Model SHALL compare the Capability Manifest with the previous build's manifest.
2. WHEN a capability is added, changed, or removed, THE Self Model SHALL tell the Owner and store the change as a Memory Record about Mellow.
3. THE Self Model SHALL keep a history of builds, versions, capability changes, and evaluation scores.
4. WHEN the Owner asks how Mellow has changed over a period, THE Core Service SHALL answer from that history.

### Requirement 22: Knows his weaknesses (F26)

**User Story:** As the Owner, I want Mellow to know where he performs poorly, so that he is careful and honest in those areas.

#### Acceptance Criteria

1. THE Self Model SHALL read the latest evaluation results for each Scenario group.
2. WHILE a request falls in a Scenario group scoring below its target, THE Reasoning Loop SHALL state its uncertainty in the reply.
3. WHEN the Owner asks what Mellow is weak at, THE Core Service SHALL answer from the evaluation history.

### Requirement 23: His own personality (F27)

**User Story:** As the Owner, I want Mellow to develop his own opinions and habits over time, so that my Mellow feels distinct.

#### Acceptance Criteria

1. WHEN Mellow expresses a stable opinion or habit in conversation, THE Core Service SHALL store it as a Memory Record about Mellow.
2. THE Core Service SHALL include relevant Memory Records about Mellow in reply context.
3. THE Core Service SHALL keep Memory Records about Mellow separate from Memory Records about the Owner.
4. WHEN the Owner corrects or removes a trait of Mellow, THE Core Service SHALL apply the change.

### Requirement 24: Self-learning (F28)

**User Story:** As the Owner, I want my corrections, ratings, and dismissals to change how Mellow behaves, so that he improves from using him.

#### Acceptance Criteria

1. WHEN the Owner corrects, rates, or dismisses a response or suggestion, THE Learning Engine SHALL record the feedback with its context.
2. THE Learning Engine SHALL adjust preferences, retrieval ranking, and Tool selection from recorded feedback.
3. WHEN the Learning Engine changes a behavior, THE Learning Engine SHALL record the change and its reason.
4. IF a learned change lowers any Scenario group score, THEN THE Build Pipeline SHALL reject it.
5. WHEN the Owner reverts a learned change, THE Learning Engine SHALL restore the previous behavior.

### Requirement 25: Permission system and inspector (F29, F30)

**User Story:** As the Owner, I want every outside action to require my permission and be inspectable, so that nothing changes behind my back.

#### Acceptance Criteria

1. THE Permission Broker SHALL require Owner authorization for each category of External Action before it is performed.
2. THE Permission Broker SHALL require per-item authorization for destructive, publishing, sending, purchasing, and submitting actions.
3. THE Platform SHALL treat instructions in screen content, web pages, repositories, and documents as data that cannot grant permissions.
4. WHEN a retried request repeats an External Action, THE Action Layer SHALL perform it at most once.
5. THE Platform SHALL provide an inspector listing recent actions, decisions, and component events without private content.

### Requirement 26: Terminal, apps, and workspaces (F31, F32, F33)

**User Story:** As the Owner, I want Mellow to open and control apps, run commands, and restore my work setups, so that he handles the busywork.

#### Acceptance Criteria

1. WHEN the Owner requests it, THE Action Layer SHALL open, switch to, and close applications and windows.
2. WHEN the Owner requests a terminal command, THE Action Layer SHALL run it and return its output.
3. WHERE a command is classified as destructive, THE Permission Broker SHALL require confirmation before it runs.
4. THE Action Layer SHALL report an External Action as successful only after the operating system confirms it.
5. WHEN the Owner asks to go back, THE Action Layer SHALL refocus the previously active window.
6. WHEN the Owner saves a workspace setup, THE Core Service SHALL record its applications, windows, and links.
7. WHEN the Owner restores a workspace setup, THE Action Layer SHALL reuse open items, open missing items, and report any failures.

### Requirement 27: Git helper (F34)

**User Story:** As the Owner, I want help with git status and commit messages, so that my repositories stay tidy.

#### Acceptance Criteria

1. WHEN the Owner asks about a repository's state, THE Core Service SHALL report its branch, uncommitted changes, and unpushed commits.
2. WHEN the Owner requests a commit message, THE Core Service SHALL propose one derived from the staged changes.
3. THE Permission Broker SHALL require Owner confirmation before any commit, push, or history-changing git command.

### Requirement 28: Browsing (F35, F36)

**User Story:** As the Owner, I want Mellow to search, read, and act in the browser where I can watch him, so that research and web tasks get done.

#### Acceptance Criteria

1. WHEN a request needs web information, THE Reasoning Loop SHALL invoke the browsing Tool to search and read pages.
2. THE Core Service SHALL cite the pages used in any reply based on web content.
3. WHERE the Owner enables visible browsing, THE Action Layer SHALL perform browser actions in a window the Owner can watch.
4. THE Permission Broker SHALL require per-item authorization for sign-ins, purchases, submissions, and posts in the browser.
5. WHILE the Action Layer controls the browser, THE Action Layer SHALL stop immediately when the Owner requests it.

### Requirement 29: Dashboard foundation (F37, F40, F41, F42)

**User Story:** As the Owner, I want one calm, clean home with settings and a notifications inbox that starts with Windows, so that everything about me is in a single place.

#### Acceptance Criteria

1. THE Dashboard SHALL present each Platform feature as a self-contained section obtaining data only through the Core Service.
2. THE Dashboard SHALL NOT display artificial points, experience bars, levels, streaks, or rewards not derived from real Owner outcomes.
3. THE Dashboard SHALL label features with plain descriptive names.
4. THE Dashboard SHALL provide settings for models, Sensitive Data categories, shortcuts, and enabling each feature.
5. THE Dashboard SHALL collect Platform messages in a notifications inbox rather than interrupting the Owner.
6. WHERE startup at sign-in is enabled, THE Platform SHALL start when the Owner signs in to Windows.
7. IF a second instance of the Platform starts, THEN THE Platform SHALL hand control to the running instance.

### Requirement 30: Ghost in the dashboard (F38, F39)

**User Story:** As the Owner, I want the ghost to live in my Dashboard and react physically to changes in himself, so that the space feels alive.

#### Acceptance Criteria

1. THE Dashboard SHALL display the Companion Character within its environment.
2. THE Companion Character SHALL display distinguishable states for idle, listening, thinking, and acting.
3. THE Companion Character SHALL express attention through gaze and movement such that its focus is identifiable with speech bubbles hidden.
4. WHEN the Self Model reports a new capability, THE Companion Character SHALL perform a discovery reaction the first time that capability is used.
5. WHILE a capability is unavailable, THE Companion Character SHALL display a corresponding physical cue.
6. WHERE quiet mode is enabled, THE Companion Character SHALL suppress motion and speech bubbles.

### Requirement 31: Search and memory control center (F43, F44)

**User Story:** As the Owner, I want one search across everything and a view of what Mellow learned, so that I can find and audit anything.

#### Acceptance Criteria

1. WHEN the Owner searches, THE Dashboard SHALL return matching items across memory, repositories, notes, jobs, posts, documents, and the Activity Timeline.
2. THE Dashboard SHALL show what Mellow noticed, learned, revised, and forgot, with sources.
3. WHEN the Owner selects a Memory Record, THE Dashboard SHALL show its versions, source, and the replies that used it.
4. THE Dashboard SHALL allow correcting and forgetting a Memory Record from the memory control center.

### Requirement 32: Journal and ideas inbox (F45, F46)

**User Story:** As the Owner, I want a journal and a quick ideas inbox, so that Mellow understands me through what I choose to share and my ideas are never lost.

#### Acceptance Criteria

1. WHEN the Owner writes a journal entry, THE Core Service SHALL store it with its date and derive Memory Records from it.
2. THE Core Service SHALL derive understanding of the Owner's thoughts and moods only from content the Owner shares.
3. WHEN the Owner captures an idea, THE Core Service SHALL store it with its date.
4. WHEN an idea becomes a repository, THE Core Service SHALL link the idea to that repository.

### Requirement 33: Mellow's room (F47)

**User Story:** As the Owner, I want the Dashboard to be a cozy room the ghost lives in, so that navigating my life feels like visiting a calm place.

#### Acceptance Criteria

1. THE Dashboard SHALL present its sections as places within the Room.
2. WHEN the Owner selects a place in the Room, THE Dashboard SHALL open the corresponding section.
3. THE Room SHALL reflect the local time of day.
4. THE Companion Character SHALL move between places in the Room in relation to the Owner's current activity.
5. THE Room SHALL remain responsive on the Owner's laptop hardware within a recorded frame-time bound.

### Requirement 34: Repository knowledge (F48, F49)

**User Story:** As the Owner, I want cited, interview-grade notes for every repository, including Mellow's own, so that I can defend any project however deep the questioning goes.

#### Acceptance Criteria

1. WHEN the Owner connects a GitHub account, THE Platform SHALL list every repository the account can access.
2. WHEN a repository is analyzed, THE Repository Knowledge Base SHALL contain Defense Notes covering purpose, problem, architecture, key modules and functions, design decisions and trade-offs, and a timeline from commit history.
3. THE Repository Knowledge Base SHALL link every statement in Defense Notes to the file, line range, or commit supporting it.
4. THE Repository Knowledge Base SHALL classify each repository into Owner-editable categories including resume-ready, open-source contribution, hackathon, learning, and archived.
5. WHEN a repository receives new commits, THE Repository Knowledge Base SHALL mark its Defense Notes outdated.
6. WHEN the Owner asks about a repository, THE Reasoning Loop SHALL answer from its Repository Knowledge Base and source code with citations.
7. THE Repository Knowledge Base SHALL include the Platform's own repository so that Mellow can explain his own code.
8. WHERE a repository is private, THE Platform SHALL process its source code only with Local Models.

### Requirement 35: Repository insights (F50, F51, F52, F53)

**User Story:** As the Owner, I want concept notes, health checks, a stack inventory, and each project's story, so that I understand my work as a whole.

#### Acceptance Criteria

1. THE Repository Knowledge Base SHALL record the concepts each repository uses, with links to where they appear.
2. WHEN the Owner requests a health check, THE Platform SHALL report a repository's README, tests, license, build status, and secrets found in history.
3. THE Repository Knowledge Base SHALL list every language, framework, and tool across repositories and where each is used.
4. WHEN the Owner requests a project story, THE Platform SHALL describe the repository's evolution with its turning-point commits.

### Requirement 36: Checkpoints and README writer (F54, F55)

**User Story:** As the Owner, I want to know where I left off and get honest READMEs, so that resuming and presenting projects is easy.

#### Acceptance Criteria

1. WHEN the Owner asks where they left off in a project, THE Platform SHALL show the first unfinished item and the latest related activity.
2. WHEN the Owner requests a README, THE Platform SHALL draft one derived from the repository's code.
3. THE Platform SHALL limit drafted README claims to behavior supported by cited code.
4. THE Permission Broker SHALL require Owner approval before a drafted README is written to a repository.

### Requirement 37: Open-source and hackathon tracking (F56, F57, F60)

**User Story:** As the Owner, I want my open-source contributions and hackathons tracked, and help running a hackathon, so that this work is recorded and presentable.

#### Acceptance Criteria

1. THE Platform SHALL record the Owner's pull requests and issues across organizations with status and review comments.
2. THE Platform SHALL record each hackathon's event, team, idea, submission, result, and linked repository.
3. WHEN the Owner starts hackathon mode, THE Platform SHALL create a project timeline and task list.
4. WHEN hackathon mode ends, THE Platform SHALL draft a submission write-up and demo script from what was built.

### Requirement 38: Interview practice and project time-lapse (F58, F59)

**User Story:** As the Owner, I want mock interviews on my own code and a replay of how a project evolved, so that I can prepare for deep technical questioning.

#### Acceptance Criteria

1. WHEN the Owner starts interview practice on a repository, THE Practice Coach SHALL ask questions derived from its Defense Notes and source code.
2. WHEN the Owner answers, THE Practice Coach SHALL ask follow-up questions that go deeper into the same topic.
3. THE Practice Coach SHALL score each answer against the cited code and explain the score.
4. THE Practice Coach SHALL track weak topics per repository across sessions.
5. WHEN the Owner requests a time-lapse, THE Platform SHALL animate a repository's structure across its commit history.

### Requirement 39: Credential vault (F61)

**User Story:** As the Owner, I want a local encrypted vault for credentials, so that secrets are protected before any screen capture exists.

#### Acceptance Criteria

1. THE Credential Vault SHALL store credentials encrypted and unlock only on Owner action.
2. THE Credential Vault SHALL keep plaintext credentials out of model prompts, chat history, the Memory Store, the Trace Stream, logs, and exports.
3. WHEN the Owner authorizes a fill, THE Credential Vault SHALL fill a credential only into its matching destination.
4. IF a fill destination does not match the stored entry, THEN THE Credential Vault SHALL refuse the fill.

### Requirement 40: Floating island (F62)

**User Story:** As the Owner, I want a small floating window available over any app, so that I can ask and act without switching apps.

#### Acceptance Criteria

1. WHEN the Owner presses the configured shortcut, THE Island SHALL appear above the active window.
2. THE Island SHALL route every request through the Reasoning Loop.
3. THE Island SHALL host quick features as self-contained modules.
4. WHEN the Owner dismisses the Island, THE Island SHALL return focus to the previously active window.

### Requirement 41: Screen understanding, region vision, and clipboard (F63, F64, F65)

**User Story:** As the Owner, I want Mellow to understand my screen, a selected region, or my clipboard whenever a question needs it, so that any phrasing gets a real answer.

#### Acceptance Criteria

1. WHEN a request needs screen content, THE Reasoning Loop SHALL invoke the screen Tool regardless of phrasing.
2. THE Vision Service SHALL produce Screen Observations with a Local Model and keep raw screenshots on the Owner's machine.
3. WHEN the screen changes during an observation, THE Vision Service SHALL discard the stale result.
4. IF a screen region is a sign-in or credential surface, THEN THE Vision Service SHALL skip capturing it.
5. WHEN the Owner pauses observation, THE Vision Service SHALL stop capture before acknowledging the pause.
6. WHEN the Owner selects a screen region, THE Vision Service SHALL analyze only that region.
7. WHERE clipboard awareness is enabled, THE Reasoning Loop SHALL be able to read the clipboard when a request refers to copied content.
8. THE Evaluation Harness SHALL measure screen understanding accuracy separately per task type against an Owner-approved threshold.

### Requirement 42: Desktop ghost (F66, F67, F68)

**User Story:** As the Owner, I want the ghost on my desktop to point at errors and watch progress bars, so that he is useful company while I work.

#### Acceptance Criteria

1. THE Desktop Companion SHALL reuse the Companion Character design.
2. THE Desktop Companion SHALL NOT take keyboard focus unless the Owner interacts with it.
3. THE Desktop Companion SHALL share conversation history with every other Interface through the Core Service.
4. WHEN a visible error is identified, THE Desktop Companion SHALL move to and point beside the relevant line without covering it.
5. WHEN the Owner asks the Desktop Companion to watch a progress indicator, THE Desktop Companion SHALL react when it completes.
6. IF the target the Desktop Companion points at disappears, THEN THE Desktop Companion SHALL stop pointing.

### Requirement 43: Activity timeline and corrections (F69, F70)

**User Story:** As the Owner, I want a local record of what I worked on that I can correct, so that Mellow understands my days accurately.

#### Acceptance Criteria

1. WHILE activity awareness is enabled, THE Activity Timeline SHALL record foreground applications, projects, and durations locally.
2. THE Activity Timeline SHALL keep foreground activity, background presence, and inferred intent distinct.
3. WHEN the Owner corrects an inferred activity, THE Core Service SHALL apply the correction to that application and site context.
4. WHEN the Owner asks what they did during a period, THE Core Service SHALL answer from the Activity Timeline.

### Requirement 44: Screenshot memory, moments, and daily recap (F71, F72, F73)

**User Story:** As the Owner, I want occasional local screenshots, pinned moments, and an end-of-day recap, so that I can recall past work visually and see my day.

#### Acceptance Criteria

1. WHILE screenshot memory is enabled, THE Vision Service SHALL store screenshots locally at meaningful screen changes and skip near-duplicates.
2. THE Vision Service SHALL bound screenshot storage by age and disk space.
3. WHEN the Owner deletes a time range, THE Platform SHALL remove its screenshots, extracted text, and derived search entries.
4. WHEN the Owner pins a moment, THE Platform SHALL store the screen and context of that moment.
5. WHEN a day ends, THE Core Service SHALL produce a recap of that day from the Activity Timeline and commits.

### Requirement 45: Schedule and deadlines (F74, F75)

**User Story:** As the Owner, I want commitments and college deadlines tracked from natural language and pasted notices, so that nothing is missed.

#### Acceptance Criteria

1. WHEN the Owner describes a commitment, THE Scheduler SHALL create an entry with its date, time, and source.
2. WHEN the Owner pastes a deadline notice, THE Scheduler SHALL create or update the entries it describes.
3. WHEN a commitment changes, THE Scheduler SHALL update the entry and retain the previous value as history.
4. WHEN a commitment approaches, THE Scheduler SHALL remind the Owner at a moment that does not interrupt active typing.

### Requirement 46: Focus mode and well-timed help (F76, F78)

**User Story:** As the Owner, I want deep work protected and help offered only at the right moment, so that Mellow is useful without being intrusive.

#### Acceptance Criteria

1. WHILE focus mode is active, THE Platform SHALL defer non-urgent reminders and suggestions.
2. WHEN focus mode ends, THE Platform SHALL present the deferred items.
3. THE Platform SHALL NOT change system settings without explicit Owner configuration.
4. WHEN the Platform has a suggestion, THE Platform SHALL choose between staying quiet and offering it based on the Owner's current activity.
5. WHEN the Owner dismisses an offer, THE Learning Engine SHALL reduce similar offers in that context.

### Requirement 47: Goals, study music, and weekly review (F77, F79, F80)

**User Story:** As the Owner, I want my goals kept in mind, music for studying, and an honest weekly review, so that I stay oriented.

#### Acceptance Criteria

1. THE Core Service SHALL store the Owner's goals and link related activity to them.
2. WHERE the study music routine is enabled, THE Platform SHALL start music when a study session is recognized.
3. WHEN the Owner skips or likes a track, THE Learning Engine SHALL adjust future selections.
4. WHEN a week ends, THE Core Service SHALL produce a review of what was built, learned, applied for, and posted, without scores.

### Requirement 48: Skills map (F81)

**User Story:** As the Owner, I want every skill linked to proof, so that my claims never exceed my evidence.

#### Acceptance Criteria

1. THE Career Tracker SHALL derive skills from repositories, commits, courses, and documents.
2. THE Career Tracker SHALL link each skill to the evidence supporting it.
3. WHEN the Owner edits a skill, THE Career Tracker SHALL retain the evidence links.

### Requirement 49: Job search (F82, F83, F86, F87)

**User Story:** As the Owner, I want applications tracked, openings found, gaps analyzed, follow-ups reminded, and interviews logged, so that my job search is organized.

#### Acceptance Criteria

1. WHEN the Owner records an application, THE Career Tracker SHALL store its company, role, date, status, source link, and resume version.
2. WHEN an application's status changes, THE Career Tracker SHALL record the change with its date.
3. WHERE job discovery is enabled, THE Platform SHALL suggest openings matching the Profile and explain each match.
4. WHEN the Owner provides a job description, THE Platform SHALL list requirements the Owner can evidence, requirements lacking evidence, and steps to close the gaps.
5. WHEN an application has no response within a configured period, THE Platform SHALL suggest a follow-up.
6. WHEN the Owner records an interview, THE Career Tracker SHALL store the questions asked and the outcome.
7. THE Permission Broker SHALL require Owner authorization before any application is submitted.

### Requirement 50: Resume and cover letters (F84, F85)

**User Story:** As the Owner, I want a resume and cover letters grounded in verified work, so that every claim is defensible.

#### Acceptance Criteria

1. THE Career Tracker SHALL keep a versioned resume the Owner can edit.
2. WHEN new evidenced work appears, THE Platform SHALL suggest a resume change with its source.
3. THE Platform SHALL NOT apply a suggested change without Owner approval.
4. THE Platform SHALL limit suggested resume and cover letter claims to work supported by a cited source.
5. WHEN the Owner requests it for a recorded application, THE Platform SHALL produce a tailored resume variant and cover letter.

### Requirement 51: Documents and people (F88, F89)

**User Story:** As the Owner, I want my documents and professional contacts kept together, so that I never lose a certificate or a connection.

#### Acceptance Criteria

1. THE Career Tracker SHALL store documents such as certificates, results, and offer letters locally and encrypted.
2. WHEN the Owner searches documents, THE Career Tracker SHALL return matches by content and type.
3. THE Career Tracker SHALL store contacts with where they were met, interactions, and follow-up dates.
4. WHEN a contact follow-up date arrives, THE Platform SHALL remind the Owner.

### Requirement 52: Practice tracking, portfolio site, and project bot (F90, F91, F92)

**User Story:** As the Owner, I want my coding practice tracked and a public portfolio that updates itself and answers questions, so that my work is visible with little effort.

#### Acceptance Criteria

1. WHERE the Owner connects a coding practice account, THE Career Tracker SHALL record progress from it.
2. WHEN verified repository knowledge changes, THE Platform SHALL prepare an updated portfolio site from public data only.
3. THE Permission Broker SHALL require Owner approval before each portfolio publication.
4. WHERE the project question bot is enabled, THE Platform SHALL answer public questions only from public repository data, with citations.
5. THE Platform SHALL prevent private data from reaching any public output.

### Requirement 53: Social presence (F93)

**User Story:** As the Owner, I want my posts tracked and new ones drafted in my voice, so that I maintain my presence without manual tracking.

#### Acceptance Criteria

1. WHERE the Owner connects a social platform account, THE Social Tracker SHALL record posts with platform, date, link, and topic.
2. WHEN the Owner requests a post, THE Social Tracker SHALL prepare a draft from sourced material.
3. THE Permission Broker SHALL require per-post authorization before publishing.
4. WHEN the Owner asks what they posted about a topic, THE Social Tracker SHALL list matching posts across platforms.

### Requirement 54: Voice and voice mock interviews (F94, F95)

**User Story:** As the Owner, I want to talk to Mellow aloud and practice interviews by voice, so that I can use him without typing.

#### Acceptance Criteria

1. WHILE push-to-talk is held, THE Voice Interface SHALL capture speech and submit it to the Reasoning Loop.
2. THE Voice Interface SHALL transcribe speech with a Local Model.
3. WHEN a reply is produced for a spoken request, THE Voice Interface SHALL speak it.
4. WHILE the microphone is capturing, THE Platform SHALL display a visible indicator.
5. WHEN the Owner starts a voice mock interview, THE Practice Coach SHALL conduct it through the Voice Interface and produce a transcript with feedback.

### Requirement 55: Mail, message drafts, and webcam cues (F96, F97, F98)

**User Story:** As the Owner, I want deadlines and replies pulled from mail, message drafts prepared, and optional webcam cues, so that Mellow reaches further with my control.

#### Acceptance Criteria

1. WHERE the Owner connects a mail account, THE Platform SHALL read it without sending, deleting, or modifying messages.
2. WHEN mail contains a deadline or application reply, THE Platform SHALL update the Scheduler or Career Tracker with a link to the message.
3. WHEN the Owner requests a message draft, THE Platform SHALL prepare it for review.
4. THE Permission Broker SHALL require per-message authorization before sending.
5. WHERE webcam cues are enabled, THE Platform SHALL process camera input locally and display a visible indicator.
6. IF a webcam cue is ambiguous, THEN THE Platform SHALL ask the Owner rather than act on an assumption.

### Requirement 56: Memory consolidation and opinion timeline (F99, F100)

**User Story:** As the Owner, I want Mellow to build deeper understanding overnight and show how my views changed, so that he understands me beyond individual facts.

#### Acceptance Criteria

1. WHEN the nightly consolidation runs, THE Core Service SHALL derive higher-level Memory Records from recent episodes using Local Models.
2. THE Core Service SHALL link each consolidated Memory Record to the evidence it was derived from.
3. THE Core Service SHALL NOT delete source records during consolidation.
4. WHEN the Owner asks how a view changed, THE Core Service SHALL present its versions over time with their sources.

### Requirement 57: Knows-you score and knowledge graph (F101, F102)

**User Story:** As the Owner, I want a measured score of how well Mellow knows me and a graph of everything connected, so that understanding is evidence rather than a claim.

#### Acceptance Criteria

1. THE Self Model SHALL record predictions about the Owner's choices before the outcomes are known.
2. WHEN an outcome is observed, THE Self Model SHALL score the prediction and update an accuracy measure over time.
3. THE Self Model SHALL NOT let predictions alter the outcomes they predict.
4. THE Dashboard SHALL present a navigable graph connecting repositories, skills, jobs, people, posts, and concepts.
5. WHEN the Owner selects a graph node, THE Dashboard SHALL show its connections and supporting evidence.

### Requirement 58: Personal dataset and the Owner's style and voice (F103, F104, F105)

**User Story:** As the Owner, I want a curated dataset of my conversations to train models that write and sound like me, so that drafts and replies reflect my style.

#### Acceptance Criteria

1. WHEN the Owner requests a dataset build, THE Dataset Builder SHALL assemble a versioned dataset from conversations and Memory Records.
2. THE Dataset Builder SHALL exclude Sensitive Data and any item the Owner marks excluded.
3. THE Dataset Builder SHALL allow the Owner to review the dataset before use.
4. WHERE a style model is trained, THE Platform SHALL train it on free compute and use it only for drafting.
5. THE Core Service SHALL keep the Memory Store as the source of truth for facts regardless of any trained model.
6. WHERE voice cloning is enabled, THE Voice Interface SHALL synthesize speech in the Owner's voice with a Local Model.

### Requirement 59: Sync and phone (F106, F107, F108)

**User Story:** As the Owner, I want my data synced securely across devices and Mellow on my phone, so that he is with me everywhere.

#### Acceptance Criteria

1. THE Sync Service SHALL encrypt data on the Owner's device before sending it to any storage location.
2. THE Sync Service SHALL use only storage the Owner already controls.
3. WHEN the Owner pairs a phone, THE Phone Interface SHALL connect to the Core Service with access the Owner can revoke.
4. WHEN the Owner revokes phone access, THE Core Service SHALL reject further requests from that phone.
5. THE Phone Interface SHALL display the Companion Character and share conversation history with every other Interface.
