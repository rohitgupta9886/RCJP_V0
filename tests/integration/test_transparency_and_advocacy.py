from tests.conftest import get_csrf_token


def test_case_tracker_and_detail(client):
    resp = client.get("/case-tracker/?q=PCS")
    assert resp.status_code == 200
    assert "UPPSC सम्मिलित राज्य" in resp.text
    resp_en = client.get("/case-tracker/?q=PCS&lang=en")
    assert resp_en.status_code == 200
    assert "UPPSC Combined State" in resp_en.text

    htmx_resp = client.get("/case-tracker/?q=RO/ARO", headers={"HX-Request": "true"})
    assert htmx_resp.status_code == 200
    assert "RO/ARO" in htmx_resp.text

    detail = client.get("/case-tracker/uppsc-pcs-2023-2024-stage-migration")
    assert detail.status_code == 200
    assert "Special Appeal Pending" in detail.text

    assert client.get("/case-tracker/non-existent-slug").status_code == 404


def test_judgments_and_government_orders(client):
    sc = client.get("/judgments/?court=Supreme+Court")
    assert sc.status_code == 200
    assert "Indra Sawhney" in sc.text
    assert "Saurav Yadav" in sc.text

    hc = client.get("/judgments/?court=Allahabad+High+Court")
    assert hc.status_code == 200
    assert "Allahabad High Court" in hc.text

    gos = client.get("/government-orders/?q=09.01.2020&lang=en")
    assert gos.status_code == 200
    assert "9 January 2020" in gos.text


def test_demands_and_petitions_flow(client):
    demands = client.get("/demands/")
    assert demands.status_code == 200
    assert "OUR DEMANDS" in demands.text
    assert "Ensure Migration Across All Recruitment Examinations" in demands.text
    assert "Anti-BJP Janta Party" in demands.text
    assert "UPPSC Public Information Cell" in demands.text

    csrf = get_csrf_token(client, "/demands/")
    sup = client.post("/demands/1/support", data={"csrf_token": csrf}, follow_redirects=False)
    assert sup.status_code == 303

    pet_slug = "uppsc-cutoff-and-mrc-transparency-petition"
    assert client.get("/petitions/").status_code == 200
    csrf_p = get_csrf_token(client, f"/petitions/{pet_slug}")
    sign_resp = client.post(
        f"/petitions/{pet_slug}/sign",
        data={
            "csrf_token": csrf_p,
            "signer_name": "Ramesh Kumar",
            "email": "ramesh.aspirant@example.org",
            "district": "Prayagraj",
            "comment": "Support transparent cutoffs",
            "consent_confirmed": "true",
        },
        follow_redirects=False,
    )
    assert sign_resp.status_code == 303
    assert "signed=1" in sign_resp.headers["location"]

    # Duplicate email must be blocked gracefully
    dup_resp = client.post(
        f"/petitions/{pet_slug}/sign",
        data={
            "csrf_token": csrf_p,
            "signer_name": "Ramesh Kumar",
            "email": "ramesh.aspirant@example.org",
            "district": "Prayagraj",
            "consent_confirmed": "true",
        },
        follow_redirects=False,
    )
    assert dup_resp.status_code == 303
    assert "already_signed" in dup_resp.headers["location"]
