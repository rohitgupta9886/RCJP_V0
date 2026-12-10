from app.services.migration_sim import CandidateInput, simulate_merit_migration


def test_default_illustrative_migration():
    out = simulate_merit_migration()
    assert out.is_illustrative is True
    assert out.open_cutoff == 110.0
    assert out.mrc_migrated_count == 2  # Candidate B (OBC 125) and Candidate C (SC 118)
    by_name = {r.name: r for r in out.results}
    assert "MRC" in by_name["Candidate B"].allocation_pool
    assert "MRC" in by_name["Candidate C"].allocation_pool
    assert "Reserved" in by_name["Candidate D"].allocation_pool
    assert "1 OBC seat" in out.reserved_vacancies_freed_note_en
    assert "1 SC seat" in out.reserved_vacancies_freed_note_en


def test_relaxation_nuance_not_universal_bar():
    candidates = [
        CandidateInput(
            name="Fee Exempt OBC",
            category="OBC",
            marks=130.0,
            used_relaxation=True,
            relaxation_type="fee_only",
        ),
        CandidateInput(
            name="Age Relaxed SC",
            category="SC",
            marks=122.0,
            used_relaxation=True,
            relaxation_type="age_or_qualifying_marks",
        ),
    ]
    out = simulate_merit_migration(open_cutoff=110.0, candidates=candidates, open_vacancies=2)
    by_name = {r.name: r for r in out.results}
    assert "MRC" in by_name["Fee Exempt OBC"].allocation_pool
    assert "Conditional" in by_name["Age Relaxed SC"].allocation_pool


def test_open_vacancies_overflow_handling():
    candidates = [
        CandidateInput(name="Gen 1", category="General", marks=140.0),
        CandidateInput(name="OBC 1", category="OBC", marks=120.0),
    ]
    out = simulate_merit_migration(open_cutoff=110.0, candidates=candidates, open_vacancies=1)
    by_name = {r.name: r for r in out.results}
    assert by_name["Gen 1"].allocation_pool == "Open / Unreserved Merit"
    assert "Open Seats Filled" in by_name["OBC 1"].allocation_pool
