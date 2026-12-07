#!/usr/bin/env bats

load assert_helpers

@test "native PromQL timestamp queries preserve family labels and source times" {
    run python3 "${BATS_TEST_DIRNAME}/o11y_native_promql_runner.py"
    if [ "$status" -ne 0 ]; then
        printf '%s\n' "$output" >&2
        return 1
    fi
    printf '%s\n' "$output"
    # The runner exits 1 when a case fails. These lines check that every case ran: the PASS count is
    # the runner's number of passing cases, so a case added to the runner changes it here too.
    [ "$(grep -c '^PASS: ' <<<"$output")" -eq 5 ]
    assert_grep -q '^KILLED: grouped mutant ' <<<"$output"
    assert_grep -q '^KILLED: plain-or mutant ' <<<"$output"
}

@test "the KV pool trial stop-line rule is proven by native PromQL evaluation over one day of synthetic vLLM series" {
    run python3 "${BATS_TEST_DIRNAME}/o11y_kv_pool_trial_promql_runner.py"
    if [ "$status" -ne 0 ]; then
        printf '%s\n' "$output" >&2
        return 1
    fi
    printf '%s\n' "$output"
    # The runner exits 1 when a case fails. These lines check that every case ran: the PASS count is
    # the runner's number of passing cases, so a case added to the runner changes it here too.
    [ "$(grep -c '^PASS: ' <<<"$output")" -eq 1 ]
    assert_grep -q '^KILLED: no-count-wrap mutant ' <<<"$output"
    assert_grep -q '^KILLED: no-prompt-token-condition mutant ' <<<"$output"
}
