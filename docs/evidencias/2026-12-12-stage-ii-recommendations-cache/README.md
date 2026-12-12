# Evidence: stage-ii-recommendations-cache

This folder collects the evidence for the OpenSpec change `stage-ii-recommendations-cache`: a Recommendations service with hybrid, explainable event recommendations, and a caching policy for each type of data (browser, Gateway, Recommendations' Redis cache). Each implementation unit appends its own section with the commands it ran and their real output. Nothing is recorded here until it has been run.

## Decision records

- [ADR-0015: Caching strategy by type of data](../../ADR-0015-caching-strategy.md)
- [ADR-0016: Hybrid content-based recommender and embedding providers](../../ADR-0016-hybrid-recommender.md)
