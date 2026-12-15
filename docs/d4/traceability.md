# Requirements traceability

D2 labels identify the requirements. Read each numeric reference with the TC- prefix in [cases.md](cases.md). [execution.md](execution.md) identifies outcomes and methods. [inventory.md](inventory.md) maps the implementation and related D3 figures. Requirements can have both passed API checks and blocked acceptance cases.

| Requirement | Test focus | Case references |
| --- | --- | --- |
| FR-01 / NFR-02 | Identity, roles and isolation | 001-004, 018-020, 024-026, 028, 060, 064-065, 090, 092, 104, 106 |
| FR-02 and FR-03 | Lost and found intake, custody | 005-008, 021-024, 033-034, 066-067, 077-078, 088-089, 108-109 |
| FR-04 and FR-05 | Extraction, correction, approval | 009-014, 027, 029-035, 041-049, 061-062, 069, 079-080, 105, 107-108 |
| FR-06 / NFR-04 | Saved drafts, retry and rollback | 019, 022, 030, 043, 050-051, 077-086 |
| FR-07 | Embeddings and ranking | 015-017, 052-059, 071, 081, 084, 093-094, 107 |
| FR-08 | Decisions and ownership | 038, 040, 082-083, 086-087, 095-098, 101-103 |
| FR-09 | Alerts and tracking | 039, 068, 070, 083-084, 091-092, 099-100, 106 |
| FR-10 | Custody, handover and audit | 034, 040, 086, 088, 101-103, 110 |
| NFR-01 / NFR-03 | Time to review and usability | 063, 072-073 |
| NFR-05 / NFR-06 | Structure and browser support | 036-037, 074-076 |

## Acceptance boundaries

- FR-01 and NFR-02 have signed local API and database evidence. Hosted sessions remain unverified.
- FR-02 to FR-06 include lost and found intake, review, media policy and recovery. TC-069 now has API evidence. TC-066 and TC-067 still require a browser or real private store.
- FR-07 covers consistent vectors, ordering and retry behavior. TC-071 requires a measured retrieval dataset.
- FR-08 to FR-10 cover officer decisions, owner visibility, custody, verified handover and audit effects. Physical checks and browser history remain outside the run.
- NFR-01 uses TC-063 as an API proxy only. The live browser path in TC-072 is blocked.
- NFR-03 and NFR-06 require users and a browser. NFR-04 maps to ten end-to-end scenarios in TC-077 through TC-086. NFR-05 requires separate human review. Integration with YTÜ Mobil is deferred.
