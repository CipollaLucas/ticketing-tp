# openspec-governance Specification

## Purpose

Defines how the repository keeps spec-driven development traceable: what CI enforces on OpenSpec changes and main specs, when a change is complete enough to archive, how undone work is recorded, and which project rules guide new artifacts.

## Requirements

### Requirement: CI validates every active change and main spec strictly
The CI pipeline SHALL run strict OpenSpec validation over all active changes and all main specs on every pull request to `main` and every push to `main`. It SHALL discover changes and specs from the repository instead of a hard-coded list of names.

#### Scenario: Invalid active change fails the pipeline
- **GIVEN** an active change whose spec delta has no delta section header
- **WHEN** CI runs for a pull request to `main`
- **THEN** the OpenSpec job fails and names the invalid change

#### Scenario: A new change is validated without editing the workflow
- **GIVEN** a new change under `openspec/changes/` whose name appears nowhere in the CI workflow
- **WHEN** CI runs
- **THEN** that change is included in the strict validation

#### Scenario: No active changes remain
- **GIVEN** every change has been archived and all main specs are valid
- **WHEN** CI runs
- **THEN** the OpenSpec job passes

### Requirement: Main specs state a written purpose
Every main spec under `openspec/specs/` SHALL contain a `## Purpose` written for that capability. The placeholder that the archive operation inserts SHALL NOT reach `main`.

#### Scenario: Archive placeholder is rejected
- **GIVEN** a main spec whose Purpose is the text "TBD - created by archiving change ..."
- **WHEN** CI runs strict validation
- **THEN** the OpenSpec job fails for that spec

#### Scenario: Purpose supplied before archiving
- **GIVEN** a change whose delta for a new capability starts with a `## Purpose` of at least 50 characters
- **WHEN** the change is archived
- **THEN** the created main spec carries that Purpose and passes strict validation

### Requirement: Archived changes have no pending tasks
Every archived change SHALL have all of its checkbox tasks checked. CI SHALL fail when any archived change contains an unchecked task.

#### Scenario: Unchecked task inside the archive
- **GIVEN** an archived change whose `tasks.md` contains a line starting with `- [ ]`
- **WHEN** CI runs
- **THEN** the OpenSpec job fails and reports that change with its count of incomplete tasks

#### Scenario: Fully reconciled archive
- **GIVEN** every archived change has only checked tasks and plain-bullet descoped items
- **WHEN** CI runs
- **THEN** the archived-changes check passes

### Requirement: Undone work is descoped explicitly and never checked
A task SHALL be checked only when its completion is supported by verifiable evidence, such as a merged pull request, a CI run, an acceptance record or an evidence document, and the task line SHALL link that evidence. A task without such evidence SHALL move, before archiving, to a `## Descoped / deferred` section of the same `tasks.md` as a plain bullet without a checkbox. Each such bullet SHALL state the reason and link the decision or follow-up.

#### Scenario: Task supported by evidence
- **GIVEN** an unchecked task whose outcome is delivered by a merged pull request with green CI
- **WHEN** the change is reconciled for archiving
- **THEN** the task is checked and its line links the pull request or CI run

#### Scenario: Task without evidence
- **GIVEN** an unchecked task with no merged pull request, CI run or acceptance record supporting it
- **WHEN** the change is reconciled for archiving
- **THEN** the task appears under `## Descoped / deferred` as a plain bullet with its reason and a link
- **AND** no checkbox for it remains checked or unchecked

#### Scenario: Task that must never be done in this scope
- **GIVEN** a task that requires an approval outside the accepted scope, such as a production cutover declared NO-GO
- **WHEN** the change is reconciled
- **THEN** the task is descoped with a reference to the decision record that excludes it

### Requirement: Changes are archived on their own branch before merge
A change SHALL be archived on a branch, never directly on `main`. The archive SHALL be the final commit of the pull request that completes the change, made only after that pull request has review approval and green CI. A one-time bulk archive of changes merged before this rule SHALL be recorded as a deviation in the project journal.

#### Scenario: Archive in the completing pull request
- **GIVEN** the last pull request of a change has review approval and green CI
- **WHEN** the change is archived
- **THEN** the archive commit is pushed to that pull request's branch, CI runs again on it, and both reach `main` in the same merge

#### Scenario: Archive attempted on main
- **GIVEN** a contributor on `main`
- **WHEN** they intend to archive a change
- **THEN** the project archive guidance directs them to the change branch instead

### Requirement: Project OpenSpec configuration carries the artifact rules
The project OpenSpec configuration SHALL declare rules that the tooling injects into artifact instructions. Proposals SHALL include a rollback plan. Spec scenarios SHALL use Given/When/Then. Designs SHALL include sequence diagrams for complex flows. The configuration SHALL also include archive guidance, and it SHALL use only rule keys the tooling recognizes.

#### Scenario: Rules reach the proposal instructions
- **GIVEN** the project configuration
- **WHEN** proposal instructions are generated for any change
- **THEN** they include the rollback-plan rule
- **AND** no warning about an unknown rule artifact ID is printed

#### Scenario: Archive guidance reaches the archive instructions
- **GIVEN** the project configuration
- **WHEN** archive instructions are generated for any change
- **THEN** they direct the archive to the change branch and require strict spec validation before committing
