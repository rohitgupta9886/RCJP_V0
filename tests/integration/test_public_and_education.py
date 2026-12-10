from tests.conftest import get_csrf_token


def test_homepage_and_live_dashboard_counts(client):
    # Default homepage language is Hindi
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.text
    assert "RESERVED CATEGORY JANTA PARTY" in body
    assert "EWS" in body and "OBC" in body and "SC" in body and "ST" in body
    assert "सभी के लिए सामाजिक न्याय" in body
    assert "समान अवसर" in body
    assert "OUR DEMANDS" in body
    assert "UPPSC आरक्षण एवं मेरिट माइग्रेशन का मुद्दा" in body
    assert "लाइव पारदर्शिता डैशबोर्ड" in body

    # Switching to English works cleanly
    resp_en = client.get("/?lang=en")
    assert resp_en.status_code == 200
    body_en = resp_en.text
    assert "Social Justice for All" in body_en
    assert "Equal Opportunities" in body_en
    assert "Ensure Migration Across All Recruitment Examinations" in body_en
    assert "The UPPSC Reservation &amp; Merit Migration Issue" in body_en or "The UPPSC Reservation & Merit Migration Issue" in body_en
    # Verify real DB stats match /api/v1/stats (2 seeded cases, 4 judgments + 2 GOs + 1 memo = 7 docs, 0 verified grievances)
    stats = client.get("/api/v1/stats").json()
    assert stats["recruitment_cases_tracked"] == 2
    assert stats["documents_published"] == 7
    assert stats["verified_grievances"] == 0
    assert stats["published_demands"] == 2
    assert stats["representations_submitted"] == 1
    assert stats["government_responses_received"] == 1


def test_bilingual_hindi_english_toggle(client):
    resp_hi = client.get("/?lang=hi")
    assert resp_hi.status_code == 200
    assert "लाइव पारदर्शिता डैशबोर्ड" in resp_hi.text

    resp_en = client.get("/?lang=en")
    assert resp_en.status_code == 200
    assert "Live Transparency Dashboard" in resp_en.text


def test_understand_migration_and_htmx_simulator(client):
    resp_hi = client.get("/understand-migration/")
    assert resp_hi.status_code == 200
    assert "मेरिट माइग्रेशन को समझें" in resp_hi.text

    resp = client.get("/understand-migration/?lang=en")
    assert resp.status_code == 200
    assert "UNDERSTAND MERIT MIGRATION" in resp.text
    assert "5.1" in resp.text and "5.5" in resp.text

    csrf = get_csrf_token(client, "/understand-migration/")
    sim_resp = client.post(
        "/understand-migration/simulate",
        headers={"HX-Request": "true"},
        data={
            "csrf_token": csrf,
            "open_cutoff": "110",
            "open_vacancies": "3",
            "cand_b_marks": "125",
            "cand_b_relax": "fee_only",
            "cand_c_marks": "118",
            "cand_c_relax": "none",
            "cand_d_marks": "105",
            "custom_name": "Candidate E",
            "custom_cat": "EWS",
            "custom_marks": "115",
            "custom_relax": "none",
        },
    )
    assert sim_resp.status_code == 200
    assert "Candidate B" in sim_resp.text
    assert "Candidate E" in sim_resp.text
    assert "Illustrative Result:" in sim_resp.text


def test_know_the_law_about_connect_updates_and_seo(client):
    for path in ["/know-the-law/", "/about/", "/connect/", "/updates/", "/robots.txt", "/sitemap.xml", "/health"]:
        r = client.get(path)
        assert r.status_code == 200, f"Failed on {path}"
    assert "U.P. Public Services Reservation Act, 1994" in client.get("/know-the-law/?lang=en").text
    assert "officially registered political party" in client.get("/about/?lang=en").text
