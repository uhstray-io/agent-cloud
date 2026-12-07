#!/usr/bin/env bats

load assert_helpers

@test "endpoint availability rules and the drill's absent readiness query are proven by native PromQL evaluation over synthetic series" {
    run python3 "${BATS_TEST_DIRNAME}/o11y_endpoint_missing_promql_runner.py"
    if [ "$status" -ne 0 ]; then
        printf '%s\n' "$output" >&2
        return 1
    fi
    printf '%s\n' "$output"
    printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
    [ "$(printf '%s\n' "$output" | grep -c '^PASS: ')" -eq 2 ]
    assert_grep -q '^KILLED: no-scrape-suppression mutant ' "$BATS_TEST_TMPDIR/out"
    assert_grep -q '^KILLED: instant-absent mutant ' "$BATS_TEST_TMPDIR/out"
    assert_grep -q '^KILLED: readiness-without-offset mutant ' "$BATS_TEST_TMPDIR/out"
}
