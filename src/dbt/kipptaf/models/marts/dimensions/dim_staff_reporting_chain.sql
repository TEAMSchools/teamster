{% set max_depth = 20 %}

with
    -- Current-slice reporting edges. The period-intersection edge derivation
    -- lives once in dim_staff_reporting_periods (all history, already filtered to
    -- primary-position, non-null staff_key); here we take the period covering
    -- today and restrict to currently-employed staff (active or leave) via
    -- dim_staff_work_assignments.is_current, so the closure reflects today's org
    -- for the PII access scope. This excludes terminated staff whose stale
    -- open-ended ADP reporting periods would otherwise cover today.
    -- trunk-ignore(sqlfluff/ST03): referenced via dbt_utils.deduplicate below
    raw_edges as (
        select rp.staff_key as reportee_staff_key, rp.manager_staff_key,
        from {{ ref("dim_staff_reporting_periods") }} as rp
        inner join
            {{ ref("dim_staff_work_assignments") }} as swa
            on rp.staff_key = swa.staff_key
            and swa.is_current
        where
            rp.manager_staff_key is not null
            and current_date('{{ var("local_timezone") }}')
            between rp.effective_start_date and rp.effective_end_date
    ),

    -- TODO: a small number of active+primary staff can carry two current
    -- reporting relationships; dedupe to one manager per reportee
    -- deterministically until the upstream ADP data is corrected. The
    -- order_by is an arbitrary (but stable) tiebreaker on manager_staff_key,
    -- not a business rule -- dim_work_assignment_reporting_relationships
    -- carries effective_start_date, which could pick the most-recent
    -- relationship instead; left as-is pending a product decision on which
    -- manager should win.
    edges as (
        {{
            dbt_utils.deduplicate(
                relation="raw_edges",
                partition_by="reportee_staff_key",
                order_by="manager_staff_key",
            )
        }}
    ),

    edges_array as (
        select array_agg(struct(reportee_staff_key, manager_staff_key)) as edges,
        from edges
    ),

    -- Walk up to max_depth levels by joining the edge array to itself once per
    -- level, instead of WITH RECURSIVE, which re-reads the edges on every pass.
    -- Each e<n> is the edge n levels above e0's reportee. Depth 0 self-pairs
    -- come from both ends of every edge. The walk relies on edges holding 1
    -- manager per reportee; without that, each level multiplies the rows.
    walks as (
        select w.manager_staff_key, w.reportee_staff_key, w.depth,
        from edges_array as ea
        cross join unnest(ea.edges) as e0
        {% for i in range(1, max_depth) -%}
            left join
                unnest(ea.edges) as e{{ i }}
                on e{{ i - 1 }}.manager_staff_key = e{{ i }}.reportee_staff_key
        {% endfor -%}
        cross join
            unnest(
                [
                    struct(
                        e0.reportee_staff_key as manager_staff_key,
                        e0.reportee_staff_key as reportee_staff_key,
                        0 as depth
                    ),
                    struct(e0.manager_staff_key, e0.manager_staff_key, 0),
                    struct(e0.manager_staff_key, e0.reportee_staff_key, 1)
                    {%- for i in range(1, max_depth) %}
                        ,
                        struct(
                            e{{ i }}.manager_staff_key,
                            e0.reportee_staff_key,
                            {{ i + 1 }}
                        )
                    {%- endfor %}
                ]
            ) as w
        where w.manager_staff_key is not null
    )

select manager_staff_key, reportee_staff_key, min(depth) as depth,
from walks
group by manager_staff_key, reportee_staff_key
