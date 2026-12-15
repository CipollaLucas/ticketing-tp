# entrega-etapa-ii Specification

## Purpose

Defines what the Stage II delivery documents must cover so readers can reproduce the demonstration and trace the evidence for delivered changes.

## Requirements

### Requirement: Stage II delivery documentation

The project SHALL document the current Stage II capabilities, the appropriate demo entrypoint, evidence and known limitations without presenting historical PR state as current.

#### Scenario: A reader starts the Stage II demonstration

- **GIVEN** a fresh Linux or macOS environment with the documented prerequisites
- **WHEN** the reader follows the Stage II guide
- **THEN** the guide identifies all required synthetic credentials and the H5 recommendation and cache stack.

#### Scenario: A reader checks delivered changes

- **GIVEN** a merged change's implementation, review and CI evidence
- **WHEN** the change is reconciled for delivery
- **THEN** its tasks and archive status reflect that evidence without asserting unobserved results.
