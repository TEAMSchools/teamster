from datetime import timedelta

from dagster import AssetKey, FreshnessPolicy

from teamster.code_locations.kipptaf import LOCAL_TIMEZONE

adp_wfn_policy = FreshnessPolicy.cron(
    deadline_cron="15 1 * * *",
    lower_bound_delta=timedelta(minutes=45),
    timezone=str(LOCAL_TIMEZONE),
)

# fct_student_attendance_enrollment_daily is a table on a 0 6,15 * * * cron and
# the sole published source of day-level attendance, so a failed build silently
# keeps serving the last-built rows. fct_student_attendance_enrollment_periods is
# a view over it, so this policy covers both; a view never rematerializes on
# data, so it cannot carry a policy of its own.
#
# Deadlines sit one hour after each tick, so a skipped tick trips the policy
# within the hour instead of going unnoticed until the next one.
#
# Trade-off: a materialization landing before the window opens (e.g. 05:58)
# reads FAIL at 07:00 and stays FAIL until the NEXT materialization. A normal run
# cannot land early, because the automation condition fires on this same tick;
# only an out-of-band manual or backfill run, or instance clock skew, trips it.
attendance_facts_policy = FreshnessPolicy.cron(
    deadline_cron="0 7,16 * * *",
    lower_bound_delta=timedelta(hours=1),
    timezone=str(LOCAL_TIMEZONE),
)

policies: dict[AssetKey, FreshnessPolicy] = {
    AssetKey(["kipptaf", "people", "stg_people__employee_numbers"]): adp_wfn_policy,
    AssetKey(
        ["kipptaf", "adp_workforce_now", "stg_adp_workforce_now__workers"]
    ): adp_wfn_policy,
    AssetKey(
        ["kipptaf", "marts", "fct_student_attendance_enrollment_daily"]
    ): attendance_facts_policy,
}
