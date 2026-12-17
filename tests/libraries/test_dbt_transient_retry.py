from teamster.libraries.dbt.assets import (
    MAX_RETRY_SELECTION_BYTES,
    get_transient_retry_selection,
)

MANIFEST = {
    "nodes": {
        "model.p.a": {"fqn": ["p", "staging", "a"]},
        "model.p.b": {"fqn": ["p", "marts", "b"]},
        "test.p.t": {"fqn": ["p", "marts", "t"]},
        "model.p.ok": {"fqn": ["p", "staging", "ok"]},
    }
}

# message shapes copied from a dbt 2.0.18 run_results.json
TRANSIENT = (
    "Database Error in model a (target/run/p/models/a.sql)\n"
    "  [BigQuery] googleapi: Error 500: The job encountered an internal error"
    " during execution, backendError (Query: https://console.cloud.google.com/)"
)
PERMANENT = (
    "Database Error in model a (target/run/p/models/a.sql)\n"
    "  [BigQuery] googleapi: Error 400: Unrecognized name: x, invalidQuery"
    " (Query: https://console.cloud.google.com/)"
)


def _results(*rows):
    return {
        "results": [
            {"unique_id": uid, "status": status, "message": message}
            for uid, status, message in rows
        ]
    }


def test_transient_error_selects_errored_and_skipped_nodes():
    run_results = _results(
        ("model.p.ok", "success", "OK"),
        ("model.p.a", "error", TRANSIENT),
        ("model.p.b", "skipped", None),
        ("test.p.t", "skipped", None),
        ("unit_test.p.a.u", "skipped", None),
    )

    assert (
        get_transient_retry_selection(run_results, MANIFEST)
        == "p.staging.a p.marts.b p.marts.t"
    )


def test_any_permanent_error_means_no_retry():
    run_results = _results(
        ("model.p.a", "error", PERMANENT),
        ("model.p.b", "error", TRANSIENT.replace("backendError", "rateLimitExceeded")),
    )

    assert get_transient_retry_selection(run_results, MANIFEST) is None


def test_failed_test_alone_means_no_retry():
    # a data test failure is status "fail", not "error": never retried
    run_results = _results(("test.p.t", "fail", "Got 3 results"))

    assert get_transient_retry_selection(run_results, MANIFEST) is None


def test_reason_must_be_a_whole_word():
    run_results = _results(
        ("model.p.a", "error", PERMANENT.replace("invalidQuery", "notbackendErrors"))
    )

    assert get_transient_retry_selection(run_results, MANIFEST) is None


def test_failed_test_beside_transient_error_means_no_retry():
    # the failed test skipped model b; rebuilding b would bypass the test
    run_results = _results(
        ("model.p.a", "error", TRANSIENT),
        ("test.p.t", "fail", "Got 3 results"),
        ("model.p.b", "skipped", None),
    )

    assert get_transient_retry_selection(run_results, MANIFEST) is None


def test_error_outside_manifest_nodes_means_no_retry():
    # e.g. an on-run-end hook; an empty --select would build everything
    run_results = _results(("p.on-run-end.0", "error", TRANSIENT))

    assert get_transient_retry_selection(run_results, MANIFEST) is None


def test_oversized_selection_means_no_retry():
    fqn = ["p", "staging", "x" * MAX_RETRY_SELECTION_BYTES]
    manifest = {"nodes": {"model.p.a": {"fqn": fqn}}}
    run_results = _results(("model.p.a", "error", TRANSIENT))

    assert get_transient_retry_selection(run_results, manifest) is None


def test_full_refresh_args_only_when_tag_is_true():
    from teamster.libraries.dbt.assets import FULL_REFRESH_TAG, get_full_refresh_args

    assert get_full_refresh_args({FULL_REFRESH_TAG: "true"}) == ["--full-refresh"]
    assert get_full_refresh_args({FULL_REFRESH_TAG: "false"}) == []
    assert get_full_refresh_args({}) == []
