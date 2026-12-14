-- One row per active profile, including profiles with no completed full import.
-- Results contain usernames. Keep the output local.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;

SELECT p.username,
       attempt.status AS latest_attempt,
       attempt.started_at AS attempted_at,
       completed.id AS full_sync_id,
       completed.completed_at AS full_sync_at,
       counts.authoritative AS verified_sources,
       counts.discrepancies AS row_count_mismatches,
       counts.unverified AS non_authoritative,
       completed.manifest->'unavailable_datasets' AS unavailable
FROM profiles AS p
LEFT JOIN LATERAL (
    SELECT status, started_at
    FROM profile_syncs
    WHERE profile_id = p.id AND source_kind = 'full_html_upload'
    ORDER BY started_at DESC NULLS LAST, id DESC
    LIMIT 1
) AS attempt ON true
LEFT JOIN LATERAL (
    SELECT id, completed_at, manifest
    FROM profile_syncs
    WHERE profile_id = p.id AND source_kind = 'full_html_upload'
      AND status = 'completed' AND completed_at IS NOT NULL
    ORDER BY completed_at DESC, id DESC
    LIMIT 1
) AS completed ON true
LEFT JOIN LATERAL (
    SELECT count(*) FILTER (WHERE is_authoritative
                              AND source_row_count IS NOT NULL
                              AND imported_row_count = source_row_count) AS authoritative,
           string_agg(dataset_name, ', ' ORDER BY dataset_name)
               FILTER (WHERE is_authoritative
                         AND (source_row_count IS NULL OR imported_row_count IS DISTINCT FROM source_row_count)) AS discrepancies,
           string_agg(dataset_name, ', ' ORDER BY dataset_name)
               FILTER (WHERE is_authoritative IS NOT TRUE) AS unverified
    FROM sync_datasets
    WHERE profile_sync_id = completed.id
) AS counts ON true
WHERE p.is_active
ORDER BY completed.completed_at NULLS FIRST, p.username;

COMMIT;
