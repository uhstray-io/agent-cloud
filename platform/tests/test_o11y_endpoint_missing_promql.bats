#!/usr/bin/env bats

load assert_helpers

@test "endpoint availability rules and the drill's absent readiness query are proven by native PromQL evaluation over synthetic series" {
    run python3 "${BATS_TEST_DIRNAME}/o11y_endpoint_missing_promql_runner.py"
    if [ "$status" -ne 0 ]; then
        printf '%s\n' "$output" >&2
        return 1
    fi
    printf '%s\n' "$output"
    # The runner exits 1 when a case fails. These lines check that every case ran: the PASS count is
    # the runner's number of passing cases, so a case added to the runner changes it here too.
    [ "$(grep -c '^PASS: ' <<<"$output")" -eq 2 ]
    assert_grep -q '^KILLED: no-scrape-suppression mutant ' <<<"$output"
    assert_grep -q '^KILLED: instant-absent mutant ' <<<"$output"
    assert_grep -q '^KILLED: readiness-without-offset mutant ' <<<"$output"
}
