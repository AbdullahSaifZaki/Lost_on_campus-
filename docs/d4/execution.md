# Execution register

test/d4-test-plan-implementation @ 64d837af8d5cd339288303829ce02b5827c8a4c6.

Passed and Failed refer to automation. Planned checks are deferred. Blocked cases require a browser or live services. This is a requirements sample, not a test count. Full method lists are in evidence/regression.log. Existing modules use the test_ prefix. Unit and API / SQL refer to the two test_tpi_* files.

| ID | Status | Source | Method or reason |
| --- | --- | --- | --- |
| TC-001 | Passed | Unit | test_001_valid_subject |
| TC-002 | Passed | Unit | test_002_invalid_claims |
| TC-003 | Passed | Unit | test_003_subject_boundaries |
| TC-004 | Passed | Unit | test_004_key_outage |
| TC-005 | Passed | Unit | test_005_timestamp_offset |
| TC-006 | Passed | Unit | test_006_strict_version_bounds |
| TC-007 | Passed | Unit | test_007_photo_limits |
| TC-008 | Passed | Unit | test_008_missing_is_not_explicit_null |
| TC-009 | Passed | Unit | test_009_respect_human_choices |
| TC-010 | Passed | Unit | test_010_missing_normalization |
| TC-011 | Passed | Unit | test_011_refusal_keeps_issues |
| TC-012 | Passed | Unit | test_012_retry_recovery |
| TC-013 | Passed | Unit | test_013_inconsistent_flag |
| TC-014 | Passed | Unit | test_014_validator_outage |
| TC-015 | Passed | Unit | test_015_filtered_input_limit |
| TC-016 | Passed | Unit | test_016_invalid_filter_results |
| TC-017 | Passed | Unit | test_017_sensitive_input_bypasses_adapters |
| TC-018 | Passed | Unit | test_018_limit_validation_details |
| TC-019 | Passed | Unit | test_019_hide_dependency_errors |
| TC-020 | Passed | Unit | test_020_credentials_challenge |
| TC-021 | Passed | API / SQL | test_021_create_loss |
| TC-022 | Passed | API / SQL | test_022_concurrent_create_and_conflict |
| TC-023 | Passed | API / SQL | test_023_reject_missing_inputs |
| TC-024 | Passed | API / SQL | test_024_found_role_and_custody |
| TC-025 | Passed | API / SQL | test_025_anonymous_operations |
| TC-026 | Passed | API / SQL | test_026_invalid_or_inactive_account |
| TC-027 | Passed | API / SQL | test_027_review_same_revision |
| TC-028 | Passed | API / SQL | test_028_foreign_and_missing_drafts |
| TC-029 | Passed | API / SQL | test_029_save_corrections |
| TC-030 | Passed | API / SQL | test_030_concurrent_edit_version |
| TC-031 | Passed | API / SQL | test_031_invalid_replacement |
| TC-032 | Passed | API / SQL | test_032_approval_requires_save_and_is_idempotent |
| TC-033 | Passed | API / SQL | test_033_no_finder_no_registration |
| TC-034 | Passed | API / SQL | test_034_approve_found_with_audit |
| TC-035 | Passed | API / SQL | test_035_closed_revision |
| TC-036 | Passed | API / SQL | test_036_openapi_report_contract |
| TC-037 | Passed | API / SQL | test_037_openapi_method |
| TC-038 | Passed | API / SQL | test_038_location_and_duplicate |
| TC-039 | Passed | API / SQL | test_039_alert_scope_and_read_state |
| TC-040 | Passed | API / SQL | test_040_verified_collection |
| TC-041 | Passed | extractor | test_text_only_headphones_returns_four_attributes_without_image |
| TC-042 | Passed | extractor | test_photo_only_evidence_is_sent_without_description |
| TC-043 | Passed | extractor | test_timeout_is_retried_then_reopens_draft_for_manual_entry |
| TC-044 | Passed | normalizer | test_unknown_values_are_null_and_flagged_with_the_raw_value |
| TC-045 | Passed | normalizer | test_second_run_is_stable_without_flags |
| TC-046 | Passed | validator | test_all_six_issues_return_together |
| TC-047 | Passed | validator | test_approval_returns_503_when_vocabulary_is_missing |
| TC-048 | Passed | graph | test_parallel_invocations_have_independent_state |
| TC-049 | Passed | graph | test_open_circuit_recovers_after_cooldown |
| TC-050 | Passed | reports | test_private_media_needs_clearance_and_sensitive_edits_stay_restricted |
| TC-051 | Passed | reports | test_failure_during_job_insert_rolls_back_and_can_be_retried |
| TC-052 | Passed | embeddings | test_unicode_phone_and_card_separators_in_every_field |
| TC-053 | Passed | embeddings | test_invalid_vectors_never_reach_storage |
| TC-054 | Passed | matching | test_late_worker_cannot_replace_reclaimed_result |
| TC-055 | Passed | matching | test_permanent_provider_failure_is_terminal_after_one_attempt |
| TC-056 | Passed | matching | test_approval_to_ranking |
| TC-057 | Passed | matching | test_cap_and_tie_break |
| TC-058 | Passed | matching | test_empty_result |
| TC-059 | Passed | matching | test_rejection_tracks_both_inputs_and_confirmation_is_final |
| TC-060 | Passed | database | test_access |
| TC-061 | Skipped | extractor | Live provider requires a paid call |
| TC-062 | Skipped | validator | Real Normalizer present. Five fallback methods gated |
| TC-063 | Failed | Locust | load.json and four locust-*.csv files |
| TC-064 | Blocked | D3 | Hosted sign-in and dashboards missing |
| TC-065 | Blocked | D3 | No dashboard session |
| TC-066 | Blocked | D3 | No browser form or preview |
| TC-067 | Blocked | D3 | Live private storage and user interface unverified |
| TC-068 | Blocked | D3 | No officer dashboard |
| TC-069 | Passed | tracking | See TC-105, TC-106, TC-108 and TC-110 |
| TC-070 | Blocked | D3 | No tracking view |
| TC-071 | Planned | Design | Held-out pairs and approved model required |
| TC-072 | Blocked | D3 | No review screen or authorized live provider |
| TC-073 | Blocked | D3 | No usable browser build |
| TC-074 | Blocked | D3 | No deployed dashboards |
| TC-075 | Planned | Design | Awaiting complete UI and independent peer review |
| TC-076 | Planned | Design | Deferred by US-20 for this release |
| TC-077 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-078 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-079 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-080 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-081 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-082 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-083 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-084 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-085 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-086 | Blocked | D3 | Browser journey unavailable on this backend build |
| TC-087 | Passed | API / SQL | test_087_stale_decision |
| TC-088 | Passed | API / SQL | test_088_move_item |
| TC-089 | Passed | API / SQL | test_089_missing_storage |
| TC-090 | Passed | API / SQL | test_090_oversized_credential |
| TC-091 | Passed | API / SQL | test_091_owner_detail |
| TC-092 | Passed | API / SQL | test_092_hidden_detail |
| TC-093 | Passed | API / SQL | test_093_ranked_revisions |
| TC-094 | Passed | API / SQL | test_094_ineligible_loss |
| TC-095 | Passed | API / SQL | test_095_confirm_pair |
| TC-096 | Passed | API / SQL | test_096_reject_pair |
| TC-097 | Passed | API / SQL | test_097_invalid_decisions |
| TC-098 | Passed | API / SQL | test_098_parallel_confirmation |
| TC-099 | Passed | API / SQL | test_099_alert_privacy |
| TC-100 | Passed | API / SQL | test_100_mark_read |
| TC-101 | Passed | API / SQL | test_101_required_proof |
| TC-102 | Passed | API / SQL | test_102_denied_return |
| TC-103 | Passed | API / SQL | test_103_receipt_and_audit |
| TC-104 | Passed | API / SQL | test_104_all_bearer_challenges |
| TC-105 | Passed | API / SQL | test_105_returned_loss_locked |
| TC-106 | Passed | tracking | test_roles_dashboard_correction_and_retry |
| TC-107 | Passed | tracking | test_roles_dashboard_correction_and_retry |
| TC-108 | Passed | tracking | test_found_correction_preserves_private_fields |
| TC-109 | Passed | tracking | test_private_photo_and_versioned_classification |
| TC-110 | Passed | tracking | test_review_matching_notification_and_collection |
