#!/usr/bin/env bats

load assert_helpers

@test "native PromQL timestamp queries preserve family labels and source times" {
    run python3 "${BATS_TEST_DIRNAME}/o11y_native_promql_runner.py"
    if [ "$status" -ne 0 ]; then
        printf '%s\n' "$output" >&2
        return 1
    fi
    printf '%s\n' "$output"
    printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
    [ "$(printf '%s\n' "$output" | grep -c '^PASS: ')" -eq 5 ]
    assert_grep -q '^KILLED: grouped mutant ' "$BATS_TEST_TMPDIR/out"
    assert_grep -q '^KILLED: plain-or mutant ' "$BATS_TEST_TMPDIR/out"
}

@test "the KV pool trial stop-line rule is proven by native PromQL evaluation over one day of synthetic vLLM series" {
    run python3 "${BATS_TEST_DIRNAME}/o11y_kv_pool_trial_promql_runner.py"
    if [ "$status" -ne 0 ]; then
        printf '%s\n' "$output" >&2
        return 1
    fi
    printf '%s\n' "$output"
    printf '%s\n' "$output" > "$BATS_TEST_TMPDIR/out"
    [ "$(printf '%s\n' "$output" | grep -c '^PASS: ')" -eq 1 ]
    assert_grep -q '^KILLED: no-count-wrap mutant ' "$BATS_TEST_TMPDIR/out"
    assert_grep -q '^KILLED: no-prompt-token-condition mutant ' "$BATS_TEST_TMPDIR/out"
}
